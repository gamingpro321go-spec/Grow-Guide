"""Storage adapter: both backends, key safety, policies and failures."""
from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from app.storage import (
    Bucket,
    ContentTypeNotAllowedError,
    LocalStorageBackend,
    ObjectNotFoundError,
    ObjectTooLargeError,
    StorageConfigurationError,
    StorageError,
    SupabaseStorageBackend,
    UnsafeObjectKeyError,
    bucket_reference,
    validate_key,
)
from app.storage.base import BucketNotFoundError
from app.storage.buckets import BUCKET_POLICIES

PROJECT = "https://examplerefonly.supabase.co"
STORAGE = f"{PROJECT}/storage/v1"
SECRET = "test-service-role-key-not-real"


# --- Buckets --------------------------------------------------------------


class TestBucketConfiguration:
    def test_the_four_buckets_are_configured(self) -> None:
        assert {b.value for b in Bucket} == {
            "source-documents",
            "agricultural-images",
            "knowledge-packages",
            "ai-models",
        }

    def test_every_bucket_has_a_policy(self) -> None:
        assert set(BUCKET_POLICIES) == set(Bucket)

    def test_every_bucket_is_private(self) -> None:
        """Nothing in the codebase may declare a bucket public."""
        assert all(not policy.public for policy in BUCKET_POLICIES.values())
        assert all(entry["private"] for entry in bucket_reference())

    def test_source_buckets_require_the_right_capability(self) -> None:
        assert (
            BUCKET_POLICIES[Bucket.SOURCE_DOCUMENTS].required_capability.value
            == "extract_content"
        )
        assert (
            BUCKET_POLICIES[Bucket.AGRICULTURAL_IMAGES].required_capability.value
            == "download_images"
        )
        assert (
            BUCKET_POLICIES[Bucket.KNOWLEDGE_PACKAGES].required_capability.value
            == "redistribute"
        )
        # Platform-owned material; no third-party source permission applies.
        assert BUCKET_POLICIES[Bucket.AI_MODELS].required_capability is None

    def test_the_reference_never_leaks_a_credential(self) -> None:
        serialised = str(bucket_reference())
        assert SECRET not in serialised
        assert "key" not in serialised.lower().replace("knowledge-packages", "")


# --- Key safety -----------------------------------------------------------


class TestKeyValidation:
    @pytest.mark.parametrize(
        "key",
        [
            "sources/abc/documents/file.pdf",
            "a",
            "nested/deep/path/name-1.0_final.json",
        ],
    )
    def test_safe_keys_are_accepted(self, key: str) -> None:
        assert validate_key(key) == key

    @pytest.mark.parametrize(
        "key",
        [
            "",
            "/absolute/path",
            "trailing/",
            "../escape",
            "a/../../etc/passwd",
            "a//b",
            "back\\slash",
            "with space",
            "control\nchar",
            "a/./b",
            "x" * 600,
        ],
    )
    def test_unsafe_keys_are_refused(self, key: str) -> None:
        with pytest.raises(UnsafeObjectKeyError):
            validate_key(key)


# --- Local backend --------------------------------------------------------


@pytest.fixture
def local_backend(tmp_path: Path) -> LocalStorageBackend:
    return LocalStorageBackend(tmp_path / "buckets")


