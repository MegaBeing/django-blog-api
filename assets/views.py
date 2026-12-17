from django.db.models import Count
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from websites.permissions import IsStaffOrReadOnly
from websites.mixins import SiteScopedMixin
from websites.pagination import SitePagination

from .models import Asset, AssetCategory, AssetType
from .serializers import AssetCategorySerializer, AssetSerializer, AssetTypeSerializer


class AssetTypeViewSet(SiteScopedMixin, viewsets.ModelViewSet):
    """Types for one website. Filter: ?category=<slug>. Read: everyone. Write: staff."""

    queryset = AssetType.objects.all()
    serializer_class = AssetTypeSerializer
    lookup_field = "slug"
    permission_classes = [IsStaffOrReadOnly]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.query_params.get("category"):
            qs = qs.filter(categories__slug=self.request.query_params["category"])
        return qs


class AssetCategoryViewSet(SiteScopedMixin, viewsets.ModelViewSet):
    """Categories for one website. Filter: ?type=<slug>. Read: everyone. Write: staff."""

    queryset = AssetCategory.objects.all()
    serializer_class = AssetCategorySerializer
    lookup_field = "slug"
    permission_classes = [IsStaffOrReadOnly]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.query_params.get("type"):
            qs = qs.filter(types__slug=self.request.query_params["type"])
        return qs


def _slugs(value):
    """'a,b , c' -> ['a', 'b', 'c']"""
    return [v.strip() for v in (value or "").split(",") if v.strip()]


class AssetPagination(SitePagination):
    page_size = 20


class AssetViewSet(SiteScopedMixin, viewsets.ModelViewSet):
    """
    Upload (multipart `file`), list, retrieve, update, delete. 20 per page (?page=, ?page_size= up to 100).
    Filters (comma-separated slugs allowed): ?category=a,b  ?type=35-mm,40-mm  ?mime=image/
    """

    queryset = Asset.objects.select_related("category", "type", "uploaded_by")
    serializer_class = AssetSerializer
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    pagination_class = AssetPagination

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        if categories := _slugs(params.get("category")):
            qs = qs.filter(category__slug__in=categories)
        if types := _slugs(params.get("type")):
            qs = qs.filter(type__slug__in=types)
        if params.get("mime"):
            qs = qs.filter(content_type__startswith=params["mime"])
        return qs.order_by("-created_at", "-id")  # stable order: pages never repeat or skip items

    @action(detail=False, methods=["get"])
    def facets(self, request, site_slug=None):
        """
        Counts for building filter UIs.
        - categories: every category of the site, counted with the current ?type= filter applied
        - types: types linked to the chosen ?category= (all types if none), counted within that category
        - total: items matching both filters
        """
        base = Asset.objects.filter(website=self.website)
        params = request.query_params
        cat_slugs, type_slugs = _slugs(params.get("category")), _slugs(params.get("type"))

        by_type_filter = base.filter(type__slug__in=type_slugs) if type_slugs else base
        by_cat_filter = base.filter(category__slug__in=cat_slugs) if cat_slugs else base

        cat_counts = dict(by_type_filter.values_list("category_id").annotate(n=Count("id")).values_list("category_id", "n"))
        type_counts = dict(by_cat_filter.values_list("type_id").annotate(n=Count("id")).values_list("type_id", "n"))

        categories = AssetCategory.objects.filter(website=self.website).order_by("name")
        types = AssetType.objects.filter(website=self.website)
        if cat_slugs:
            types = types.filter(categories__slug__in=cat_slugs)
        types = sorted({t.pk: t for t in types}.values(), key=_size_sort_key)

        total = (by_cat_filter.filter(type__slug__in=type_slugs) if type_slugs else by_cat_filter).count()
        return Response({
            "total": total,
            "categories": [
                {"slug": c.slug, "name": c.name, "description": c.description, "count": cat_counts.get(c.pk, 0)}
                for c in categories
            ],
            "types": [{"slug": t.slug, "name": t.name, "count": type_counts.get(t.pk, 0)} for t in types],
        })

    def perform_create(self, serializer):
        serializer.save(website=self.website, uploaded_by=self.request.user)


def _size_sort_key(t):
    """Order types like sizes: '20 MM' < '35 MM' < '55 mm +'; non-numeric names last, alphabetically."""
    import re

    m = re.match(r"\s*(\d+(?:\.\d+)?)", t.name)
    return (0, float(m.group(1)), t.name) if m else (1, 0, t.name.lower())
