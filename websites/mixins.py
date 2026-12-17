from django.shortcuts import get_object_or_404
from django.utils.functional import cached_property

from .models import Website


class SiteScopedMixin:
    """Scope a ViewSet to the website named by the `site_slug` URL kwarg."""

    @cached_property
    def website(self):
        return get_object_or_404(Website, slug=self.kwargs["site_slug"], is_active=True)

    def get_queryset(self):
        return super().get_queryset().filter(website=self.website)

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if "site_slug" in self.kwargs:
            ctx["website"] = self.website
        return ctx

    def perform_create(self, serializer):
        serializer.save(website=self.website)


class SiteScopedSerializerMixin:
    """Limit related-field choices (listed in `site_scoped_fields`) to the current website."""

    site_scoped_fields = ()

    def get_fields(self):
        fields = super().get_fields()
        website = self.context.get("website")
        if website is not None:
            for name in self.site_scoped_fields:
                field = fields.get(name)
                if field is None or field.read_only:
                    continue
                target = getattr(field, "child_relation", field)
                target.queryset = target.queryset.filter(website=website)
        return fields
