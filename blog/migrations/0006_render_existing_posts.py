from django.db import migrations


def render_existing(apps, schema_editor):
    """Render clean content for existing posts. (Legacy HTML posts were dropped in 0007.)"""
    from blog.rendering import render

    Post = apps.get_model("blog", "Post")
    for post in Post.objects.all():
        r = render(post.body or "", None)
        post.content_html, post.toc, post.reading_minutes = r.html, r.toc, r.reading_minutes
        if not (post.excerpt or "").strip():
            post.excerpt = r.excerpt
        post.save(update_fields=["content_html", "toc", "reading_minutes", "excerpt"])


class Migration(migrations.Migration):
    dependencies = [("blog", "0005_markdown_body")]
    operations = [migrations.RunPython(render_existing, migrations.RunPython.noop)]
