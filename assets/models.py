import mimetypes
import posixpath

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.text import slugify


def asset_upload_path(instance, filename):
    """Store each website's files in its own R2 folder: <site-slug>/YYYY/MM/<file>."""
    site = instance.website.slug if instance.website_id else "unassigned"
    return posixpath.join(site, timezone.now().strftime("%Y/%m"), filename)


RELATIONSHIP_HELP = (
    "Categories and types are linked both ways: a category can contain many types, and a type can belong to "
    "many categories. Example: category \"25mm Buckle\" → types \"Turning Buckle\", \"Rolling Buckle\"; "
    "type \"Turning Buckle\" → categories \"20mm\", \"25mm\", \"32mm\"."
)


class SiteTaxonomy(models.Model):
    """Shared fields for per-website asset categories and types."""

    name = models.CharField(max_length=100)
    slug = models.SlugField(max_length=120, blank=True)
    description = models.TextField(blank=True)

    class Meta:
        abstract = True
        ordering = ["website__name", "name"]

    def __str__(self):
        return f"{self.name} ({self.website})" if self.website_id else self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)


class AssetType(SiteTaxonomy):
    """A kind/variant of item, e.g. "Turning Buckle". Can belong to many categories."""

    website = models.ForeignKey("websites.Website", on_delete=models.CASCADE, related_name="asset_types")

    class Meta(SiteTaxonomy.Meta):
        constraints = [
            models.UniqueConstraint(fields=["website", "slug"], name="uniq_assettype_site_slug"),
            models.UniqueConstraint(fields=["website", "name"], name="uniq_assettype_site_name"),
        ]


class AssetCategory(SiteTaxonomy):
    """A grouping, e.g. "25mm Buckle". Can contain many types."""

    website = models.ForeignKey("websites.Website", on_delete=models.CASCADE, related_name="asset_categories")
    types = models.ManyToManyField(AssetType, blank=True, related_name="categories", help_text=RELATIONSHIP_HELP)

    class Meta(SiteTaxonomy.Meta):
        verbose_name_plural = "asset categories"
        constraints = [
            models.UniqueConstraint(fields=["website", "slug"], name="uniq_assetcategory_site_slug"),
            models.UniqueConstraint(fields=["website", "name"], name="uniq_assetcategory_site_name"),
        ]


class Asset(models.Model):
    website = models.ForeignKey("websites.Website", on_delete=models.CASCADE, related_name="assets")
    category = models.ForeignKey(
        AssetCategory, null=True, blank=True, on_delete=models.SET_NULL, related_name="assets"
    )
    type = models.ForeignKey(
        AssetType, null=True, blank=True, on_delete=models.SET_NULL, related_name="assets",
        help_text="Optional. If a category is chosen, the type must be one of that category's types.",
    )
    file = models.FileField(upload_to=asset_upload_path)
    original_name = models.CharField(max_length=255, blank=True)
    content_type = models.CharField(max_length=100, blank=True)
    size = models.PositiveBigIntegerField(default=0)
    alt_text = models.CharField(max_length=255, blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="assets"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.original_name or self.file.name

    def clean(self):
        errors = {}
        if self.website_id:
            if self.category_id and self.category.website_id != self.website_id:
                errors["category"] = "This category belongs to a different website."
            if self.type_id and self.type.website_id != self.website_id:
                errors["type"] = "This type belongs to a different website."
        if not errors and self.category_id and self.type_id and self.category.pk:
            if not self.category.types.filter(pk=self.type_id).exists():
                errors["type"] = f"'{self.type.name}' is not one of the types linked to category '{self.category.name}'."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.file and not self.original_name:
            self.original_name = getattr(self.file, "name", "").rsplit("/", 1)[-1]
        if self.file and not self.size:
            self.size = getattr(self.file, "size", 0) or 0
        if self.file and not self.content_type:
            uploaded = getattr(self.file, "file", None)
            self.content_type = (
                getattr(uploaded, "content_type", None)
                or mimetypes.guess_type(self.original_name)[0]
                or "application/octet-stream"
            )
        super().save(*args, **kwargs)


# ---- Background bulk uploads -------------------------------------------------------

def bulk_upload_key(website, filename):
    """Final R2 key for a browser-uploaded file: <site>/YYYY/MM/<random>-<safe-name>."""
    import secrets

    from django.core.files.storage import default_storage

    safe = default_storage.get_valid_name(posixpath.basename(filename)) or "file"
    return posixpath.join(website.slug, timezone.now().strftime("%Y/%m"), f"{secrets.token_hex(4)}-{safe}")


class BulkUploadJob(models.Model):
    class Status(models.TextChoices):
        UPLOADING = "uploading", "Uploading (browser → R2)"
        PROCESSING = "processing", "Processing (queue)"
        DONE = "done", "Done"
        DONE_WITH_ERRORS = "done_with_errors", "Done with errors"
        FAILED = "failed", "Failed"

    website = models.ForeignKey("websites.Website", on_delete=models.CASCADE, related_name="bulk_upload_jobs")
    category = models.ForeignKey(AssetCategory, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    type = models.ForeignKey(AssetType, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    alt_text = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UPLOADING)
    total = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Bulk upload {self.pk} – {self.website} ({self.total} files)"

    def counts(self):
        items = self.items.all()
        S = BulkUploadItem.Status
        c = {
            "done": items.filter(status=S.DONE).count(),
            "failed": items.filter(status=S.FAILED).count(),
            "pending": items.filter(status=S.PENDING).count(),  # browser hasn't reported these yet
            "in_queue": items.filter(status__in=BulkUploadItem.IN_FLIGHT).count(),
        }
        c["waiting"] = c["pending"] + c["in_queue"]
        return c

    def finish_if_complete(self):
        c = self.counts()
        if c["waiting"]:
            return False
        if c["failed"] == 0:
            status = self.Status.DONE
        elif c["done"] == 0:
            status = self.Status.FAILED
        else:
            status = self.Status.DONE_WITH_ERRORS
        BulkUploadJob.objects.filter(pk=self.pk).update(status=status, finished_at=timezone.now())
        self.status = status
        return True


class BulkUploadItem(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for browser upload"
        UPLOADED = "uploaded", "Uploaded to R2"
        QUEUED = "queued", "Queued"
        PROCESSING = "processing", "Processing"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    IN_FLIGHT = (Status.UPLOADED, Status.QUEUED, Status.PROCESSING)

    job = models.ForeignKey(BulkUploadJob, on_delete=models.CASCADE, related_name="items")
    original_name = models.CharField(max_length=255)
    key = models.CharField(max_length=500)
    size = models.PositiveBigIntegerField(default=0)
    content_type = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    error = models.TextField(blank=True)
    asset = models.ForeignKey(Asset, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["original_name"]

    def __str__(self):
        return self.original_name
