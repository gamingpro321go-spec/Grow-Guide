"""Filesystem storage backend.

Keeps local development and the test suite working with no cloud account and
no credentials. The layout mirrors the cloud one -- one directory per bucket --
so a key written locally is the same key in Supabase.

"Signed" URLs from this backend are API paths, not filesystem paths: the local
backend never hands out a path a browser could read directly, so the privacy
contract is the same in both environments.
"""
from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

from app.storage.base import (
    Bucket,
    ObjectNotFoundError,
    SignedUrl,
    StorageBackend,
    StorageConfigurationError,
    StorageHealth,
    StoredObject,
    enforce_bucket_policy,
    sha256_hex,
    validate_key,
)
from app.storage.buckets import BUCKET_POLICIES


class LocalStorageBackend(StorageBackend):
    """Objects under ``<root>/<bucket>/<key>``."""

    name = "local"

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    # --- helpers ---------------------------------------------------------

    def _bucket_dir(self, bucket: Bucket) -> Path:
        return self.root / bucket.value

    def _path(self, bucket: Bucket, key: str) -> Path:
        validate_key(key)
        bucket_dir = self._bucket_dir(bucket).resolve()
        candidate = (bucket_dir / key).resolve()
        # validate_key already rejects traversal; this is the second barrier
        # that catches anything a symlink could do.
        if not candidate.is_relative_to(bucket_dir):
            raise StorageConfigurationError(
                f"Resolved path for {key!r} escapes bucket {bucket.value!r}"
            )
        return candidate

    # --- interface -------------------------------------------------------

    def upload(
        self,
        bucket: Bucket,
        key: str,
        data: bytes,
        *,
        content_type: str,
        upsert: bool = False,
    ) -> StoredObject:
        enforce_bucket_policy(bucket, data=data, content_type=content_type)
        path = self._path(bucket, key)
        if path.exists() and not upsert:
            raise StorageError_already_exists(bucket, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a sibling temp file and replace, so a reader never sees a
        # half-written object and a failed write leaves no partial file.
        temporary = path.with_name(path.name + ".partial")
        try:
            temporary.write_bytes(data)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
        # Content type is not a filesystem concept; record it alongside.
        path.with_name(path.name + ".content-type").write_text(
            content_type, encoding="utf-8"
        )
        return StoredObject(
            bucket=bucket.value,
            key=key,
            size=len(data),
            content_type=content_type,
            checksum_sha256=sha256_hex(data),
            last_modified=datetime.now(UTC),
        )

    def download(self, bucket: Bucket, key: str) -> bytes:
        path = self._path(bucket, key)
        if not path.is_file():
            raise ObjectNotFoundError(f"{bucket.value}/{key} does not exist")
        return path.read_bytes()

    def exists(self, bucket: Bucket, key: str) -> bool:
        return self._path(bucket, key).is_file()

    def delete(self, bucket: Bucket, key: str) -> None:
        path = self._path(bucket, key)
        path.unlink(missing_ok=True)
        path.with_name(path.name + ".content-type").unlink(missing_ok=True)

    def list(
        self, bucket: Bucket, prefix: str = "", limit: int = 100
    ) -> list[StoredObject]:
        bucket_dir = self._bucket_dir(bucket)
        if not bucket_dir.is_dir():
            return []
        found: list[StoredObject] = []
        for path in sorted(bucket_dir.rglob("*")):
            if not path.is_file() or path.name.endswith(
                (".content-type", ".partial")
            ):
                continue
            key = path.relative_to(bucket_dir).as_posix()
            if prefix and not key.startswith(prefix):
                continue
            stat = path.stat()
            type_file = path.with_name(path.name + ".content-type")
            found.append(
                StoredObject(
                    bucket=bucket.value,
                    key=key,
                    size=stat.st_size,
                    content_type=(
                        type_file.read_text(encoding="utf-8")
                        if type_file.is_file()
                        else None
                    ),
                    last_modified=datetime.fromtimestamp(stat.st_mtime, tz=UTC),
                )
            )
            if len(found) >= limit:
                break
        return found

    def signed_url(
        self, bucket: Bucket, key: str, *, expires_in_seconds: int = 300
    ) -> SignedUrl:
        """An authenticated API path, not a filesystem path.

        The local backend has nothing to sign, and exposing a file:// path
        would be a weaker contract than the cloud backend offers. Callers get
        the same API route they would use to stream the object.
        """
        validate_key(key)
        if not self.exists(bucket, key):
            raise ObjectNotFoundError(f"{bucket.value}/{key} does not exist")
        return SignedUrl(
            url=f"/api/v1/storage/objects/{bucket.value}/{key}",
            bucket=bucket.value,
            key=key,
            expires_in_seconds=expires_in_seconds,
        )

    def health(self) -> StorageHealth:
        buckets: dict[str, dict] = {}
        for bucket in BUCKET_POLICIES:
            directory = self._bucket_dir(bucket)
            directory.mkdir(parents=True, exist_ok=True)
            buckets[bucket.value] = {
                "exists": directory.is_dir(),
                "public": False,
                "object_count": len(self.list(bucket, limit=1000)),
            }
        writable = shutil.disk_usage(self.root).free > 0 if self.root.exists() else False
        return StorageHealth(
            backend=self.name,
            reachable=self.root.is_dir() and writable,
            detail=f"Local filesystem storage at {self.root}",
            buckets=buckets,
        )


def StorageError_already_exists(bucket: Bucket, key: str) -> FileExistsError:
    """A refused overwrite. Overwriting must be asked for explicitly."""
    return FileExistsError(
        f"{bucket.value}/{key} already exists; pass upsert=True to replace it"
    )
