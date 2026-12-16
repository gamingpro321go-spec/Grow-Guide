"""Modular object storage.

``STORAGE_BACKEND`` selects the implementation:

* ``local``    -- filesystem under ``STORAGE_LOCAL_ROOT``. The default, and
  what the test suite and local development use. No cloud account needed.
* ``supabase`` -- the Supabase project's private buckets (ap-south-1, Mumbai).

Nothing above this package knows which backend is active, so switching is an
environment change rather than a code change. Credentials are read from the
environment into the settings object and never leave the server.
"""
from __future__ import annotations

from functools import lru_cache

from app.core.config import settings
from app.storage.base import (
    BucketNotFoundError,
    ContentTypeNotAllowedError,
    ObjectNotFoundError,
    ObjectTooLargeError,
    SignedUrl,
    StorageBackend,
    StorageConfigurationError,
    StorageError,
    StorageHealth,
    StoredObject,
    UnsafeObjectKeyError,
    validate_key,
)
from app.storage.buckets import BUCKET_POLICIES, Bucket, BucketPolicy, bucket_reference
from app.storage.local import LocalStorageBackend
from app.storage.service import (
    StoragePermissionError,
    StorageService,
    StorageWrite,
    source_object_key,
)
from app.storage.supabase import SupabaseStorageBackend


def build_backend() -> StorageBackend:
    """Construct the configured backend.

    Raises:
        StorageConfigurationError: when the selected backend is missing a
            required environment variable. The message names the variable and
            never includes any value.
    """
    backend = settings.storage_backend
    if backend == "supabase":
        secret = settings.supabase_secret_key
        return SupabaseStorageBackend(
            project_url=settings.supabase_url or "",
            secret_key=secret.get_secret_value() if secret else "",
            timeout_seconds=settings.supabase_storage_timeout_seconds,
        )
    if backend == "local":
        root = settings.storage_local_root
        root.mkdir(parents=True, exist_ok=True)
        return LocalStorageBackend(root)
    raise StorageConfigurationError(
        f"STORAGE_BACKEND={backend!r} is not implemented. Use 'local' or 'supabase'."
    )


@lru_cache(maxsize=1)
def get_backend() -> StorageBackend:
    """The process-wide backend instance."""
    return build_backend()


@lru_cache(maxsize=1)
def get_storage() -> StorageService:
    """The process-wide permission-gated storage service."""
    return StorageService(get_backend())


def reset_storage_cache() -> None:
    """Drop the cached backend. Used by tests and after a config change."""
    get_backend.cache_clear()
    get_storage.cache_clear()


__all__ = [
    "BUCKET_POLICIES",
    "Bucket",
    "BucketNotFoundError",
    "BucketPolicy",
    "ContentTypeNotAllowedError",
    "LocalStorageBackend",
    "ObjectNotFoundError",
    "ObjectTooLargeError",
    "SignedUrl",
    "StorageBackend",
    "StorageConfigurationError",
    "StorageError",
    "StorageHealth",
    "StoragePermissionError",
    "StorageService",
    "StorageWrite",
    "StoredObject",
    "SupabaseStorageBackend",
    "UnsafeObjectKeyError",
    "bucket_reference",
    "build_backend",
    "get_backend",
    "get_storage",
    "reset_storage_cache",
    "source_object_key",
    "validate_key",
]
