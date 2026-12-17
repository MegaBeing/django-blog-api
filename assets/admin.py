from django import forms
from django.contrib import admin, messages
from django.contrib.admin.widgets import FilteredSelectMultiple
import json

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils.html import format_html
from django.views.decorators.http import require_POST

from .forms import BulkUploadForm, BulkUploadMetaForm, file_spec_error
from .models import (RELATIONSHIP_HELP, Asset, AssetCategory, AssetType, BulkUploadItem, BulkUploadJob,
                     bulk_upload_key)
from .storage_utils import presigned_put_url, r2_enabled


def _check_same_site(form, field, website):
    items = form.cleaned_data.get(field)
    if website and items:
        wrong = [i.name for i in items if i.website_id != website.pk]
        if wrong:
            form.add_error(field, f"These belong to a different website: {', '.join(wrong)}")


class AssetCategoryForm(forms.ModelForm):
    class Meta:
        model = AssetCategory
        fields = "__all__"

    def clean(self):
        data = super().clean()
        _check_same_site(self, "types", data.get("website"))
        return data


class AssetTypeForm(forms.ModelForm):
    """Adds the reverse side of the relationship so categories can be picked from the type's page too."""

    categories = forms.ModelMultipleChoiceField(
        queryset=AssetCategory.objects.select_related("website"),
        required=False,
        widget=FilteredSelectMultiple("categories", is_stacked=False),
        help_text=RELATIONSHIP_HELP,
    )

    class Meta:
        model = AssetType
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["categories"].initial = list(self.instance.categories.all())

    def clean(self):
        data = super().clean()
        _check_same_site(self, "categories", data.get("website"))
        return data


@admin.register(AssetType)
class AssetTypeAdmin(admin.ModelAdmin):
    form = AssetTypeForm
    list_display = ["name", "website", "category_list", "asset_count"]
    list_filter = ["website", "categories"]
    search_fields = ["name", "description"]
    prepopulated_fields = {"slug": ["name"]}
    fields = ["website", "name", "slug", "description", "categories"]

    @admin.display(description="Categories")
    def category_list(self, obj):
        return ", ".join(c.name for c in obj.categories.all()) or "—"

    @admin.display(description="Assets")
    def asset_count(self, obj):
        return obj.assets.count()

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        form.instance.categories.set(form.cleaned_data["categories"])


@admin.register(AssetCategory)
class AssetCategoryAdmin(admin.ModelAdmin):
    form = AssetCategoryForm
    list_display = ["name", "website", "type_list", "asset_count"]
    list_filter = ["website", "types"]
    search_fields = ["name", "description"]
    prepopulated_fields = {"slug": ["name"]}
    fields = ["website", "name", "slug", "description", "types"]
    filter_horizontal = ["types"]

    @admin.display(description="Types")
    def type_list(self, obj):
        return ", ".join(t.name for t in obj.types.all()) or "—"

    @admin.display(description="Assets")
    def asset_count(self, obj):
        return obj.assets.count()


