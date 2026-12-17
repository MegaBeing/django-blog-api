import json

from django.conf import settings
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError

from assets.storage_utils import r2_enabled, s3_client


class Command(BaseCommand):
    help = "Allow the admin site's origins to upload directly to the R2 bucket (CORS PUT rule)."

    def add_arguments(self, parser):
        parser.add_argument("--show", action="store_true", help="Only print the current CORS rules.")

    def handle(self, *args, show=False, **opts):
        if not r2_enabled():
            raise CommandError("R2 is not configured (R2_BUCKET is empty).")
        client, bucket = s3_client(), default_storage.bucket_name
        if show:
            try:
                self.stdout.write(json.dumps(client.get_bucket_cors(Bucket=bucket)["CORSRules"], indent=2))
            except Exception as exc:
                self.stdout.write(f"No CORS rules or not readable: {exc}")
            return

        rules = [{
            "AllowedOrigins": settings.ADMIN_ORIGINS,
            "AllowedMethods": ["PUT", "GET", "HEAD"],
            "AllowedHeaders": ["Content-Type"],
            "ExposeHeaders": ["ETag"],
            "MaxAgeSeconds": 3600,
        }]
        try:
            client.put_bucket_cors(Bucket=bucket, CORSConfiguration={"CORSRules": rules})
        except Exception as exc:
            self.stderr.write(self.style.WARNING(
                f"Could not set CORS via API ({exc}).\n"
                f"Paste this in Cloudflare → R2 → {bucket} → Settings → CORS Policy:\n"
            ))
            self.stdout.write(json.dumps(rules, indent=2))
            return
        self.stdout.write(self.style.SUCCESS(f"CORS set on '{bucket}' for: {', '.join(settings.ADMIN_ORIGINS)}"))
