"""Storage backend interface.

The platform talks to object storage only through :class:`StorageBackend`, so
the Supabase backend, the local filesystem backend and anything added later
are interchangeable. Nothing above this layer knows which one is active.

Every method is backend-only: there is no code path that hands a storage
credential to a browser, an Android build or a dashboard bundle. A client that
needs an object either receives a short-lived signed URL minted here, or the
bytes are streamed through the authenticated API.
"""
from __future__ import annotations

import hashlib
import posixpath
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime

from app.storage.buckets import Bucket, policy_for


class StorageError(RuntimeError):
    """Base class for every storage failure."""


class ObjectNotFoundError(StorageError):
    """The requested object does not exist in the bucket."""


class BucketNotFoundError(StorageError):
    """The bucket is missing from the storage project.

    Raised rather than creating the bucket: automatic creation is how
    duplicate, wrongly-configured buckets appear next to the real ones.
    """


class StorageConfigurationError(StorageError):
    """The backend is not configured (missing URL, key or root)."""


class ObjectTooLargeError(StorageError):
    """The payload exceeds the bucket's ceiling."""


class ContentTypeNotAllowedError(StorageError):
    """The declared MIME type is not accepted by the bucket."""


class UnsafeObjectKeyError(StorageError):
    """The object key would escape its bucket prefix or is otherwise unsafe."""


# A key is a POSIX-style relative path of conservative characters. Anything
# else is refused before it reaches a backend, so a crafted key cannot
# traverse out of its prefix on the local backend or confuse the REST path on
# the Supabase backend.
_SAFE_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,511}$")


def validate_key(key: str) -> str:
    """Return ``key`` if it is safe to use as an object path.

    Raises:
        UnsafeObjectKeyError: on absolute paths, traversal segments, empty
            segments, backslashes, control characters or over-long keys.
    """
    if not key or not isinstance(key, str):
        raise UnsafeObjectKeyError("Object key is required")
    if "\\" in key:
        raise UnsafeObjectKeyError("Object key must use forward slashes")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in key):
        raise UnsafeObjectKeyError("Object key contains control characters")
    if key.startswith("/") or key.endswith("/"):
        raise UnsafeObjectKeyError("Object key must be a relative path")
    segments = key.split("/")
    if any(segment in ("", ".", "..") for segment in segments):
        raise UnsafeObjectKeyError("Object key contains an empty or traversal segment")
    if not _SAFE_KEY.match(key):
        raise UnsafeObjectKeyError(
            "Object key may contain only letters, digits, dot, dash, underscore "
            "and slash, and must be at most 512 characters"
        )
    # Belt and braces: normalising must not change the key.
    if posixpath.normpath(key) != key:
        raise UnsafeObjectKeyError("Object key is not already normalised")
    return key


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class StoredObject:
    """Metadata describing one stored object."""

    bucket: str
    key: str
    size: int
    content_type: str | None = None
    checksum_sha256: str | None = None
    etag: str | None = None
    last_modified: datetime | None = None


@dataclass(frozen=True)
class SignedUrl:
    """A short-lived, single-object download URL.

    The URL carries its own capability token; it is never the bucket being
    made public, and it expires. ``expires_in_seconds`` is returned so the
    caller can avoid caching it beyond its life.
    """

    url: str
    bucket: str
    key: str
    expires_in_seconds: int


@dataclass(frozen=True)
class StorageHealth:
    """Result of a connectivity probe. Never contains a credential."""

    backend: str
    reachable: bool
    detail: str
    buckets: dict[str, dict] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.reachable and all(
            info.get("exists") and not info.get("public")
            for info in self.buckets.values()
        )


def enforce_bucket_policy(
    bucket: Bucket, *, data: bytes, content_type: str | None
) -> None:
    """Apply the bucket's size and MIME rules before an upload is attempted.

    Checked locally so an oversized or wrong-typed payload is refused before
    it crosses the network, and so the local and Supabase backends behave
    identically.
    """
    policy = policy_for(bucket)
    if len(data) > policy.max_bytes:
        raise ObjectTooLargeError(
            f"{len(data)} bytes exceeds the {policy.max_bytes} byte limit for "
            f"bucket {bucket.value!r}"
        )
    declared = (content_type or "").split(";")[0].strip().lower()
    if declared not in policy.allowed_content_types:
        raise ContentTypeNotAllowedError(
            f"Content type {declared or '(none)'!r} is not accepted by bucket "
            f"{bucket.value!r}. Allowed: {sorted(policy.allowed_content_types)}"
        )


class StorageBackend(ABC):
    """Interface every storage backend implements."""

    #: Short name used in health output and logs.
    name: str = "abstract"

    @abstractmethod
    def upload(
        self,
        bucket: Bucket,
        key: str,
        data: bytes,
        *,
        content_type: str,
        upsert: bool = False,
    ) -> StoredObject:
        """Store ``data`` and return its metadata."""

    @abstractmethod
    def download(self, bucket: Bucket, key: str) -> bytes:
        """Return the object's bytes, or raise :class:`ObjectNotFoundError`."""

    @abstractmethod
    def exists(self, bucket: Bucket, key: str) -> bool:
        """True when the object is present."""

    @abstractmethod
    def delete(self, bucket: Bucket, key: str) -> None:
        """Remove the object. Removing a missing object is not an error."""

    @abstractmethod
    def list(self, bucket: Bucket, prefix: str = "", limit: int = 100) -> list[StoredObject]:
        """List objects under ``prefix``."""

    @abstractmethod
    def signed_url(
        self, bucket: Bucket, key: str, *, expires_in_seconds: int = 300
    ) -> SignedUrl:
        """Mint a short-lived download URL for one object."""

    @abstractmethod
    def health(self) -> StorageHealth:
        """Probe connectivity and verify each bucket exists and is private."""
