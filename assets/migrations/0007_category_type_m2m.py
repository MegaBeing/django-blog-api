# AssetType changes meaning: from a global file-type list to a per-website type linked
# many-to-many with categories. The table was empty, so it is dropped and recreated.
import django.db.models.deletion
import django_mongodb_backend.fields
from django.db import migrations, models



def ensure_no_types(apps, schema_editor):
    if apps.get_model("assets", "AssetType").objects.exists():
        raise RuntimeError("AssetType has rows; migrate them manually before applying 0007.")


class Migration(migrations.Migration):
    dependencies = [
        ("assets", "0006_asset_type_model"),
        ("websites", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(ensure_no_types, migrations.RunPython.noop),
        migrations.RemoveField(model_name="assetcategory", name="type"),
        migrations.DeleteModel(name="AssetType"),
        migrations.CreateModel(
            name="AssetType",
            fields=[
                ("id", django_mongodb_backend.fields.ObjectIdAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=100)),
                ("slug", models.SlugField(blank=True, max_length=120)),
                ("description", models.TextField(blank=True)),
                ("website", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="asset_types", to="websites.website")),
            ],
            options={"ordering": ["website__name", "name"], "abstract": False},
        ),
        migrations.AddConstraint(
            model_name="assettype",
            constraint=models.UniqueConstraint(fields=("website", "slug"), name="uniq_assettype_site_slug"),
        ),
        migrations.AddConstraint(
            model_name="assettype",
            constraint=models.UniqueConstraint(fields=("website", "name"), name="uniq_assettype_site_name"),
        ),
        migrations.AddField(
            model_name="assetcategory",
            name="types",
            field=models.ManyToManyField(blank=True, help_text='Categories and types are linked both ways: a category can contain many types, and a type can belong to many categories. Example: category "25mm Buckle" → types "Turning Buckle", "Rolling Buckle"; type "Turning Buckle" → categories "20mm", "25mm", "32mm".', related_name="categories", to="assets.assettype"),
        ),
        migrations.AddField(
            model_name="asset",
            name="type",
            field=models.ForeignKey(blank=True, help_text="Optional. If a category is chosen, the type must be one of that category's types.", null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="assets", to="assets.assettype"),
        ),
    ]
