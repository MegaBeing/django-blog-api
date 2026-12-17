import logging

from botocore.exceptions import BotoCoreError, ConnectionError as BotoConnectionError
from celery import shared_task
from django.conf import settings

from .models import Asset, BulkUploadItem, BulkUploadJob
from .storage_utils import delete_key, head

log = logging.getLogger(__name__)


def enqueue_job(job, include_queued=False):
    """Put the job's uploaded (not yet queued) items on the queue in batches; mark them QUEUED.

    include_queued=True also re-sends items already queued/processing (manual "Re-queue" after an outage).
    """
    S = BulkUploadItem.Status
    statuses = list(BulkUploadItem.IN_FLIGHT) if include_queued else [S.UPLOADED]
    ids = [str(pk) for pk in job.items.filter(status__in=statuses).values_list("pk", flat=True)]
    size = max(1, settings.BULK_UPLOAD_BATCH_SIZE)
    batches = [ids[i:i + size] for i in range(0, len(ids), size)]
    for batch in batches:
        process_bulk_batch.delay(str(job.pk), batch)  # raises if the broker is down: items stay UPLOADED
        BulkUploadItem.objects.filter(pk__in=batch, status=S.UPLOADED).update(status=S.QUEUED)
    if not batches:
        job.finish_if_complete()
    return len(batches)


def mark_browser_results(job, uploaded_ids, failures=None):
    """Record what the browser reported: PENDING -> UPLOADED, or FAILED with the browser's error."""
    S = BulkUploadItem.Status
    failures = failures or {}
    uploaded_ids = [str(i) for i in uploaded_ids]
    if uploaded_ids:
        job.items.filter(pk__in=uploaded_ids, status=S.PENDING).update(status=S.UPLOADED)
    for item_id, err in failures.items():
        job.items.filter(pk=str(item_id), status=S.PENDING).update(status=S.FAILED, error=str(err)[:500])


def recover_job(job):
    """For a job whose browser tab stopped reporting: check R2 for every still-PENDING file.

    Files that made it to R2 are queued normally; missing ones are marked failed. Returns (found, missing).
    """
    S = BulkUploadItem.Status
    found = missing = 0
    for item in job.items.filter(status=S.PENDING):
        if head(item.key):
            BulkUploadItem.objects.filter(pk=item.pk, status=S.PENDING).update(status=S.UPLOADED)
            found += 1
        else:
            BulkUploadItem.objects.filter(pk=item.pk, status=S.PENDING).update(
                status=S.FAILED, error="Browser upload did not finish (file not in R2).")
            missing += 1
    BulkUploadJob.objects.filter(pk=job.pk, status=BulkUploadJob.Status.UPLOADING).update(
        status=BulkUploadJob.Status.PROCESSING)
    job.status = BulkUploadJob.Status.PROCESSING
    enqueue_job(job)
    return found, missing


@shared_task(
    bind=True,
    autoretry_for=(BotoCoreError, BotoConnectionError, ConnectionError),
    retry_backoff=5,
    max_retries=3,
)
def process_bulk_batch(self, job_id, item_ids):
    """Verify each uploaded object in R2 and create its Asset row. Safe to re-run."""
    job = BulkUploadJob.objects.select_related("website", "category", "type", "created_by").filter(pk=job_id).first()
    if job is None:  # job was deleted (its R2 files are cleaned up by the delete signal)
        return
    max_bytes = settings.ASSET_MAX_UPLOAD_MB * 1024 * 1024
    S = BulkUploadItem.Status
    items = BulkUploadItem.objects.filter(job=job, pk__in=item_ids, status__in=BulkUploadItem.IN_FLIGHT)

    for item in items:
        # Claim the item so two workers (e.g. after a manual re-queue) never process it twice.
        claimed = BulkUploadItem.objects.filter(pk=item.pk, status__in=[S.UPLOADED, S.QUEUED]).update(status=S.PROCESSING)
        if not claimed and item.status != S.PROCESSING:
            continue
        info = head(item.key)  # network errors propagate -> Celery retries the batch
        error = None
        if info is None:
            error = "File not found in R2 (upload did not finish)."
        else:
            size, ctype = info
            ctype = ctype or item.content_type
            if size > max_bytes:
                error = f"Too large ({size} bytes, max {settings.ASSET_MAX_UPLOAD_MB} MB)."
            elif not ctype.startswith(settings.ASSET_ALLOWED_TYPES):
                error = f"Unsupported file type ({ctype or 'unknown'})."

        if error:
            if info is not None:
                delete_key(item.key)
            BulkUploadItem.objects.filter(pk=item.pk).update(status=BulkUploadItem.Status.FAILED, error=error)
            continue

        asset = Asset.objects.filter(file=item.key).first()  # retry after a crash: don't duplicate
        if asset is None:
            asset = Asset(
                website=job.website, category=job.category, type=job.type, alt_text=job.alt_text,
                uploaded_by=job.created_by, original_name=item.original_name, size=size, content_type=ctype,
            )
            asset.file.name = item.key  # already in R2: point at it, no re-upload
            asset.save()
        BulkUploadItem.objects.filter(pk=item.pk).update(status=BulkUploadItem.Status.DONE, asset=asset, error="")

    job.finish_if_complete()
    log.info("bulk upload %s: processed batch of %d", job_id, len(item_ids))
