"""Google Cloud Storage for member media.

The same `ObjectStorage` interface the local file store implements, so nothing
above it changes: a row still keeps only the object key, and the bytes still
never go into PostgreSQL.

Two things this does differently from the obvious version.

**No long-lived key file.** Authentication is Application Default Credentials,
so a Cloud Run service uses its own identity. A service-account JSON key in a
container image or an environment variable is a credential that cannot be
rotated, cannot be audited per-caller, and has a habit of ending up in a
repository — and this one is public.

**Keys are validated here too.** `validate_key` already guards the local
store against traversal; a bucket has no directories to escape, but the same
rule keeps the two implementations interchangeable and stops a caller
inventing key shapes that only work on one of them.

Nothing here runs until `VEYE_MEDIA_OBJECT_STORE=gcs` and a bucket exist. The
client's Google Cloud project does not exist yet, so the default stays local.
"""

from __future__ import annotations

import hashlib
import logging

from app.storage.object_storage import ObjectNotFound, StoredObject, validate_key

log = logging.getLogger("veye.storage.gcs")

# Every call is bounded: (connect, read) seconds. The library default is a
# 60 s request and a 120 s retry deadline, inside a request handler holding a
# database session; a storage brownout then became a 504 for every photo while
# the worker thread lived on.
READ_TIMEOUT = (3, 15)
WRITE_TIMEOUT = (3, 30)
# And the retries around them: the library's DEFAULT_RETRY keeps trying for
# 120 s. A read gives up after 20 s in all, a write after 45 s.
READ_RETRY_SECONDS = 20.0
WRITE_RETRY_SECONDS = 45.0


def bounded_retry(seconds: float):
    """The library's own retry policy (which errors, what backoff) with a
    shorter overall deadline. None when the optional extra is not installed;
    then nothing can reach a bucket anyway (an injected test client excepted)."""
    try:
        from google.cloud.storage.retry import DEFAULT_RETRY
    except ImportError:
        return None
    if hasattr(DEFAULT_RETRY, "with_timeout"):
        return DEFAULT_RETRY.with_timeout(seconds)
    return DEFAULT_RETRY.with_deadline(seconds)  # google-api-core before 2.17


def is_not_found(exc: Exception) -> bool:
    """google.api_core.exceptions.NotFound, without importing the optional
    extra here."""
    return getattr(exc, "code", None) == 404 or type(exc).__name__ == "NotFound"


class ObjectStorageNotConfigured(RuntimeError):
    pass


class GcsObjectStorage:
    """Imported lazily so google-cloud-storage stays an optional extra."""

    name = "gcs"

    def __init__(self, bucket: str, *, prefix: str = "", client=None) -> None:
        if not bucket:
            raise ObjectStorageNotConfigured("a bucket has to be named for the gcs object store.")
        self.bucket_name = bucket
        # A prefix lets staging and production share a bucket without sharing
        # objects. They should not share one, but if they must, this is how.
        self.prefix = prefix.strip("/")
        self._client = client
        self._bucket = None
        self._reads = self._options(READ_TIMEOUT, bounded_retry(READ_RETRY_SECONDS))
        self._writes = self._options(WRITE_TIMEOUT, bounded_retry(WRITE_RETRY_SECONDS))

    @staticmethod
    def _options(timeout, retry) -> dict:
        return {"timeout": timeout, **({"retry": retry} if retry is not None else {})}

    def _ensure_bucket(self):
        if self._bucket is not None:
            return self._bucket
        if self._client is None:
            try:  # pragma: no cover - depends on the optional extra
                from google.cloud import storage
            except ImportError as exc:  # pragma: no cover
                raise ObjectStorageNotConfigured(
                    "The 'google-cloud-storage' package is not installed (pip install 'veye-api[gcs]').") from exc
            # Application Default Credentials: the service's own identity.
            self._client = storage.Client()
        self._bucket = self._client.bucket(self.bucket_name)
        return self._bucket

    def _blob_name(self, key: str) -> str:
        safe = validate_key(key)
        return f"{self.prefix}/{safe}" if self.prefix else safe

    # ---- ObjectStorage -------------------------------------------------------
    def put(self, key: str, data: bytes, content_type: str) -> StoredObject:
        blob = self._ensure_bucket().blob(self._blob_name(key))
        blob.upload_from_string(data, content_type=content_type, **self._writes)
        return StoredObject(key=key, byte_size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                            content_type=content_type)

    def get(self, key: str) -> bytes:
        blob = self._ensure_bucket().blob(self._blob_name(key))
        # One round trip, not exists() and then a download.
        try:
            return blob.download_as_bytes(**self._reads)
        except Exception as exc:
            if is_not_found(exc):
                # The same error the local store raises, so a caller cannot
                # tell the two apart — which is the point of the interface.
                raise ObjectNotFound(key) from exc
            raise

    def delete(self, key: str) -> None:
        blob = self._ensure_bucket().blob(self._blob_name(key))
        try:
            blob.delete(**self._writes)
        except Exception as exc:
            if not is_not_found(exc):
                raise

    def exists(self, key: str) -> bool:
        return bool(self._ensure_bucket().blob(self._blob_name(key)).exists(**self._reads))

    def list_keys(self, prefix: str) -> list[str]:
        full = f"{self.prefix}/{prefix}" if self.prefix else prefix
        cut = len(self.prefix) + 1 if self.prefix else 0
        return sorted(blob.name[cut:] for blob in self._ensure_bucket().list_blobs(prefix=full, **self._reads))

    def describe(self) -> dict[str, object]:
        return {
            "provider": self.name,
            "bucket": self.bucket_name,
            "prefix": self.prefix or "(none)",
            "auth": "application default credentials",
            "external": True,
            "configured": True,
        }