class TestLocalBackend:
    def test_round_trip(self, local_backend: LocalStorageBackend) -> None:
        stored = local_backend.upload(
            Bucket.AI_MODELS,
            "prompts/extract.json",
            b'{"a": 1}',
            content_type="application/json",
        )
        assert stored.size == 8
        assert stored.checksum_sha256
        assert local_backend.exists(Bucket.AI_MODELS, "prompts/extract.json")
        assert local_backend.download(Bucket.AI_MODELS, "prompts/extract.json") == b'{"a": 1}'

    def test_missing_object_raises(self, local_backend: LocalStorageBackend) -> None:
        with pytest.raises(ObjectNotFoundError):
            local_backend.download(Bucket.AI_MODELS, "nope.json")
        assert local_backend.exists(Bucket.AI_MODELS, "nope.json") is False

    def test_overwrite_requires_upsert(self, local_backend: LocalStorageBackend) -> None:
        local_backend.upload(
            Bucket.AI_MODELS, "m.json", b"{}", content_type="application/json"
        )
        with pytest.raises(FileExistsError):
            local_backend.upload(
                Bucket.AI_MODELS, "m.json", b"{}", content_type="application/json"
            )
        local_backend.upload(
            Bucket.AI_MODELS,
            "m.json",
            b'{"v":2}',
            content_type="application/json",
            upsert=True,
        )
        assert local_backend.download(Bucket.AI_MODELS, "m.json") == b'{"v":2}'

    def test_delete_is_idempotent(self, local_backend: LocalStorageBackend) -> None:
        local_backend.upload(
            Bucket.AI_MODELS, "m.json", b"{}", content_type="application/json"
        )
        local_backend.delete(Bucket.AI_MODELS, "m.json")
        local_backend.delete(Bucket.AI_MODELS, "m.json")  # no error
        assert not local_backend.exists(Bucket.AI_MODELS, "m.json")

    def test_listing_is_prefix_filtered(self, local_backend: LocalStorageBackend) -> None:
        for key in ("sources/a/x.json", "sources/b/y.json", "other/z.json"):
            local_backend.upload(
                Bucket.AI_MODELS, key, b"{}", content_type="application/json"
            )
        keys = {o.key for o in local_backend.list(Bucket.AI_MODELS, prefix="sources/a/")}
        assert keys == {"sources/a/x.json"}

    def test_traversal_is_refused_at_the_backend(
        self, local_backend: LocalStorageBackend
    ) -> None:
        with pytest.raises(UnsafeObjectKeyError):
            local_backend.upload(
                Bucket.AI_MODELS,
                "../../escaped.json",
                b"{}",
                content_type="application/json",
            )

    def test_signed_url_is_an_api_path_not_a_file_path(
        self, local_backend: LocalStorageBackend
    ) -> None:
        """The local backend must not hand out a directly-readable path."""
        local_backend.upload(
            Bucket.AI_MODELS, "m.json", b"{}", content_type="application/json"
        )
        signed = local_backend.signed_url(Bucket.AI_MODELS, "m.json")
        assert signed.url.startswith("/api/v1/storage/objects/")
        assert "file://" not in signed.url
        assert str(local_backend.root) not in signed.url

    def test_health_reports_every_bucket(self, local_backend: LocalStorageBackend) -> None:
        health = local_backend.health()
        assert health.reachable
        assert set(health.buckets) == {b.value for b in Bucket}
        assert all(not info["public"] for info in health.buckets.values())
        assert health.ok

    def test_a_failed_write_leaves_no_partial_object(
        self, local_backend: LocalStorageBackend
    ) -> None:
        with pytest.raises(ObjectTooLargeError):
            local_backend.upload(
                Bucket.AGRICULTURAL_IMAGES,
                "big.png",
                b"x" * (33 * 1024 * 1024),
                content_type="image/png",
            )
        assert local_backend.list(Bucket.AGRICULTURAL_IMAGES) == []


# --- Bucket policy enforcement -------------------------------------------


class TestBucketPolicyEnforcement:
    def test_oversized_payload_is_refused(self, local_backend: LocalStorageBackend) -> None:
        limit = BUCKET_POLICIES[Bucket.AGRICULTURAL_IMAGES].max_bytes
        with pytest.raises(ObjectTooLargeError, match="exceeds"):
            local_backend.upload(
                Bucket.AGRICULTURAL_IMAGES,
                "big.png",
                b"x" * (limit + 1),
                content_type="image/png",
            )

    def test_disallowed_mime_type_is_refused(
        self, local_backend: LocalStorageBackend
    ) -> None:
        with pytest.raises(ContentTypeNotAllowedError, match="not accepted"):
            local_backend.upload(
                Bucket.AGRICULTURAL_IMAGES,
                "script.js",
                b"alert(1)",
                content_type="application/javascript",
            )

    def test_mime_parameters_are_ignored(self, local_backend: LocalStorageBackend) -> None:
        stored = local_backend.upload(
            Bucket.AI_MODELS,
            "m.json",
            b"{}",
            content_type="application/json; charset=utf-8",
        )
        assert stored.key == "m.json"


