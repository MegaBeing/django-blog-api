from rest_framework import serializers

from assets.models import Asset
from assets.serializers import AssetSerializer
from websites.mixins import SiteScopedSerializerMixin

from .models import Category, Post, Tag


class CategorySerializer(serializers.ModelSerializer):
    id = serializers.CharField(read_only=True)

    class Meta:
        model = Category
        fields = ["id", "name", "slug", "description"]
        extra_kwargs = {"slug": {"required": False}}
        validators = []  # per-site uniqueness is enforced by the DB constraint


class TagSerializer(serializers.ModelSerializer):
    id = serializers.CharField(read_only=True)

    class Meta:
        model = Tag
        fields = ["id", "name", "slug"]
        extra_kwargs = {"slug": {"required": False}}
        validators = []


def _author_name(user):
    """Public display name; never expose the login username."""
    return (user.get_full_name() or "").strip() or None if user else None


class PostListSerializer(serializers.ModelSerializer):
    """Lightweight shape for post lists (no body)."""

    id = serializers.CharField(read_only=True)
    cover = serializers.SerializerMethodField()
    category = serializers.SerializerMethodField()
    tags = serializers.SerializerMethodField()

    class Meta:
        model = Post
        fields = ["id", "slug", "title", "excerpt", "cover", "category", "tags", "published_at", "reading_minutes"]

    def get_cover(self, obj):
        if not (obj.cover_id and obj.cover and obj.cover.file):
            return None
        return {"url": obj.cover.file.url, "alt": obj.cover.alt_text or obj.title}

    def get_category(self, obj):
        return {"slug": obj.category.slug, "name": obj.category.name} if obj.category_id and obj.category else None

    def get_tags(self, obj):
        return [{"slug": t.slug, "name": t.name} for t in obj.tags.all()]


class PostSerializer(SiteScopedSerializerMixin, serializers.ModelSerializer):
    site_scoped_fields = ("category", "tags", "cover")

    id = serializers.CharField(read_only=True)
    author = serializers.StringRelatedField(read_only=True)
    # Write with slugs / asset id; read back nested objects.
    category = serializers.SlugRelatedField(
        slug_field="slug", queryset=Category.objects.all(), required=False, allow_null=True
    )
    tags = serializers.SlugRelatedField(slug_field="slug", queryset=Tag.objects.all(), many=True, required=False)
    cover = serializers.PrimaryKeyRelatedField(
        queryset=Asset.objects.all(), required=False, allow_null=True, pk_field=serializers.CharField()
    )
    cover_detail = AssetSerializer(source="cover", read_only=True)
    category_detail = CategorySerializer(source="category", read_only=True)
    tags_detail = serializers.SerializerMethodField()
    author = serializers.SerializerMethodField()
    adjacent = serializers.SerializerMethodField()

    STAFF_ONLY = ("body", "content", "format", "status")

    class Meta:
        model = Post
        fields = [
            "id", "title", "slug", "excerpt", "format", "body", "content", "content_html", "toc", "reading_minutes",
            "cover", "cover_detail", "author", "category", "category_detail", "tags", "tags_detail",
            "status", "published_at", "created_at", "updated_at", "adjacent",
        ]
        read_only_fields = ["created_at", "updated_at", "content_html", "toc", "reading_minutes"]
        extra_kwargs = {"slug": {"required": False}}
        validators = []

    def get_author(self, obj):
        return _author_name(obj.author)

    def get_tags_detail(self, obj):
        return [{"slug": t.slug, "name": t.name} for t in obj.tags.all()]

    def get_adjacent(self, obj):
        """Previous (older) and next (newer) published post of the same website."""
        if not obj.published_at:
            return {"previous": None, "next": None}
        visible = Post.public(Post.objects.filter(website_id=obj.website_id)).exclude(pk=obj.pk).only("slug", "title")
        prev = visible.filter(published_at__lt=obj.published_at).order_by("-published_at").first()
        nxt = visible.filter(published_at__gt=obj.published_at).order_by("published_at").first()
        pack = lambda p: {"slug": p.slug, "title": p.title} if p else None
        return {"previous": pack(prev), "next": pack(nxt)}

    def to_representation(self, obj):
        data = super().to_representation(obj)
        request = self.context.get("request")
        if not (request and request.user.is_staff):
            for key in self.STAFF_ONLY:
                data.pop(key, None)
        return data

    def validate(self, attrs):
        # Run the model's checks (unknown asset codes, same-website relations) for API writes too.
        instance = Post(**{k: v for k, v in attrs.items() if k != "tags"}) if self.instance is None else self.instance
        if self.instance is not None:
            for k, v in attrs.items():
                if k != "tags":
                    setattr(instance, k, v)
        website = self.context.get("website")
        if website is not None:
            instance.website = website
        if instance.website_id:
            from django.core.exceptions import ValidationError as DjangoValidationError

            try:
                instance.clean()
            except DjangoValidationError as exc:
                raise serializers.ValidationError(exc.message_dict)
        return attrs
