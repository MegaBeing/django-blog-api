from django.core.management.base import BaseCommand

from blog.models import Post


class Command(BaseCommand):
    help = "Re-render every post's HTML (e.g. after assets were replaced or the sanitizer changed)."

    def add_arguments(self, parser):
        parser.add_argument("--site", help="Only posts of this website slug.")

    def handle(self, *args, site=None, **opts):
        qs = Post.objects.select_related("website")
        if site:
            qs = qs.filter(website__slug=site)
        n = 0
        for post in qs:
            r = post.apply_render()
            Post.objects.filter(pk=post.pk).update(
                content_html=post.content_html, toc=post.toc, reading_minutes=post.reading_minutes, excerpt=post.excerpt
            )
            if r.missing_assets:
                self.stdout.write(self.style.WARNING(f"{post}: unknown assets {', '.join(r.missing_assets)}"))
            n += 1
        self.stdout.write(self.style.SUCCESS(f"Re-rendered {n} post(s)."))
