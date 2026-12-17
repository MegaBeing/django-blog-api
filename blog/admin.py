import json

from django import forms
from django.contrib import admin
from django.http import JsonResponse
from django.urls import path
from django.views.decorators.http import require_POST

from assets.models import Asset
from websites.models import Website

from .models import Category, Post, Tag
from .rendering import render


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "website", "slug"]
    list_filter = ["website"]
    search_fields = ["name", "description"]
    prepopulated_fields = {"slug": ["name"]}
    fields = ["website", "name", "slug", "description"]


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ["name", "website", "slug"]
    list_filter = ["website"]
    search_fields = ["name"]
    prepopulated_fields = {"slug": ["name"]}


class PostAdminForm(forms.ModelForm):
    class Meta:
        model = Post
        fields = "__all__"

    def clean(self):
        data = super().clean()
        website, tags = data.get("website"), data.get("tags")
        if website and tags:
            wrong = [t.name for t in tags if t.website_id != website.pk]
            if wrong:
                self.add_error("tags", f"Tags from a different website: {', '.join(wrong)}")
        return data


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    form = PostAdminForm
    change_form_template = "admin/blog/post/change_form.html"
    list_display = ["title", "website", "status", "format", "category", "reading_minutes", "published_at"]
    list_filter = ["website", "status", "format", "category"]
    search_fields = ["title", "excerpt", "body"]
    prepopulated_fields = {"slug": ["title"]}
    filter_horizontal = ["tags"]
    raw_id_fields = ["cover"]
    readonly_fields = ["author", "reading_minutes", "created_at", "updated_at"]
    fieldsets = [
        ("Website", {"fields": ["website"]}),
        ("Content", {"fields": ["title", "slug", "format", "body", "excerpt", "cover"]}),
        ("Legacy HTML", {"fields": ["content"], "classes": ["collapse", "legacy-html"],
                         "description": "Only used when Format is HTML. Colours, fonts and scripts are removed on publish."}),
        ("Organisation", {"fields": ["category", "tags"]}),
        ("Publishing", {"fields": ["status", "published_at", "author", "reading_minutes", "created_at", "updated_at"]}),
    ]

    def save_model(self, request, obj, form, change):
        if not obj.author_id:
            obj.author = request.user
        super().save_model(request, obj, form, change)

    # ---- Editor helpers ------------------------------------------------------------
    def get_urls(self):
        view = self.admin_site.admin_view
        return [
            path("preview/", view(require_POST(self.preview_view)), name="blog_post_preview"),
            path("asset-search/", view(self.asset_search_view), name="blog_post_asset_search"),
        ] + super().get_urls()

    def preview_view(self, request):
        """Render Markdown/HTML exactly as it will be published (assets resolved, sanitized)."""
        try:
            data = json.loads(request.body)
        except ValueError:
            return JsonResponse({"error": "Invalid JSON"}, status=400)
        website = Website.objects.filter(pk=data.get("website")).first() if data.get("website") else None
        r = render(data.get("source", ""), data.get("format", "markdown"), website)
        warnings = []
        if r.missing_assets:
            warnings.append(f"Unknown asset code(s){'' if website else ' (choose a website first)'}: {', '.join(r.missing_assets)}")
        return JsonResponse({"html": r.html, "toc": r.toc, "reading_minutes": r.reading_minutes, "warnings": warnings})

    def asset_search_view(self, request):
        """Assets of one website for the 'Insert asset' picker. ?website=&q=&page="""
        website_id = request.GET.get("website")
        if not website_id:
            return JsonResponse({"error": "Choose the post's website first.", "results": []}, status=400)
        qs = Asset.objects.filter(website_id=website_id, content_type__startswith="image/").select_related("category", "type")
        q = (request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(original_name__icontains=q)
        qs = qs.order_by("-created_at", "-id")
        page = max(1, int(request.GET.get("page") or 1))
        size = 24
        total = qs.count()
        items = qs[(page - 1) * size: page * size]
        return JsonResponse({
            "count": total,
            "page": page,
            "total_pages": max(1, -(-total // size)),
            "results": [
                {
                    "code": a.original_name.rsplit(".", 1)[0] if "." in a.original_name else a.original_name,
                    "url": a.file.url,
                    "alt": a.alt_text,
                    "category": a.category.name if a.category_id else "",
                    "type": a.type.name if a.type_id else "",
                }
                for a in items
            ],
        })
