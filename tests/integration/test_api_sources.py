"""API integration: authentication, RBAC, source registry, permission ledger."""
from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import AuditLog, KnowledgeSource, PermissionStatus
from tests.conftest import ADMIN_PASSWORD

TNAU_PAYLOAD = {
    "name": "TNAU Agritech Portal",
    "base_url": "https://agritech.tnau.ac.in/",
    "category": "agriculture",
    "organisation": "Tamil Nadu Agricultural University",
    "region": "Tamil Nadu, India",
    "languages": ["en", "ta"],
    "collection_scope": "domain_discovery",
    "crawl_depth": 2,
    "permitted_file_types": ["text/html", "application/pdf"],
}


class TestAuthentication:
    def test_unauthenticated_requests_are_rejected(self, client: TestClient) -> None:
        assert client.get("/api/v1/sources").status_code == 401
        assert client.get("/api/v1/overview").status_code == 401

    def test_login_and_me(self, client: TestClient, admin_user) -> None:
        response = client.post(
            "/api/v1/auth/login",
            data={"username": admin_user.email, "password": ADMIN_PASSWORD},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["token_type"] == "bearer"
        assert body["user"]["role"] == "admin"

        me = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {body['access_token']}"},
        )
        assert me.status_code == 200
        assert me.json()["email"] == admin_user.email

    def test_wrong_password_is_rejected_and_audited(
        self, client: TestClient, admin_user, db: Session
    ) -> None:
        response = client.post(
            "/api/v1/auth/login",
            data={"username": admin_user.email, "password": "wrong-password-123"},
        )
        assert response.status_code == 401
        logs = db.query(AuditLog).filter(AuditLog.action == "auth.login_failed").all()
        assert len(logs) == 1
        assert logs[0].outcome == "failure"

    def test_invalid_token_is_rejected(self, client: TestClient) -> None:
        response = client.get(
            "/api/v1/sources", headers={"Authorization": "Bearer not-a-real-token"}
        )
        assert response.status_code == 401

    def test_health_is_public(self, client: TestClient) -> None:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"


class TestRoleBasedAccess:
    def test_viewer_may_read_but_not_register(
        self, client: TestClient, viewer_headers: dict
    ) -> None:
        assert client.get("/api/v1/sources", headers=viewer_headers).status_code == 200
        response = client.post("/api/v1/sources", json=TNAU_PAYLOAD, headers=viewer_headers)
        assert response.status_code == 403
        # The refusal names the capability and the roles that hold it, so an
        # operator knows what to ask for rather than just being told no.
        detail = response.json()["detail"]
        assert "does not hold 'collect'" in detail
        assert "data_collector" in detail

    def test_viewer_may_not_record_permissions(
        self, client: TestClient, viewer_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/permissions",
            json={"status": "extraction_allowed", "basis": "x"},
            headers=viewer_headers,
        )
        assert response.status_code == 403

    def test_viewer_may_not_create_users(
        self, client: TestClient, viewer_headers: dict
    ) -> None:
        response = client.post(
            "/api/v1/auth/users",
            json={"email": "x@y.test", "password": "Abcdefgh1234!", "role": "viewer"},
            headers=viewer_headers,
        )
        assert response.status_code == 403