# --- Supabase backend -----------------------------------------------------


def _backend() -> SupabaseStorageBackend:
    return SupabaseStorageBackend(project_url=PROJECT, secret_key=SECRET)


class TestSupabaseConfiguration:
    def test_missing_url_is_a_configuration_error(self) -> None:
        with pytest.raises(StorageConfigurationError, match="SUPABASE_URL"):
            SupabaseStorageBackend(project_url="", secret_key=SECRET)

    def test_missing_key_is_a_configuration_error(self) -> None:
        with pytest.raises(StorageConfigurationError, match="SUPABASE_SECRET_KEY"):
            SupabaseStorageBackend(project_url=PROJECT, secret_key="")

    def test_describe_never_returns_the_secret(self) -> None:
        described = _backend().describe()
        assert described["secret_key_configured"] is True
        assert SECRET not in str(described)


class TestSupabaseOperations:
    @respx.mock
    def test_upload_sends_the_credential_in_headers_only(self) -> None:
        route = respx.post(f"{STORAGE}/object/ai-models/m.json").mock(
            return_value=httpx.Response(200, json={"Key": "ai-models/m.json"})
        )
        stored = _backend().upload(
            Bucket.AI_MODELS, "m.json", b"{}", content_type="application/json"
        )
        assert stored.bucket == "ai-models"
        request = route.calls[0].request
        assert request.headers["authorization"] == f"Bearer {SECRET}"
        assert request.headers["apikey"] == SECRET
        # The credential must never appear in the URL.
        assert SECRET not in str(request.url)

    @respx.mock
    def test_upload_refuses_to_overwrite_by_default(self) -> None:
        route = respx.post(f"{STORAGE}/object/ai-models/m.json").mock(
            return_value=httpx.Response(200, json={})
        )
        _backend().upload(
            Bucket.AI_MODELS, "m.json", b"{}", content_type="application/json"
        )
        assert route.calls[0].request.headers["x-upsert"] == "false"

    @respx.mock
    def test_download_returns_bytes(self) -> None:
        respx.get(f"{STORAGE}/object/ai-models/m.json").mock(
            return_value=httpx.Response(200, content=b"payload")
        )
        assert _backend().download(Bucket.AI_MODELS, "m.json") == b"payload"

    @respx.mock
    def test_missing_object_is_object_not_found(self) -> None:
        respx.get(f"{STORAGE}/object/ai-models/gone.json").mock(
            return_value=httpx.Response(404, json={"error": "not_found"})
        )
        with pytest.raises(ObjectNotFoundError):
            _backend().download(Bucket.AI_MODELS, "gone.json")

    @respx.mock
    def test_a_rejected_credential_is_reported_without_echoing_it(self) -> None:
        respx.get(f"{STORAGE}/object/ai-models/m.json").mock(
            return_value=httpx.Response(401, json={"message": "invalid jwt"})
        )
        with pytest.raises(StorageError) as excinfo:
            _backend().download(Bucket.AI_MODELS, "m.json")
        message = str(excinfo.value)
        assert "SUPABASE_SECRET_KEY" in message
        assert SECRET not in message

    @respx.mock
    def test_network_failure_is_a_storage_error(self) -> None:
        respx.get(f"{STORAGE}/object/ai-models/m.json").mock(
            side_effect=httpx.ConnectError("no route")
        )
        with pytest.raises(StorageError, match="unreachable"):
            _backend().download(Bucket.AI_MODELS, "m.json")

    @respx.mock
    def test_delete_of_a_missing_object_succeeds(self) -> None:
        respx.delete(f"{STORAGE}/object/ai-models/gone.json").mock(
            return_value=httpx.Response(404)
        )
        _backend().delete(Bucket.AI_MODELS, "gone.json")  # no raise

    @respx.mock
    def test_signed_url_is_absolute_and_carries_no_credential(self) -> None:
        respx.post(f"{STORAGE}/object/sign/source-documents/a/b.pdf").mock(
            return_value=httpx.Response(
                200,
                json={"signedURL": "/object/sign/source-documents/a/b.pdf?token=abc123"},
            )
        )
        signed = _backend().signed_url(
            Bucket.SOURCE_DOCUMENTS, "a/b.pdf", expires_in_seconds=120
        )
        assert signed.url.startswith(f"{STORAGE}/object/sign/")
        assert "token=abc123" in signed.url
        assert SECRET not in signed.url
        assert signed.expires_in_seconds == 120

    @respx.mock
    def test_signed_url_requests_the_requested_lifetime(self) -> None:
        route = respx.post(f"{STORAGE}/object/sign/ai-models/m.json").mock(
            return_value=httpx.Response(200, json={"signedURL": "/object/sign/x?token=t"})
        )
        _backend().signed_url(Bucket.AI_MODELS, "m.json", expires_in_seconds=60)
        import json as _json

        assert _json.loads(route.calls[0].request.content)["expiresIn"] == 60

    @respx.mock
    def test_list_parses_object_metadata(self) -> None:
        respx.post(f"{STORAGE}/object/list/ai-models").mock(
            return_value=httpx.Response(
                200,
                json=[
                    {"name": "m.json", "metadata": {"size": 42, "mimetype": "application/json"}}
                ],
            )
        )
        items = _backend().list(Bucket.AI_MODELS)
        assert len(items) == 1
        assert items[0].size == 42
        assert items[0].content_type == "application/json"

    @respx.mock
    def test_a_key_is_url_encoded(self) -> None:
        route = respx.get(f"{STORAGE}/object/ai-models/a/b-c_1.json").mock(
            return_value=httpx.Response(200, content=b"x")
        )
        _backend().download(Bucket.AI_MODELS, "a/b-c_1.json")
        assert route.called

    def test_unsafe_keys_never_reach_the_network(self) -> None:
        with respx.mock:
            with pytest.raises(UnsafeObjectKeyError):
                _backend().download(Bucket.AI_MODELS, "../../secret")
            assert len(respx.calls) == 0


