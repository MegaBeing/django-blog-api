from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import Asset, BulkUploadItem


@receiver(post_delete, sender=Asset)
def delete_file_from_storage(sender, instance, **kwargs):
    """Remove the object from R2 (or local disk) when the Asset row is deleted."""
    if instance.file:
        instance.file.delete(save=False)


@receiver(post_delete, sender=BulkUploadItem)
def delete_unprocessed_upload(sender, instance, **kwargs):
    """Deleting a job/item before it became an Asset would orphan its file in R2: remove it."""
    if instance.status != BulkUploadItem.Status.DONE and instance.key:
        from .storage_utils import delete_key, r2_enabled

        if r2_enabled():
            delete_key(instance.key)
