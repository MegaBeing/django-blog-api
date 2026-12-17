from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from rest_framework.authtoken.views import obtain_auth_token
from rest_framework.routers import DefaultRouter, SimpleRouter

from assets.views import AssetCategoryViewSet, AssetTypeViewSet, AssetViewSet
from blog.views import CategoryViewSet, PostViewSet, TagViewSet
from websites.views import WebsiteViewSet

# /api/sites/ and /api/sites/<site_slug>/
root = DefaultRouter()
root.register("sites", WebsiteViewSet, basename="site")

# Everything below is scoped to one website: /api/sites/<site_slug>/...
site = SimpleRouter()
site.register("posts", PostViewSet, basename="post")
site.register("categories", CategoryViewSet, basename="category")
site.register("tags", TagViewSet, basename="tag")
site.register("assets", AssetViewSet, basename="asset")
site.register("asset-categories", AssetCategoryViewSet, basename="asset-category")
site.register("asset-types", AssetTypeViewSet, basename="asset-type")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("tinymce/", include("tinymce.urls")),
    path("api/", include(root.urls)),
    path("api/sites/<slug:site_slug>/", include(site.urls)),
    path("api/auth/token/", obtain_auth_token),
    path("api-auth/", include("rest_framework.urls")),
]

if settings.DEBUG and getattr(settings, "MEDIA_ROOT", None):
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
