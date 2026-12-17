from django.db import migrations


def assign_default_site(apps, schema_editor):
    Website = apps.get_model("websites", "Website")
    models = [apps.get_model("blog", m) for m in ("Category", "Tag", "Post")]
    if not any(m.objects.filter(website__isnull=True).exists() for m in models):
        return
    site, _ = Website.objects.get_or_create(slug="default", defaults={"name": "Default site"})
    for m in models:
        m.objects.filter(website__isnull=True).update(website=site)


class Migration(migrations.Migration):
    dependencies = [("blog", "0002_alter_category_options_alter_tag_options_and_more"), ("websites", "0001_initial")]
    operations = [migrations.RunPython(assign_default_site, migrations.RunPython.noop)]