class TestSupabaseBucketVerification:
    def _mock_buckets(self, router, *, public: set[str] = frozenset(), missing=frozenset()):
        for bucket in Bucket:
            if bucket.value in missing:
                router.get(f"{STORAGE}/bucket/{bucket.value}").mock(
                    return_value=httpx.Response(404, json={"error": "not found"})
                )
                continue
            router.get(f"{STORAGE}/bucket/{bucket.value}").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "id": bucket.value,
                        "name": bucket.value,
                        "public": bucket.value in public,
                        "created_at": "2026-12-16T00:00:00Z",
                    },
                )
            )

    @respx.mock
    def test_all_four_buckets_verify_as_private(self) -> None:
        self._mock_buckets(respx)
        health = _backend().health()
        assert health.reachable
        assert set(health.buckets) == {b.value for b in Bucket}
        assert all(info["exists"] for info in health.buckets.values())
        assert all(info["public"] is False for info in health.buckets.values())
        assert health.ok

    @respx.mock
    def test_a_public_bucket_fails_the_health_check(self) -> None:
        """A world-readable bucket is a security failure, not a warning."""
        self._mock_buckets(respx, public={"source-documents"})
        health = _backend().health()
        assert health.ok is False
        entry = health.buckets["source-documents"]
        assert entry["public"] is True
        assert "PUBLIC" in entry["error"]

    @respx.mock
    def test_a_missing_bucket_is_reported_not_created(self) -> None:
        self._mock_buckets(respx, missing={"ai-models"})
        health = _backend().health()
        assert health.buckets["ai-models"]["exists"] is False
        assert health.ok is False
        # Nothing attempted to create it.
        assert not [c for c in respx.calls if c.request.method == "POST"]

    @respx.mock
    def test_bucket_info_raises_for_a_missing_bucket(self) -> None:
        respx.get(f"{STORAGE}/bucket/ai-models").mock(
            return_value=httpx.Response(404, json={})
        )
        with pytest.raises(BucketNotFoundError, match="never creates"):
            _backend().bucket_info(Bucket.AI_MODELS)


