from django import forms
from django.conf import settings

from websites.models import Website

from .models import AssetCategory, AssetType


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    widget = MultipleFileInput

    def clean(self, data, initial=None):
        single = super().clean
        files = data if isinstance(data, (list, tuple)) else [data]
        return [single(f, initial) for f in files if f]


def file_spec_error(name, size, content_type):
    """Validate one file by its name/size/type; return an error message or None."""
    if size > settings.ASSET_MAX_UPLOAD_MB * 1024 * 1024:
        return f"{name}: too large (max {settings.ASSET_MAX_UPLOAD_MB} MB)."
    if not (content_type or "").startswith(settings.ASSET_ALLOWED_TYPES):
        return f"{name}: unsupported file type ({content_type or 'unknown'})."
    return None


class BulkUploadMetaForm(forms.Form):
    """Settings applied to every file in a bulk upload."""

    website = forms.ModelChoiceField(queryset=Website.objects.all())
    category = forms.ModelChoiceField(
        queryset=AssetCategory.objects.select_related("website"), required=False,
        help_text="Optional. Only categories of the chosen website are valid.",
    )
    type = forms.ModelChoiceField(
        queryset=AssetType.objects.select_related("website"), required=False,
        help_text="Optional. If a category is chosen, the type must be linked to it.",
    )
    alt_text = forms.CharField(
        required=False, max_length=255, help_text="Optional. Applied to every uploaded file.",
    )

    def clean(self):
        data = super().clean()
        website, category, asset_type = data.get("website"), data.get("category"), data.get("type")
        if website and category and category.website_id != website.pk:
            self.add_error("category", "This category belongs to a different website.")
        if website and asset_type and asset_type.website_id != website.pk:
            self.add_error("type", "This type belongs to a different website.")
        if (category and asset_type and not self.errors
                and not category.types.filter(pk=asset_type.pk).exists()):
            self.add_error("type", f"'{asset_type.name}' is not linked to category '{category.name}'.")
        return data


class BulkUploadForm(BulkUploadMetaForm):
    """Meta settings + the files themselves (used for rendering, and for the no-R2 fallback)."""

    files = MultipleFileField(
        widget=MultipleFileInput(attrs={"accept": "image/*", "multiple": True}),
        help_text=f"Select or drag many photos at once. Max {settings.ASSET_MAX_UPLOAD_MB} MB each.",
    )

    def clean_files(self):
        files = self.cleaned_data["files"]
        if not files:
            raise forms.ValidationError("Select at least one file.")
        errors = [e for f in files if (e := file_spec_error(f.name, f.size, getattr(f, "content_type", "")))]
        if errors:
            raise forms.ValidationError(errors)
        return files
