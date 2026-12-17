from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from assets.models import BulkUploadJob
from assets.tasks import recover_job


class Command(BaseCommand):
    help = ("Recover bulk uploads whose browser tab stopped reporting: files found in R2 are queued, "
            "missing ones are marked failed.")

    def add_arguments(self, parser):
        parser.add_argument("--minutes", type=int, default=60, help="Only jobs idle longer than this (default 60).")

    def handle(self, *args, minutes=60, **opts):
        cutoff = timezone.now() - timedelta(minutes=minutes)
        jobs = list(BulkUploadJob.objects.filter(status=BulkUploadJob.Status.UPLOADING, created_at__lt=cutoff))
        for job in jobs:
            found, missing = recover_job(job)
            self.stdout.write(f"{job}: {found} queued, {missing} missing")
        self.stdout.write(self.style.SUCCESS(f"Recovered {len(jobs)} job(s)."))
