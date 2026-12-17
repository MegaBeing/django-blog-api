from django.db import migrations


def assign_default_site(apps, schema_editor):
    Website = apps.get_model("websites", "Website")
    Asset = apps.get_model("assets", "Asset")
    if not Asset.objects.filter(website__isnull=True).exists():
        return
    site, _ = Website.objects.get_or_create(slug="default", defaults={"name": "Default site"})
    Asset.objects.filter(website__isnull=True).update(website=site)


class Migration(migrations.Migration):
    dependencies = [("assets", "0002_asset_website_alter_asset_file_assetcategory_and_more"), ("websites", "0001_initial")]
    operations = [migrations.RunPython(assign_default_site, migrations.RunPython.noop)]
