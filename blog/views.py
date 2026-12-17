from django.db.models import Q
from rest_framework import permissions, viewsets

from websites.mixins import SiteScopedMixin
from websites.permissions import IsStaffOrReadOnly

from .models import Category, Post, Tag
from .permissions import IsAuthorOrStaffOrReadOnly
from websites.pagination import SitePagination

from .serializers import CategorySerializer, PostListSerializer, PostSerializer, TagSerializer


class CategoryViewSet(SiteScopedMixin, viewsets.ModelViewSet):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    lookup_field = "slug"
    permission_classes = [IsStaffOrReadOnly]


class TagViewSet(SiteScopedMixin, viewsets.ModelViewSet):
    queryset = Tag.objects.all()
    serializer_class = TagSerializer
    lookup_field = "slug"
    permission_classes = [IsStaffOrReadOnly]


class PostViewSet(SiteScopedMixin, viewsets.ModelViewSet):
    """
    Posts for one website. 12 per page (?page=, ?page_size= up to 100), newest first.
    List items are lightweight; the detail includes `content_html` (sanitized, theme-neutral), `toc`,
    `reading_minutes` and `adjacent` (previous/next post).
    Anonymous users see published posts whose publish date has passed; logged-in users also see their own drafts.
    Filters: ?category=<slug>  ?tag=<slug>  ?search=<text>  ?status=draft|published (staff)
    """

    queryset = Post.objects.select_related("author", "category", "cover", "website")
    serializer_class = PostSerializer
    lookup_field = "slug"
    pagination_class = SitePagination
    permission_classes = [permissions.IsAuthenticatedOrReadOnly, IsAuthorOrStaffOrReadOnly]

    def get_serializer_class(self):
        if self.action == "list":
            return PostListSerializer
        return PostSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if not user.is_authenticated:
            qs = Post.public(qs)
        elif not user.is_staff:
            qs = Post.public(qs) | qs.filter(author=user)

        params = self.request.query_params
        if params.get("category"):
            qs = qs.filter(category__slug=params["category"])
        if params.get("tag"):
            qs = qs.filter(tags__slug=params["tag"])
        if params.get("status") and user.is_staff:
            qs = qs.filter(status=params["status"])
        if params.get("search"):
            term = params["search"]
            qs = qs.filter(Q(title__icontains=term) | Q(excerpt__icontains=term) | Q(body__icontains=term))
        return qs.order_by("-published_at", "-created_at", "-id")

    def perform_create(self, serializer):
        serializer.save(website=self.website, author=self.request.user)