class TestSupabaseErrorBodyMapping:
    """Supabase reports a logical 404 as HTTP 400 with the real status in the body.

    Found against the live project: mapping on the HTTP status alone turned
    every missing object into a generic failure, which surfaced to API clients
    as 502 instead of 404.
    """

    NOT_FOUND_BODY = {
        "statusCode": "404",
        "error": "not_found",
        "message": "Object not found",
        "code": "NoSuchKey",
    }
    NO_BUCKET_BODY = {
        "statusCode": "404",
        "error": "Bucket not found",
        "message": "Bucket not found",
        "code": "NoSuchBucket",
    }

    @respx.mock
    def test_http_400_with_a_404_body_is_object_not_found(self) -> None:
        respx.get(f"{STORAGE}/object/ai-models/gone.json").mock(
            return_value=httpx.Response(400, json=self.NOT_FOUND_BODY)
        )
        with pytest.raises(ObjectNotFoundError):
            _backend().download(Bucket.AI_MODELS, "gone.json")

    @respx.mock
    def test_http_400_with_a_nosuchbucket_body_is_bucket_not_found(self) -> None:
        respx.get(f"{STORAGE}/bucket/ai-models").mock(
            return_value=httpx.Response(400, json=self.NO_BUCKET_BODY)
        )
        with pytest.raises(BucketNotFoundError, match="never creates"):
            _backend().bucket_info(Bucket.AI_MODELS)

    @respx.mock
    def test_a_missing_bucket_still_fails_the_health_check(self) -> None:
        for bucket in Bucket:
            respx.get(f"{STORAGE}/bucket/{bucket.value}").mock(
                return_value=httpx.Response(400, json=self.NO_BUCKET_BODY)
            )
        health = _backend().health()
        assert health.ok is False
        assert all(info["exists"] is False for info in health.buckets.values())

    @respx.mock
    def test_head_on_a_missing_object_reports_absent(self) -> None:
        respx.head(f"{STORAGE}/object/ai-models/gone.json").mock(
            return_value=httpx.Response(400)
        )
        assert _backend().exists(Bucket.AI_MODELS, "gone.json") is False

    @respx.mock
    def test_a_duplicate_body_maps_to_file_exists(self) -> None:
        respx.post(f"{STORAGE}/object/ai-models/m.json").mock(
            return_value=httpx.Response(
                400,
                json={"statusCode": "409", "code": "Duplicate", "message": "exists"},
            )
        )
        with pytest.raises(FileExistsError, match="upsert=True"):
            _backend().upload(
                Bucket.AI_MODELS, "m.json", b"{}", content_type="application/json"
            )

    @respx.mock
    def test_an_unparseable_error_body_still_raises_storage_error(self) -> None:
        respx.get(f"{STORAGE}/object/ai-models/m.json").mock(
            return_value=httpx.Response(500, content=b"<html>gateway</html>")
        )
        with pytest.raises(StorageError, match="HTTP 500"):
            _backend().download(Bucket.AI_MODELS, "m.json")

    @respx.mock
    def test_an_error_message_from_supabase_is_not_echoed(self) -> None:
        """Provider error text can carry request context; it must not leak."""
        respx.get(f"{STORAGE}/object/ai-models/m.json").mock(
            return_value=httpx.Response(
                400,
                json={
                    "statusCode": "400",
                    "message": "internal detail with s3 path /secret/bucket",
                    "code": "WeirdFailure",
                },
            )
        )
        with pytest.raises(StorageError) as excinfo:
            _backend().download(Bucket.AI_MODELS, "m.json")
        assert "secret/bucket" not in str(excinfo.value)


