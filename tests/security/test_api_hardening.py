"""API-level security: rate limiting, headers, input validation, authz."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.auth.security import WeakPasswordError, hash_password, verify_password
from app.database.models import KnowledgeSource


class TestRateLimiting:
    def test_login_attempts_are_rate_limited(self, client: TestClient) -> None:
        # The limiter protects against credential stuffing: 10 per minute.
        codes = [
            client.post(
                "/api/v1/auth/login",
                data={"username": "nobody@foundry.test", "password": "whatever-123"},
            ).status_code
            for _ in range(12)
        ]
        assert codes.count(401) == 10
        assert codes[-1] == 429

    def test_rate_limited_response_tells_the_client_when_to_retry(
        self, client: TestClient
    ) -> None:
        last = None
        for _ in range(12):
            last = client.post(
                "/api/v1/auth/login",
                data={"username": "nobody@foundry.test", "password": "whatever-123"},
            )
        assert last.status_code == 429
        assert last.headers["retry-after"] == "60"


class TestSecurityHeaders:
    def test_responses_carry_hardening_headers(self, client: TestClient) -> None:
        headers = client.get("/health").headers
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["x-frame-options"] == "DENY"
        assert headers["referrer-policy"] == "no-referrer"
        assert "frame-ancestors 'none'" in headers["content-security-policy"]


class TestPasswordHandling:
    def test_passwords_are_hashed_not_stored(self, admin_user) -> None:
        assert admin_user.hashed_password != "Foundry-Test-1234!"
        assert admin_user.hashed_password.startswith("$2")

    @pytest.mark.parametrize(
        "weak",
        [
            "short1!A",            # too short
            "alllowercaseletters",  # single character class
            "ALLUPPERCASELETTERS",
            "1234567890123456",
        ],
    )
    def test_weak_passwords_are_rejected(self, weak: str) -> None:
        with pytest.raises(WeakPasswordError):
            hash_password(weak)

    def test_overlong_password_is_rejected_rather_than_truncated(self) -> None:
        # bcrypt silently ignores bytes past 72; failing loudly is safer.
        with pytest.raises(WeakPasswordError):
            hash_password("A1!" + "x" * 80)

    def test_malformed_stored_hash_fails_closed(self) -> None:
        assert verify_password("anything", "not-a-bcrypt-hash") is False

    def test_api_rejects_a_weak_password(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        response = client.post(
            "/api/v1/auth/users",
            json={"email": "weak@foundry.test", "password": "short", "role": "viewer"},
            headers=admin_headers,
        )
        assert response.status_code == 422


class TestInputValidation:
    @pytest.mark.parametrize(
        "bad_url",
        [
            "file:///etc/passwd",
            "ftp://agritech.tnau.ac.in/",
            "javascript:alert(1)",
            "https://user:pass@agritech.tnau.ac.in/",
            "http://169.254.169.254/latest/meta-data/",
            "not-a-url-at-all",
        ],
    )
    def test_malicious_source_urls_are_refused(
        self, client: TestClient, admin_headers: dict, bad_url: str
    ) -> None:
        response = client.post(
            "/api/v1/sources",
            json={
                "name": "Malicious",
                "base_url": bad_url,
                "category": "agriculture",
            },
            headers=admin_headers,
        )
        # Either schema validation (422) or, for the metadata IP, registration
        # succeeds only to be blocked at request time -- never a 201 + fetch.
        assert response.status_code in (400, 422), response.text

    def test_crawl_depth_is_bounded(self, client: TestClient, admin_headers: dict) -> None:
        response = client.post(
            "/api/v1/sources",
            json={
                "name": "Too deep",
                "base_url": "https://agritech.tnau.ac.in/",
                "category": "agriculture",
                "crawl_depth": 99,
            },
            headers=admin_headers,
        )
        assert response.status_code == 422

    def test_discovery_url_cap_is_bounded(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/discovery",
            json={"max_urls": 10_000_000},
            headers=admin_headers,
        )
        assert response.status_code == 422

    def test_unknown_permission_status_is_refused(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/permissions",
            json={"status": "totally_allowed", "basis": "made up"},
            headers=admin_headers,
        )
        assert response.status_code == 422

    def test_invalid_uuid_path_is_refused(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        assert client.get("/api/v1/sources/not-a-uuid", headers=admin_headers).status_code == 422


class TestUnauthorizedPublishing:
    def test_package_endpoints_never_serve_an_unvalidated_artefact(
        self, client: TestClient
    ) -> None:
        # No version exists, so nothing may be served -- not even a stub.
        assert client.get("/api/v1/packages")        .json()["packages"] == []
        assert client.get("/api/v1/packages/core/download").status_code == 404

    def test_a_viewer_cannot_trigger_collection(
        self, client: TestClient, viewer_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/discovery",
            json={"max_urls": 5},
            headers=viewer_headers,
        )
        assert response.status_code == 403

    def test_a_viewer_cannot_run_a_job(
        self, client: TestClient, viewer_headers: dict
    ) -> None:
        import uuid

        response = client.post(
            f"/api/v1/jobs/{uuid.uuid4()}/run", headers=viewer_headers
        )
        # Authorisation is checked before existence.
        assert response.status_code == 403
