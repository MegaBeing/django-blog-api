from rest_framework import serializers

from .models import Website


class WebsiteSerializer(serializers.ModelSerializer):
    id = serializers.CharField(read_only=True)

    class Meta:
        model = Website
        fields = ["id", "name", "slug", "domain", "description"]