class TestDeclaredLimitsMatchTheRealBuckets:
    """Policy ceilings must not be looser than the buckets' own limits.

    A looser local ceiling lets an upload pass validation here and then be
    refused by Supabase, turning a clear 413 into an opaque upstream error.
    Live bucket limits verified against the project: 50 MB for
    source-documents / knowledge-packages / ai-models, 10 MB for
    agricultural-images.
    """

    LIVE_LIMITS = {
        "source-documents": 52428800,
        "agricultural-images": 10485760,
        "knowledge-packages": 52428800,
        "ai-models": 52428800,
    }

    def test_no_policy_exceeds_its_bucket_limit(self) -> None:
        for bucket, policy in BUCKET_POLICIES.items():
            live = self.LIVE_LIMITS[bucket.value]
            assert policy.max_bytes <= live, (
                f"{bucket.value}: policy allows {policy.max_bytes} but the bucket "
                f"is capped at {live}"
            )

    @respx.mock
    def test_health_reports_drift_when_a_policy_is_too_loose(
        self, monkeypatch
    ) -> None:
        from pydantic import SecretStr

        from app.core.config import settings
        from app.services.health import storage_health
        from app.storage import reset_storage_cache
        from app.storage.buckets import BucketPolicy

        # Declare a deliberately oversized ceiling for one bucket.
        original = BUCKET_POLICIES[Bucket.AI_MODELS]
        monkeypatch.setitem(
            BUCKET_POLICIES,
            Bucket.AI_MODELS,
            BucketPolicy(
                description=original.description,
                required_capability=original.required_capability,
                allowed_content_types=original.allowed_content_types,
                max_bytes=999 * 1024 * 1024,
            ),
        )
        monkeypatch.setattr(settings, "storage_backend", "supabase")
        monkeypatch.setattr(settings, "supabase_url", PROJECT)
        monkeypatch.setattr(settings, "supabase_secret_key", SecretStr(SECRET))
        reset_storage_cache()
        try:
            for bucket in Bucket:
                respx.get(f"{STORAGE}/bucket/{bucket.value}").mock(
                    return_value=httpx.Response(
                        200,
                        json={
                            "id": bucket.value,
                            "public": False,
                            "file_size_limit": self.LIVE_LIMITS[bucket.value],
                        },
                    )
                )
            result = storage_health()
            # Drift is reported but is not itself a failure: uploads stay safe.
            assert result.ok is True
            assert any("ai-models" in entry for entry in result.info["size_limit_drift"])
        finally:
            reset_storage_cache()

    @respx.mock
    def test_no_drift_is_reported_when_policies_match(self, monkeypatch) -> None:
        from pydantic import SecretStr

        from app.core.config import settings
        from app.services.health import storage_health
        from app.storage import reset_storage_cache

        monkeypatch.setattr(settings, "storage_backend", "supabase")
        monkeypatch.setattr(settings, "supabase_url", PROJECT)
        monkeypatch.setattr(settings, "supabase_secret_key", SecretStr(SECRET))
        reset_storage_cache()
        try:
            for bucket in Bucket:
                respx.get(f"{STORAGE}/bucket/{bucket.value}").mock(
                    return_value=httpx.Response(
                        200,
                        json={
                            "id": bucket.value,
                            "public": False,
                            "file_size_limit": self.LIVE_LIMITS[bucket.value],
                        },
                    )
                )
            result = storage_health()
            assert result.info["size_limit_drift"] == []
            assert result.ok is True
        finally:
            reset_storage_cache()
