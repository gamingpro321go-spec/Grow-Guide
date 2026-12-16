"""Supabase Storage backend.

Talks to the Supabase Storage REST API over httpx, which the platform already
depends on. No additional SDK is pulled in: the surface used here is six
endpoints, and keeping it explicit means the credential handling, the
timeouts and the error mapping are all visible in one file.

Credential handling
-------------------
The secret key is read from the environment into a ``SecretStr`` and is sent
only in the ``Authorization`` and ``apikey`` headers of server-to-server
requests. It is never logged, never returned by an API response, never
embedded in a signed URL, and never reaches the dashboard bundle or an
Android build. :meth:`SupabaseStorageBackend.describe` exists so health and
settings screens can report configuration WITHOUT the value.

Buckets
-------
This backend never creates a bucket. The four buckets are provisioned once in
the Supabase project; a missing one is reported as a configuration error, so a
typo cannot quietly create a fifth bucket beside the real four.
"""
from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import quote

import httpx

from app.storage.base import (
    Bucket,
    BucketNotFoundError,
    ObjectNotFoundError,
    ObjectTooLargeError,
    SignedUrl,
    StorageBackend,
    StorageConfigurationError,
    StorageError,
    StorageHealth,
    StoredObject,
    enforce_bucket_policy,
    sha256_hex,
    validate_key,
)
from app.storage.buckets import BUCKET_POLICIES

# Supabase exposes storage under this path prefix on the project URL.
STORAGE_PREFIX = "/storage/v1"


def _encode_key(key: str) -> str:
    """Percent-encode a key for a URL path, keeping separators intact."""
    return quote(key, safe="/")


