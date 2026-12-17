from django.db import models
from django.utils.text import slugify


class Website(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(
        max_length=60, unique=True, blank=True,
        help_text="Used in API URLs (/api/sites/<slug>/) and as the R2 folder for this site's files.",
    )
    domain = models.CharField(max_length=255, blank=True, help_text="e.g. www.example.com (informational).")
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, help_text="Inactive sites return 404 from the API.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)
