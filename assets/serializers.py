from django.conf import settings
from rest_framework import serializers

from websites.mixins import SiteScopedSerializerMixin

from .models import Asset, AssetCategory, AssetType


class AssetTypeSerializer(SiteScopedSerializerMixin, serializers.ModelSerializer):
    site_scoped_fields = ("categories",)

    id = serializers.CharField(read_only=True)
    categories = serializers.SlugRelatedField(
        slug_field="slug", queryset=AssetCategory.objects.all(), many=True, required=False
    )

    class Meta:
        model = AssetType
        fields = ["id", "name", "slug", "description", "categories"]
        extra_kwargs = {"slug": {"required": False}}
        validators = []  # per-site uniqueness is enforced by the DB constraint


class AssetCategorySerializer(SiteScopedSerializerMixin, serializers.ModelSerializer):
    site_scoped_fields = ("types",)

    id = serializers.CharField(read_only=True)
    types = serializers.SlugRelatedField(slug_field="slug", queryset=AssetType.objects.all(), many=True, required=False)

    class Meta:
        model = AssetCategory
        fields = ["id", "name", "slug", "description", "types"]
        extra_kwargs = {"slug": {"required": False}}
        validators = []


class AssetSerializer(SiteScopedSerializerMixin, serializers.ModelSerializer):
    site_scoped_fields = ("category", "type")

    id = serializers.CharField(read_only=True)
    url = serializers.SerializerMethodField()
    category = serializers.SlugRelatedField(
        slug_field="slug", queryset=AssetCategory.objects.all(), required=False, allow_null=True
    )
    type = serializers.SlugRelatedField(
        slug_field="slug", queryset=AssetType.objects.all(), required=False, allow_null=True
    )
    uploaded_by = serializers.StringRelatedField(read_only=True)
    code = serializers.SerializerMethodField()
    category_name = serializers.CharField(source="category.name", read_only=True, default=None)
    type_name = serializers.CharField(source="type.name", read_only=True, default=None)

    class Meta:
        model = Asset
        fields = ["id", "code", "file", "url", "category", "category_name", "type", "type_name", "original_name",
                  "content_type", "size", "alt_text", "uploaded_by", "created_at"]
        read_only_fields = ["original_name", "content_type", "size", "created_at"]
        extra_kwargs = {"file": {"write_only": True}}

    def get_code(self, obj):
        """Display code from the file name: 'S-1771.JPG' -> 'S-1771'."""
        name = obj.original_name or ""
        return name.rsplit(".", 1)[0] if "." in name else name

    def to_representation(self, obj):
        data = super().to_representation(obj)
        request = self.context.get("request")
        if not (request and request.user.is_staff):
            data.pop("uploaded_by", None)  # don't expose admin usernames on the public API
        return data

    def get_url(self, obj):
        url = obj.file.url if obj.file else None
        request = self.context.get("request")
        if url and url.startswith("/") and request:  # local-disk fallback
            url = request.build_absolute_uri(url)
        return url

    def validate_file(self, f):
        max_bytes = settings.ASSET_MAX_UPLOAD_MB * 1024 * 1024
        if f.size > max_bytes:
            raise serializers.ValidationError(f"File too large (max {settings.ASSET_MAX_UPLOAD_MB} MB).")
        ctype = getattr(f, "content_type", "") or ""
        if not ctype.startswith(settings.ASSET_ALLOWED_TYPES):
            raise serializers.ValidationError(f"Unsupported file type: {ctype or 'unknown'}.")
        return f

    def validate(self, attrs):
        category = attrs.get("category", getattr(self.instance, "category", None))
        asset_type = attrs.get("type", getattr(self.instance, "type", None))
        if category and asset_type and not category.types.filter(pk=asset_type.pk).exists():
            raise serializers.ValidationError(
                {"type": f"'{asset_type.name}' is not one of the types linked to category '{category.name}'."}
            )
        return attrs