class SupabaseStorageBackend(StorageBackend):
    """Private-bucket object storage backed by Supabase (ap-south-1)."""

    name = "supabase"

    def __init__(
        self,
        *,
        project_url: str,
        secret_key: str,
        timeout_seconds: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not project_url:
            raise StorageConfigurationError("SUPABASE_URL is not configured")
        if not secret_key:
            raise StorageConfigurationError("SUPABASE_SECRET_KEY is not configured")
        self.project_url = project_url.rstrip("/")
        self._secret_key = secret_key
        self.timeout_seconds = timeout_seconds
        self._owns_client = client is None
        self._client = client or httpx.Client(
            base_url=f"{self.project_url}{STORAGE_PREFIX}",
            timeout=timeout_seconds,
            headers=self._auth_headers(),
            follow_redirects=False,
        )

    def _auth_headers(self) -> dict[str, str]:
        # Service-role credential. Server-to-server only.
        return {
            "Authorization": f"Bearer {self._secret_key}",
            "apikey": self._secret_key,
        }

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def describe(self) -> dict:
        """Non-secret description of this backend, safe to return over the API."""
        return {
            "backend": self.name,
            "project_url": self.project_url,
            "storage_endpoint": f"{self.project_url}{STORAGE_PREFIX}",
            "secret_key_configured": bool(self._secret_key),
            "timeout_seconds": self.timeout_seconds,
        }

    # --- error mapping ---------------------------------------------------

    @staticmethod
    def _error_code(response: httpx.Response) -> tuple[str | None, str | None]:
        """Extract Supabase's own ``(statusCode, code)`` from an error body.

        Supabase Storage reports a logical 404 as **HTTP 400** with the real
        status inside the JSON body, e.g.::

            {"statusCode":"404","error":"not_found",
             "message":"Object not found","code":"NoSuchKey"}

        Mapping on the HTTP status alone therefore turns every missing object
        into a generic failure, which surfaces as a 502 instead of a 404. The
        body is read for the real status; only these two fields are used, and
        the free-text message is never echoed to a client.
        """
        try:
            body = response.json()
        except (ValueError, TypeError):
            return None, None
        if not isinstance(body, dict):
            return None, None
        status_code = body.get("statusCode")
        return (
            str(status_code) if status_code is not None else None,
            body.get("code"),
        )

    @classmethod
    def _raise_for(
        cls, response: httpx.Response, bucket: Bucket, key: str | None
    ) -> None:
        """Translate a Supabase error response into a storage exception.

        The response body is NOT echoed verbatim into the exception message:
        Supabase errors can carry request context, and these messages reach API
        clients and logs.
        """
        target = f"{bucket.value}/{key}" if key else bucket.value
        logical_status, code = cls._error_code(response)
        http_status = response.status_code

        if http_status in (401, 403) or logical_status in ("401", "403"):
            raise StorageError(
                f"Supabase rejected the request for {target} "
                f"(HTTP {http_status}). Check SUPABASE_SECRET_KEY and the "
                "bucket's access policy."
            )
        is_missing = (
            http_status == 404 or logical_status == "404" or code == "NoSuchKey"
        )
        # Checked before the object case: a bucket-scoped call (key is None)
        # that reports "not found" is reporting a missing BUCKET, whichever
        # shape the provider used to say so.
        if code == "NoSuchBucket" or (is_missing and key is None):
            raise BucketNotFoundError(
                f"Bucket {bucket.value!r} does not exist in this Supabase project. "
                "Create it in the Supabase dashboard; the platform never creates "
                "buckets, so a typo cannot produce a duplicate."
            )
        if is_missing:
            raise ObjectNotFoundError(f"{target} was not found in Supabase Storage")
        if http_status == 409 or logical_status == "409" or code == "Duplicate":
            raise FileExistsError(f"{target} already exists; pass upsert=True to replace it")
        if http_status == 413 or logical_status == "413":
            raise ObjectTooLargeError(f"{target} was rejected by Supabase as too large")
        raise StorageError(
            f"Supabase Storage returned HTTP {http_status} for {target}"
            + (f" (code {code})" if code else "")
        )

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        try:
            return self._client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            # Never interpolate the exception's request headers.
            raise StorageError(
                f"Supabase Storage is unreachable: {type(exc).__name__}"
            ) from exc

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
        validate_key(key)
        enforce_bucket_policy(bucket, data=data, content_type=content_type)
        response = self._request(
            "POST",
            f"/object/{bucket.value}/{_encode_key(key)}",
            content=data,
            headers={
                "Content-Type": content_type,
                "x-upsert": "true" if upsert else "false",
                "cache-control": "no-store",
            },
        )
        if response.status_code not in (200, 201):
            self._raise_for(response, bucket, key)
        return StoredObject(
            bucket=bucket.value,
            key=key,
            size=len(data),
            content_type=content_type,
            checksum_sha256=sha256_hex(data),
            etag=response.headers.get("etag"),
            last_modified=datetime.now(UTC),
        )

    def download(self, bucket: Bucket, key: str) -> bytes:
        validate_key(key)
        response = self._request("GET", f"/object/{bucket.value}/{_encode_key(key)}")
        if response.status_code != 200:
            self._raise_for(response, bucket, key)
        return response.content

    def exists(self, bucket: Bucket, key: str) -> bool:
        validate_key(key)
        response = self._request("HEAD", f"/object/{bucket.value}/{_encode_key(key)}")
        if response.status_code == 200:
            return True
        # A missing object answers 400 (with a 404 in the body) or 404; a HEAD
        # has no body to inspect, so both are treated as absent.
        if response.status_code in (400, 404):
            return False
        self._raise_for(response, bucket, key)
        return False

    def delete(self, bucket: Bucket, key: str) -> None:
        validate_key(key)
        response = self._request("DELETE", f"/object/{bucket.value}/{_encode_key(key)}")
        # A delete of something already absent is success, not an error.
        if response.status_code in (200, 204, 404):
            return
        self._raise_for(response, bucket, key)

    def list(
        self, bucket: Bucket, prefix: str = "", limit: int = 100
    ) -> list[StoredObject]:
        response = self._request(
            "POST",
            f"/object/list/{bucket.value}",
            json={
                "prefix": prefix,
                "limit": limit,
                "offset": 0,
                "sortBy": {"column": "name", "order": "asc"},
            },
        )
        if response.status_code != 200:
            self._raise_for(response, bucket, None)
        entries = response.json()
        results: list[StoredObject] = []
        for entry in entries if isinstance(entries, list) else []:
            name = entry.get("name")
            if not name:
                continue
            metadata = entry.get("metadata") or {}
            results.append(
                StoredObject(
                    bucket=bucket.value,
                    key=f"{prefix}{name}" if prefix.endswith("/") else name,
                    size=int(metadata.get("size") or 0),
                    content_type=metadata.get("mimetype"),
                    etag=metadata.get("eTag"),
                )
            )
        return results

    def signed_url(
        self, bucket: Bucket, key: str, *, expires_in_seconds: int = 300
    ) -> SignedUrl:
        """Mint a time-limited URL for ONE object.

        This is how a private bucket serves a client without being made
        public: the token covers a single object and expires. The secret key
        is not part of the URL.
        """
        validate_key(key)
        response = self._request(
            "POST",
            f"/object/sign/{bucket.value}/{_encode_key(key)}",
            json={"expiresIn": int(expires_in_seconds)},
        )
        if response.status_code != 200:
            self._raise_for(response, bucket, key)
        signed_path = (response.json() or {}).get("signedURL")
        if not signed_path:
            raise StorageError(
                f"Supabase did not return a signed URL for {bucket.value}/{key}"
            )
        return SignedUrl(
            url=f"{self.project_url}{STORAGE_PREFIX}{signed_path}",
            bucket=bucket.value,
            key=key,
            expires_in_seconds=int(expires_in_seconds),
        )

    def bucket_info(self, bucket: Bucket) -> dict:
        """Read one bucket's configuration from the project."""
        response = self._request("GET", f"/bucket/{bucket.value}")
        if response.status_code != 200:
            # _raise_for reads Supabase's body, which is where a missing bucket
            # is actually reported (HTTP 400 + code NoSuchBucket).
            self._raise_for(response, bucket, None)
        return response.json() or {}

    def health(self) -> StorageHealth:
        """Probe connectivity and verify each bucket exists and stays private."""
        buckets: dict[str, dict] = {}
        reachable = True
        detail = f"Supabase Storage at {self.project_url}{STORAGE_PREFIX}"
        for bucket in BUCKET_POLICIES:
            try:
                info = self.bucket_info(bucket)
            except BucketNotFoundError as exc:
                buckets[bucket.value] = {"exists": False, "error": str(exc)}
                continue
            except StorageError as exc:
                reachable = False
                buckets[bucket.value] = {"exists": None, "error": str(exc)}
                continue
            is_public = bool(info.get("public"))
            entry: dict = {
                "exists": True,
                "public": is_public,
                "id": info.get("id"),
                "created_at": info.get("created_at"),
                "file_size_limit": info.get("file_size_limit"),
                "allowed_mime_types": info.get("allowed_mime_types"),
            }
            if is_public:
                # Surfaced as a failure: a public bucket breaks the contract
                # that source material is never world-readable.
                entry["error"] = (
                    f"Bucket {bucket.value!r} is PUBLIC. Every Foundry bucket must "
                    "be private; make it private in the Supabase dashboard."
                )
            buckets[bucket.value] = entry
        return StorageHealth(
            backend=self.name, reachable=reachable, detail=detail, buckets=buckets
        )