class TestSourceRegistry:
    def test_register_tnau(self, client: TestClient, admin_headers: dict) -> None:
        response = client.post("/api/v1/sources", json=TNAU_PAYLOAD, headers=admin_headers)
        assert response.status_code == 201, response.text
        body = response.json()

        assert body["name"] == "TNAU Agritech Portal"
        assert body["domain"] == "tnau.ac.in"
        assert body["base_url"] == "https://agritech.tnau.ac.in/"
        assert body["robots_url"] == "https://agritech.tnau.ac.in/robots.txt"
        # A new source starts with no permission at all.
        assert body["permission_status"] == "pending"

    def test_registration_blocks_every_capability_by_default(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        body = client.post(
            "/api/v1/sources", json=TNAU_PAYLOAD, headers=admin_headers
        ).json()
        assert all(c["allowed"] is False for c in body["capabilities"])
        assert any("Content extraction is BLOCKED" in g for g in body["permission_gaps"])

    def test_registration_is_audited(
        self, client: TestClient, admin_headers: dict, db: Session
    ) -> None:
        client.post("/api/v1/sources", json=TNAU_PAYLOAD, headers=admin_headers)
        log = db.query(AuditLog).filter(AuditLog.action == "source.registered").one()
        assert "TNAU" in log.summary
        assert log.actor_email == "admin@foundry.test"

    def test_duplicate_url_is_refused(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        client.post("/api/v1/sources", json=TNAU_PAYLOAD, headers=admin_headers)
        again = client.post("/api/v1/sources", json=TNAU_PAYLOAD, headers=admin_headers)
        assert again.status_code == 409

    def test_invalid_url_is_refused(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        payload = {**TNAU_PAYLOAD, "base_url": "file:///etc/passwd"}
        response = client.post("/api/v1/sources", json=payload, headers=admin_headers)
        assert response.status_code == 422

    def test_registration_cannot_self_grant_extraction(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        # The create schema only admits pending/discovery_allowed/restricted/rejected.
        payload = {**TNAU_PAYLOAD, "permission_status": "extraction_allowed"}
        response = client.post("/api/v1/sources", json=payload, headers=admin_headers)
        assert response.status_code == 422

    def test_patch_cannot_change_permission_status(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.patch(
            f"/api/v1/sources/{tnau_source.id}",
            json={"notes": "updated", "permission_status": "redistribution_allowed"},
            headers=admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["permission_status"] == "pending"

    def test_list_and_filter(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        listed = client.get("/api/v1/sources", headers=admin_headers).json()
        assert len(listed) == 1
        filtered = client.get(
            "/api/v1/sources?permission_status=restricted", headers=admin_headers
        ).json()
        assert filtered == []
        searched = client.get("/api/v1/sources?search=tnau", headers=admin_headers).json()
        assert len(searched) == 1


class TestPermissionLedger:
    def test_discovery_grant_unlocks_only_discovery(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/permissions",
            json={
                "status": "discovery_allowed",
                "basis": "robots.txt permits crawling; metadata only, no content retained.",
            },
            headers=admin_headers,
        )
        assert response.status_code == 201
        capabilities = {c["capability"]: c["allowed"] for c in response.json()["capabilities"]}
        assert capabilities["discover_metadata"] is True
        assert capabilities["extract_content"] is False
        assert capabilities["redistribute"] is False
        assert capabilities["download_images"] is False

    def test_extraction_grant_requires_a_legal_basis(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/permissions",
            json={"status": "extraction_allowed"},
            headers=admin_headers,
        )
        assert response.status_code == 422
        assert "requires a legal basis" in response.json()["detail"]

    def test_extraction_grant_with_basis_is_accepted(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/permissions",
            json={
                "status": "extraction_allowed",
                "basis": "Written email permission from the TNAU portal administrator.",
                "evidence_url": "https://agritech.tnau.ac.in/permission-notice",
                "contact_name": "Portal Administrator",
                "granted_on": "2026-01-15",
            },
            headers=admin_headers,
        )
        assert response.status_code == 201
        capabilities = {c["capability"]: c["allowed"] for c in response.json()["capabilities"]}
        assert capabilities["extract_content"] is True
        assert capabilities["redistribute"] is False

    def test_history_is_append_only_with_one_current_grant(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource, db: Session
    ) -> None:
        for status_value in ("discovery_allowed", "restricted"):
            client.post(
                f"/api/v1/sources/{tnau_source.id}/permissions",
                json={"status": status_value, "basis": "audit trail test"},
                headers=admin_headers,
            )
        detail = client.get(
            f"/api/v1/sources/{tnau_source.id}", headers=admin_headers
        ).json()
        assert len(detail["permission_history"]) == 2
        assert detail["current_permission"]["status"] == "restricted"
        assert sum(1 for p in detail["permission_history"] if p["is_current"]) == 1

        db.expire_all()
        source = db.get(KnowledgeSource, tnau_source.id)
        assert source.permission_status is PermissionStatus.RESTRICTED

    def test_permission_changes_are_audited(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource, db: Session
    ) -> None:
        client.post(
            f"/api/v1/sources/{tnau_source.id}/permissions",
            json={"status": "discovery_allowed", "basis": "test"},
            headers=admin_headers,
        )
        log = db.query(AuditLog).filter(
            AuditLog.action == "source.permission_recorded"
        ).one()
        assert log.payload["from"] == "pending"
        assert log.payload["to"] == "discovery_allowed"

    def test_permission_model_reference_is_served(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        body = client.get(
            "/api/v1/sources/permission-model/reference", headers=admin_headers
        ).json()
        assert body["statuses"]["discovery_allowed"]["grants"] == ["discover_metadata"]
        assert any("not permission" in p for p in body["principles"])