@admin.register(Asset)
class AssetAdmin(admin.ModelAdmin):
    change_list_template = "admin/assets/asset/change_list.html"
    list_display = ["thumb", "original_name", "website", "category", "type", "content_type", "size", "created_at"]
    list_display_links = ["thumb", "original_name"]
    list_filter = ["website", "category", "type", "content_type"]
    search_fields = ["original_name", "alt_text"]
    fields = ["website", "category", "type", "file", "alt_text", "preview", "public_url",
              "original_name", "content_type", "size", "uploaded_by", "created_at"]
    readonly_fields = ["preview", "public_url", "original_name", "content_type", "size", "uploaded_by", "created_at"]

    def _is_image(self, obj):
        return bool(obj.file) and (obj.content_type or "").startswith("image/")

    @admin.display(description="")
    def thumb(self, obj):
        if self._is_image(obj):
            return format_html('<img src="{}" style="height:40px;max-width:80px;object-fit:cover">', obj.file.url)
        return "—"

    @admin.display(description="Preview")
    def preview(self, obj):
        if self._is_image(obj):
            return format_html('<img src="{}" style="max-height:240px;max-width:100%">', obj.file.url)
        return "—"

    @admin.display(description="URL (paste into posts)")
    def public_url(self, obj):
        if not obj.file:
            return "—"
        return format_html(
            '<input type="text" value="{}" readonly style="width:100%" onclick="this.select()">', obj.file.url
        )

    def save_model(self, request, obj, form, change):
        if not obj.uploaded_by_id:
            obj.uploaded_by = request.user
        super().save_model(request, obj, form, change)

    # ---- Bulk upload -------------------------------------------------------------
    def get_urls(self):
        view = self.admin_site.admin_view
        custom = [
            path("bulk-upload/", view(self.bulk_upload_view), name="assets_asset_bulk_upload"),
            path("bulk-upload/start/", view(require_POST(self.bulk_upload_start)), name="assets_asset_bulk_start"),
            path("bulk-upload/<str:job_id>/progress/", view(require_POST(self.bulk_upload_progress)),
                 name="assets_asset_bulk_progress"),
            path("bulk-upload/<str:job_id>/complete/", view(require_POST(self.bulk_upload_complete)),
                 name="assets_asset_bulk_complete"),
        ]
        return custom + super().get_urls()

    def bulk_upload_view(self, request):
        if not self.has_add_permission(request):
            return redirect("admin:assets_asset_changelist")
        if request.method == "POST":  # fallback when R2 isn't configured: upload synchronously through Django
            form = BulkUploadForm(request.POST, request.FILES)
            if form.is_valid():
                d = form.cleaned_data
                saved, failed = 0, []
                for f in d["files"]:
                    try:
                        Asset.objects.create(
                            website=d["website"], category=d["category"], type=d["type"],
                            file=f, alt_text=d["alt_text"], uploaded_by=request.user,
                        )
                        saved += 1
                    except Exception as exc:  # e.g. storage/network error for one file
                        failed.append(f"{f.name} ({exc})")
                if saved:
                    messages.success(request, f"Uploaded {saved} file(s) to {d['website']}.")
                if failed:
                    messages.error(request, "Failed: " + "; ".join(failed))
                url = reverse("admin:assets_asset_changelist") + f"?website__id__exact={d['website'].pk}"
                return redirect(url)
        else:
            form = BulkUploadForm(initial={k: request.GET.get(k) for k in ("website", "category", "type") if request.GET.get(k)})

        # Data for the client-side filtering of the category/type dropdowns.
        relations = {
            "categories": {str(c.pk): str(c.website_id) for c in AssetCategory.objects.all()},
            "types": {
                str(t.pk): {"website": str(t.website_id), "categories": [str(pk) for pk in t.categories.values_list("pk", flat=True)]}
                for t in AssetType.objects.all()
            },
        }
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Bulk upload assets",
            "form": form,
            "relations": relations,
            "direct_upload": r2_enabled(),
            "upload_config": {
                "startUrl": reverse("admin:assets_asset_bulk_start"),
                "maxFiles": settings.BULK_UPLOAD_MAX_FILES,
                "batchSize": settings.BULK_UPLOAD_BATCH_SIZE,
                "concurrency": 4,
                "timeoutMs": 120000,
                "retries": 2,
            },
            "jobs_url": reverse("admin:assets_bulkuploadjob_changelist"),
            "has_view_permission": self.has_view_permission(request),
        }
        return render(request, "admin/assets/asset/bulk_upload.html", context)

    def bulk_upload_start(self, request):
        """Validate settings + file list, create a job, and return presigned browser→R2 upload URLs."""
        if not self.has_add_permission(request):
            return JsonResponse({"errors": {"__all__": ["Permission denied."]}}, status=403)
        if not r2_enabled():
            return JsonResponse({"errors": {"__all__": ["R2 is not configured."]}}, status=400)
        try:
            body = json.loads(request.body)
        except ValueError:
            return JsonResponse({"errors": {"__all__": ["Invalid JSON."]}}, status=400)

        meta = BulkUploadMetaForm(body)
        files = body.get("files") or []
        errors = dict(meta.errors) if not meta.is_valid() else {}
        if not files:
            errors["files"] = ["Select at least one file."]
        elif len(files) > settings.BULK_UPLOAD_MAX_FILES:
            errors["files"] = [f"Too many files ({len(files)}; max {settings.BULK_UPLOAD_MAX_FILES} per upload)."]
        else:
            file_errors = [e for f in files if (e := file_spec_error(
                str(f.get("name", "")), int(f.get("size") or 0), str(f.get("type", ""))))]
            if file_errors:
                errors["files"] = file_errors
        if errors:
            return JsonResponse({"errors": errors}, status=400)

        d = meta.cleaned_data
        job = BulkUploadJob.objects.create(
            website=d["website"], category=d["category"], type=d["type"], alt_text=d["alt_text"],
            created_by=request.user, total=len(files),
        )
        objs = BulkUploadItem.objects.bulk_create([
            BulkUploadItem(
                job=job, original_name=str(f["name"])[:255], key=bulk_upload_key(job.website, str(f["name"])),
                size=int(f.get("size") or 0), content_type=str(f.get("type", "")),
            )
            for f in files
        ])
        items = [
            {"index": idx, "id": str(item.pk), "url": presigned_put_url(item.key, item.content_type),
             "contentType": item.content_type}
            for idx, item in enumerate(objs)
        ]
        return JsonResponse({
            "job": str(job.pk),
            "progressUrl": reverse("admin:assets_asset_bulk_progress", args=[job.pk]),
            "completeUrl": reverse("admin:assets_asset_bulk_complete", args=[job.pk]),
            "jobUrl": reverse("admin:assets_bulkuploadjob_change", args=[job.pk]),
            "items": items,
        })

    def _own_open_job(self, request, job_id):
        """Return (job, error_response) for a job the browser is still reporting on."""
        job = BulkUploadJob.objects.filter(pk=job_id).first()
        if job is None:
            return None, JsonResponse({"error": "This upload job no longer exists (it was deleted)."}, status=410)
        if job.created_by_id != request.user.pk and not request.user.is_superuser:
            return None, JsonResponse({"error": "Not your upload."}, status=403)
        if job.status != BulkUploadJob.Status.UPLOADING:
            return None, JsonResponse({"error": "This upload was already submitted."}, status=409)
        try:
            body = json.loads(request.body)
        except ValueError:
            return None, JsonResponse({"error": "Invalid JSON."}, status=400)
        job._body = body
        return job, None

    def _enqueue_response(self, job, **extra):
        from .tasks import enqueue_job

        job_url = reverse("admin:assets_bulkuploadjob_change", args=[job.pk])
        try:
            batches = enqueue_job(job)
        except Exception as exc:  # e.g. Redis is down; items stay "uploaded" and can be re-queued
            return JsonResponse({"jobUrl": job_url, "queued": False,
                                 "error": f"Files are in R2 but the queue is unavailable ({exc}). "
                                          "Start Redis + the worker, then use 'Re-queue' on the job page."}, status=503)
        return JsonResponse({"jobUrl": job_url, "queued": True, "batches": batches, **extra})

    def bulk_upload_progress(self, request, job_id):
        """Browser reports a chunk of finished uploads; queue them right away (don't wait for the rest)."""
        from .tasks import mark_browser_results

        job, error = self._own_open_job(request, job_id)
        if error:
            return error
        mark_browser_results(job, job._body.get("uploaded", []), job._body.get("failed"))
        return self._enqueue_response(job)

    def bulk_upload_complete(self, request, job_id):
        """Browser is done: record the last results, fail anything never reported, queue the rest."""
        from .tasks import mark_browser_results

        job, error = self._own_open_job(request, job_id)
        if error:
            return error
        mark_browser_results(job, job._body.get("uploaded", []), job._body.get("failed"))
        job.items.filter(status=BulkUploadItem.Status.PENDING).update(
            status=BulkUploadItem.Status.FAILED, error="Upload from browser did not finish.")
        BulkUploadJob.objects.filter(pk=job.pk).update(status=BulkUploadJob.Status.PROCESSING)
        job.status = BulkUploadJob.Status.PROCESSING
        return self._enqueue_response(job)


