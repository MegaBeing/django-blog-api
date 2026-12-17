from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.text import slugify
from tinymce.models import HTMLField


class SiteSluggedModel(models.Model):
    website = models.ForeignKey("websites.Website", on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=100)
    slug = models.SlugField(max_length=120, blank=True)

    class Meta:
        abstract = True
        ordering = ["website__name", "name"]

    def __str__(self):
        return f"{self.name} ({self.website})" if self.website_id else self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)


class Category(SiteSluggedModel):
    website = models.ForeignKey("websites.Website", on_delete=models.CASCADE, related_name="blog_categories")
    description = models.TextField(blank=True)

    class Meta(SiteSluggedModel.Meta):
        verbose_name_plural = "categories"
        constraints = [
            models.UniqueConstraint(fields=["website", "slug"], name="uniq_category_site_slug"),
            models.UniqueConstraint(fields=["website", "name"], name="uniq_category_site_name"),
        ]


class Tag(SiteSluggedModel):
    website = models.ForeignKey("websites.Website", on_delete=models.CASCADE, related_name="blog_tags")

    class Meta(SiteSluggedModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=["website", "slug"], name="uniq_tag_site_slug"),
            models.UniqueConstraint(fields=["website", "name"], name="uniq_tag_site_name"),
        ]


class Post(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"

    class Format(models.TextChoices):
        MARKDOWN = "markdown", "Markdown (recommended)"
        HTML = "html", "HTML (legacy)"

    website = models.ForeignKey("websites.Website", on_delete=models.CASCADE, related_name="posts")
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, blank=True)
    excerpt = models.TextField(blank=True, help_text="Short summary for post lists. Left blank, the first paragraph is used.")
    format = models.CharField(max_length=10, choices=Format.choices, default=Format.MARKDOWN)
    body = models.TextField(
        blank=True,
        help_text="Markdown. Paste AI output copied as Markdown. Insert photos with the 'Insert asset' button, "
                  "or write ![Alt text](asset:S-1771).",
    )
    content = HTMLField(blank=True, help_text="Legacy HTML posts only (format = HTML). Styling is removed on publish.")
    # Rendered output (sanitized, theme-neutral) and derived data; filled on save.
    content_html = models.TextField(blank=True, editable=False)
    toc = models.JSONField(default=list, blank=True, editable=False)
    reading_minutes = models.PositiveSmallIntegerField(default=0, editable=False)
    cover = models.ForeignKey(
        "assets.Asset", null=True, blank=True, on_delete=models.SET_NULL, related_name="cover_for"
    )
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="posts")
    category = models.ForeignKey(
        Category, null=True, blank=True, on_delete=models.SET_NULL, related_name="posts"
    )
    tags = models.ManyToManyField(Tag, blank=True, related_name="posts")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-published_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["website", "slug"], name="uniq_post_site_slug"),
        ]

    def __str__(self):
        return self.title

    @classmethod
    def public(cls, qs=None):
        """Published and not scheduled for the future."""
        qs = cls.objects.all() if qs is None else qs
        return qs.filter(status=cls.Status.PUBLISHED, published_at__lte=timezone.now())

    def clean(self):
        if not self.website_id:
            return
        errors = {}
        if self.category_id and self.category.website_id != self.website_id:
            errors["category"] = "This category belongs to a different website."
        if self.cover_id and self.cover.website_id != self.website_id:
            errors["cover"] = "This asset belongs to a different website."
        source_field = "body" if self.format == self.Format.MARKDOWN else "content"
        if not (getattr(self, source_field) or "").strip():
            errors[source_field] = "Write the post here (or switch the format)."
        else:
            missing = self.render().missing_assets
            if missing:
                errors[source_field] = (
                    f"Unknown asset code(s) for {self.website}: {', '.join(missing)}. "
                    "Upload them first or use 'Insert asset'."
                )
        if errors:
            raise ValidationError(errors)

    def render(self):
        from .rendering import render_post

        return render_post(self)

    def apply_render(self):
        """Fill content_html / toc / reading_minutes (and a blank excerpt) from the source."""
        r = self.render()
        self.content_html, self.toc, self.reading_minutes = r.html, r.toc, r.reading_minutes
        if not self.excerpt.strip():
            self.excerpt = r.excerpt
        return r

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.title)[:200] or "post"
            slug, n = base, 2
            siblings = Post.objects.filter(website_id=self.website_id).exclude(pk=self.pk)
            while siblings.filter(slug=slug).exists():
                slug, n = f"{base}-{n}", n + 1
            self.slug = slug
        if self.status == self.Status.PUBLISHED and not self.published_at:
            self.published_at = timezone.now()
        self.apply_render()
        super().save(*args, **kwargs)
