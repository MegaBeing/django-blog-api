from rest_framework import viewsets

from .models import Website
from .serializers import WebsiteSerializer


class WebsiteViewSet(viewsets.ReadOnlyModelViewSet):
    """Active websites. Manage them in the admin."""

    queryset = Website.objects.filter(is_active=True)
    serializer_class = WebsiteSerializer
    lookup_field = "slug"
    lookup_url_kwarg = "site_slug"
