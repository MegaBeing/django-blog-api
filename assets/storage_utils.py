"""Helpers for talking to R2 directly (presigned uploads, HEAD, CORS)."""
from django.conf import settings
from django.core.files.storage import default_storage


def r2_enabled():
    return bool(getattr(settings, "R2_BUCKET", None)) and hasattr(default_storage, "bucket_name")


def s3_client():
    return default_storage.connection.meta.client


def presigned_put_url(key, content_type):
    return s3_client().generate_presigned_url(
        "put_object",
        Params={"Bucket": default_storage.bucket_name, "Key": key, "ContentType": content_type},
        ExpiresIn=settings.BULK_UPLOAD_URL_EXPIRY,
    )


def head(key):
    """Return (size, content_type) of an object, or None if it doesn't exist."""
    from botocore.exceptions import ClientError

    try:
        r = s3_client().head_object(Bucket=default_storage.bucket_name, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return None
        raise
    return r["ContentLength"], r.get("ContentType", "")


def delete_key(key):
    try:
        default_storage.delete(key)
    except Exception:  # best effort cleanup
        pass
