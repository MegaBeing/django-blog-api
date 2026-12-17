from django.contrib import admin

from .models import Website


@admin.register(Website)
class WebsiteAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "domain", "is_active", "post_count", "asset_count", "created_at"]
    list_filter = ["is_active"]
    search_fields = ["name", "slug", "domain"]
    prepopulated_fields = {"slug": ["name"]}

    @admin.display(description="Posts")
    def post_count(self, obj):
        return obj.posts.count()

    @admin.display(description="Assets")
    def asset_count(self, obj):
        return obj.assets.count()
