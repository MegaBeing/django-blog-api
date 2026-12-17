from django.db import migrations


def render_existing(apps, schema_editor):
    """Existing posts were written in the HTML editor: mark them HTML and render clean content."""
    from blog.rendering import render

    Post = apps.get_model("blog", "Post")
    for post in Post.objects.all():
        if not (post.body or "").strip() and (post.content or "").strip():
            post.format = "html"
        source = post.body if post.format == "markdown" else post.content
        r = render(source, post.format, None)
        post.content_html, post.toc, post.reading_minutes = r.html, r.toc, r.reading_minutes
        if not (post.excerpt or "").strip():
            post.excerpt = r.excerpt
        post.save(update_fields=["format", "content_html", "toc", "reading_minutes", "excerpt"])


class Migration(migrations.Migration):
    dependencies = [("blog", "0005_markdown_body")]
    operations = [migrations.RunPython(render_existing, migrations.RunPython.noop)]