class BulkUploadItemInline(admin.TabularInline):
    model = BulkUploadItem
    fields = ["original_name", "status", "error", "asset_link", "size", "content_type"]
    readonly_fields = fields
    extra = 0
    can_delete = False
    show_change_link = False

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="Asset")
    def asset_link(self, obj):
        if not obj.asset_id:
            return "—"
        return format_html('<a href="{}">open</a>', reverse("admin:assets_asset_change", args=[obj.asset_id]))


@admin.register(BulkUploadJob)
class BulkUploadJobAdmin(admin.ModelAdmin):
    change_form_template = "admin/assets/bulkuploadjob/change_form.html"
    list_display = ["__str__", "website", "status", "progress", "created_by", "created_at", "finished_at"]
    list_filter = ["status", "website"]
    inlines = [BulkUploadItemInline]
    fields = ["website", "category", "type", "alt_text", "status", "total", "created_by", "created_at", "finished_at"]
    readonly_fields = fields

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Done / failed / total")
    def progress(self, obj):
        c = obj.counts()
        return f"{c['done']} / {c['failed']} / {obj.total}"

    def get_urls(self):
        view = self.admin_site.admin_view
        custom = [
            path("<str:job_id>/requeue/", view(require_POST(self.requeue_view)), name="assets_bulkuploadjob_requeue"),
            path("<str:job_id>/recover/", view(require_POST(self.recover_view)), name="assets_bulkuploadjob_recover"),
        ]
        return custom + super().get_urls()

    def requeue_view(self, request, job_id):
        from .tasks import enqueue_job

        job = get_object_or_404(BulkUploadJob, pk=job_id)
        if not request.user.has_perm("assets.add_asset"):
            return redirect("admin:assets_bulkuploadjob_change", job_id)
        try:
            n = enqueue_job(job, include_queued=True)
            messages.success(request, f"Queued {n} batch(es).")
        except Exception as exc:
            messages.error(request, f"Queue unavailable: {exc}")
        return redirect("admin:assets_bulkuploadjob_change", job_id)

    def recover_view(self, request, job_id):
        """The browser tab stopped (closed, crashed, network): find which files reached R2 and process them."""
        from .tasks import recover_job

        job = get_object_or_404(BulkUploadJob, pk=job_id)
        if not request.user.has_perm("assets.add_asset"):
            return redirect("admin:assets_bulkuploadjob_change", job_id)
        if job.status != BulkUploadJob.Status.UPLOADING:
            messages.info(request, "This job is not waiting on the browser.")
            return redirect("admin:assets_bulkuploadjob_change", job_id)
        try:
            found, missing = recover_job(job)
            messages.success(request, f"Found {found} file(s) in R2 and queued them; {missing} never arrived (marked failed).")
        except Exception as exc:
            messages.error(request, f"Recover failed: {exc}")
        return redirect("admin:assets_bulkuploadjob_change", job_id)

    def change_view(self, request, object_id, form_url="", extra_context=None):
        job = self.get_object(request, object_id)
        extra = extra_context or {}
        if job:
            c = job.counts()
            extra.update({
                "job": job,
                "counts": c,
                "percent": int(100 * (c["done"] + c["failed"]) / job.total) if job.total else 100,
                "running": job.status in (BulkUploadJob.Status.UPLOADING, BulkUploadJob.Status.PROCESSING),
                "can_requeue": job.items.filter(status__in=BulkUploadItem.IN_FLIGHT).exists(),
                "can_recover": job.status == BulkUploadJob.Status.UPLOADING,
                "assets_url": reverse("admin:assets_asset_changelist") + f"?website__id__exact={job.website_id}",
            })
        return super().change_view(request, object_id, form_url, extra)
