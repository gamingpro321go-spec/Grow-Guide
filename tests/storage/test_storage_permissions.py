"""Storage must never become a side door around the permission ledger.

TNAU holds ``discovery_allowed`` only. These tests pin that no TNAU document
can be stored while that remains true, through the service layer and through
the HTTP API.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import AuditLog, KnowledgeSource, User
from app.services import audit
from app.services.sources import record_permission
from app.storage import (
    Bucket,
    LocalStorageBackend,
    StoragePermissionError,
    StorageService,
    source_object_key,
)

PDF = b"%PDF-1.4 synthetic fixture, not source material"


@pytest.fixture
def service(tmp_path: Path) -> StorageService:
    return StorageService(LocalStorageBackend(tmp_path / "buckets"))


def _audit_actions(db: Session) -> list[str]:
    return [row.action for row in db.scalars(select(AuditLog))]


class TestPermissionGate:
    def test_tnau_document_upload_is_blocked_at_discovery_allowed(
        self, db: Session, service: StorageService, tnau_source: KnowledgeSource
    ) -> None:
        """The headline rule: discovery permission is not extraction permission."""
        record_permission(
            db,
            source=tnau_source,
            status="discovery_allowed",
            basis="Metadata-only audit honouring robots.txt.",
        )
        db.commit()

        with pytest.raises(StoragePermissionError) as excinfo:
            service.put_source_object(
                db,
                bucket=Bucket.SOURCE_DOCUMENTS,
                source=tnau_source,
                key=source_object_key(tnau_source, kind="documents", name="paddy.pdf"),
                data=PDF,
                content_type="application/pdf",
            )
        assert excinfo.value.decision.capability.value == "extract_content"
        assert "does not grant" in excinfo.value.decision.reason

    def test_a_blocked_upload_writes_nothing(
        self, db: Session, service: StorageService, tnau_source: KnowledgeSource
    ) -> None:
        record_permission(
            db, source=tnau_source, status="discovery_allowed", basis="metadata only"
        )
        db.commit()
        with pytest.raises(StoragePermissionError):
            service.put_source_object(
                db,
                bucket=Bucket.SOURCE_DOCUMENTS,
                source=tnau_source,
                key="sources/x/documents/a.pdf",
                data=PDF,
                content_type="application/pdf",
            )
        assert service.backend.list(Bucket.SOURCE_DOCUMENTS) == []

    def test_a_blocked_upload_is_audited(
        self, db: Session, service: StorageService, tnau_source: KnowledgeSource
    ) -> None:
        record_permission(
            db, source=tnau_source, status="discovery_allowed", basis="metadata only"
        )
        db.commit()
        with pytest.raises(StoragePermissionError):
            service.put_source_object(
                db,
                bucket=Bucket.SOURCE_DOCUMENTS,
                source=tnau_source,
                key="sources/x/documents/a.pdf",
                data=PDF,
                content_type="application/pdf",
            )
        db.commit()
        blocked = [
            row
            for row in db.scalars(select(AuditLog))
            if row.action == "storage.blocked"
        ]
        assert len(blocked) == 1
        assert blocked[0].outcome == "blocked"
        assert blocked[0].payload["required_capability"] == "extract_content"
        assert blocked[0].payload["permission_status"] == "discovery_allowed"

    def test_pending_permission_also_blocks(
        self, db: Session, service: StorageService, tnau_source: KnowledgeSource
    ) -> None:
        """No grant at all is at least as restrictive as discovery-only."""
        with pytest.raises(StoragePermissionError):
            service.put_source_object(
                db,
                bucket=Bucket.SOURCE_DOCUMENTS,
                source=tnau_source,
                key="sources/x/documents/a.pdf",
                data=PDF,
                content_type="application/pdf",
            )

    def test_extraction_permission_allows_a_document(
        self,
        db: Session,
        service: StorageService,
        tnau_source: KnowledgeSource,
        admin_user: User,
    ) -> None:
        """With a recorded legal basis, the same upload succeeds.

        The fixture source is used only to prove the gate opens; the payload is
        a synthetic fixture, not TNAU material.
        """
        record_permission(
            db,
            source=tnau_source,
            status="extraction_allowed",
            basis="Written permission on file from the rights holder (test fixture).",
            evidence_url="https://example.org/permission.pdf",
        )
        db.commit()

        write = service.put_source_object(
            db,
            bucket=Bucket.SOURCE_DOCUMENTS,
            source=tnau_source,
            key=source_object_key(tnau_source, kind="documents", name="fixture.pdf"),
            data=PDF,
            content_type="application/pdf",
            actor=audit.user_actor(admin_user),
        )
        db.commit()
        assert write.object.size == len(PDF)
        assert write.capability.value == "extract_content"
        assert "storage.object_stored" in _audit_actions(db)

    def test_extraction_permission_does_not_unlock_images(
        self, db: Session, service: StorageService, tnau_source: KnowledgeSource
    ) -> None:
        """Image binaries always need their own grant."""
        record_permission(
            db,
            source=tnau_source,
            status="extraction_allowed",
            basis="Written permission for text (test fixture).",
        )
        db.commit()
        with pytest.raises(StoragePermissionError) as excinfo:
            service.put_source_object(
                db,
                bucket=Bucket.AGRICULTURAL_IMAGES,
                source=tnau_source,
                key="sources/x/images/leaf.png",
                data=b"\x89PNG\r\n\x1a\n",
                content_type="image/png",
            )
        assert excinfo.value.decision.capability.value == "download_images"
        assert "image-level permission" in excinfo.value.decision.reason

    def test_an_image_grant_unlocks_the_image_bucket(
        self, db: Session, service: StorageService, tnau_source: KnowledgeSource
    ) -> None:
        record_permission(
            db,
            source=tnau_source,
            status="extraction_allowed",
            basis="Written permission including photographs (test fixture).",
            image_level_permission=True,
        )
        db.commit()
        write = service.put_source_object(
            db,
            bucket=Bucket.AGRICULTURAL_IMAGES,
            source=tnau_source,
            key="sources/x/images/leaf.png",
            data=b"\x89PNG\r\n\x1a\n",
            content_type="image/png",
        )
        assert write.object.bucket == "agricultural-images"

    def test_packages_require_redistribution_permission(
        self, db: Session, service: StorageService, tnau_source: KnowledgeSource
    ) -> None:
        record_permission(
            db,
            source=tnau_source,
            status="extraction_allowed",
            basis="Extraction only (test fixture).",
        )
        db.commit()
        with pytest.raises(StoragePermissionError) as excinfo:
            service.put_source_object(
                db,
                bucket=Bucket.KNOWLEDGE_PACKAGES,
                source=tnau_source,
                key="packages/tn-agriculture-1.0.0.sqlite",
                data=b"SQLite format 3\x00",
                content_type="application/x-sqlite3",
            )
        assert excinfo.value.decision.capability.value == "redistribute"

    def test_a_status_without_a_legal_basis_grants_nothing(
        self, db: Session, service: StorageService, tnau_source: KnowledgeSource
    ) -> None:
        """Flipping the status alone must not open the gate."""
        record_permission(
            db, source=tnau_source, status="extraction_allowed", basis=None
        )
        db.commit()
        with pytest.raises(StoragePermissionError) as excinfo:
            service.put_source_object(
                db,
                bucket=Bucket.SOURCE_DOCUMENTS,
                source=tnau_source,
                key="sources/x/documents/a.pdf",
                data=PDF,
                content_type="application/pdf",
            )
        assert "No legal basis is recorded" in excinfo.value.decision.reason

    def test_revoking_permission_closes_the_gate_immediately(
        self, db: Session, service: StorageService, tnau_source: KnowledgeSource
    ) -> None:
        record_permission(
            db,
            source=tnau_source,
            status="extraction_allowed",
            basis="Written permission (test fixture).",
        )
        db.commit()
        service.put_source_object(
            db,
            bucket=Bucket.SOURCE_DOCUMENTS,
            source=tnau_source,
            key="sources/x/documents/first.pdf",
            data=PDF,
            content_type="application/pdf",
        )
        db.commit()

        record_permission(
            db, source=tnau_source, status="restricted", basis="Rights holder objected."
        )
        db.commit()
        with pytest.raises(StoragePermissionError):
            service.put_source_object(
                db,
                bucket=Bucket.SOURCE_DOCUMENTS,
                source=tnau_source,
                key="sources/x/documents/second.pdf",
                data=PDF,
                content_type="application/pdf",
            )


class TestPlatformBuckets:
    def test_platform_objects_need_no_source_permission(
        self, db: Session, service: StorageService
    ) -> None:
        write = service.put_platform_object(
            db,
            bucket=Bucket.AI_MODELS,
            key="prompts/extract-v1.json",
            data=b'{"prompt": "..."}',
            content_type="application/json",
        )
        assert write.capability is None

    def test_a_source_bucket_cannot_be_written_as_platform_material(
        self, db: Session, service: StorageService
    ) -> None:
        """The permission-free path must not reach a source-derived bucket."""
        with pytest.raises(ValueError, match="use put_source_object"):
            service.put_platform_object(
                db,
                bucket=Bucket.SOURCE_DOCUMENTS,
                key="sneaky.pdf",
                data=PDF,
                content_type="application/pdf",
            )

    def test_a_source_bucket_check_requires_a_source(
        self, db: Session, service: StorageService
    ) -> None:
        with pytest.raises(ValueError, match="a source must be supplied"):
            service.check(db, Bucket.SOURCE_DOCUMENTS, None)


class TestStorageApi:
    def test_upload_requires_authentication(
        self, client: TestClient, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/storage/sources/{tnau_source.id}/objects",
            data={"bucket": "source-documents", "kind": "documents"},
            files={"file": ("a.pdf", PDF, "application/pdf")},
        )
        assert response.status_code == 401

    def test_upload_requires_an_administrator(
        self, client: TestClient, viewer_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/storage/sources/{tnau_source.id}/objects",
            data={"bucket": "source-documents", "kind": "documents"},
            files={"file": ("a.pdf", PDF, "application/pdf")},
            headers=viewer_headers,
        )
        assert response.status_code == 403

    def test_api_upload_is_blocked_for_a_discovery_only_source(
        self,
        client: TestClient,
        admin_headers: dict,
        db: Session,
        tnau_source: KnowledgeSource,
    ) -> None:
        record_permission(
            db, source=tnau_source, status="discovery_allowed", basis="metadata only"
        )
        db.commit()
        response = client.post(
            f"/api/v1/storage/sources/{tnau_source.id}/objects",
            data={"bucket": "source-documents", "kind": "documents"},
            files={"file": ("paddy.pdf", PDF, "application/pdf")},
            headers=admin_headers,
        )
        assert response.status_code == 403
        assert "extract_content" in response.json()["detail"]
        assert response.headers["X-Permission-Status"] == "discovery_allowed"

    def test_an_unknown_bucket_is_a_404(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/storage/sources/{tnau_source.id}/objects",
            data={"bucket": "not-a-bucket", "kind": "documents"},
            files={"file": ("a.pdf", PDF, "application/pdf")},
            headers=admin_headers,
        )
        assert response.status_code == 404
        assert "Unknown bucket" in response.json()["detail"]

    def test_an_empty_file_is_refused(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/storage/sources/{tnau_source.id}/objects",
            data={"bucket": "source-documents", "kind": "documents"},
            files={"file": ("empty.pdf", b"", "application/pdf")},
            headers=admin_headers,
        )
        assert response.status_code == 400

    def test_download_requires_authentication(self, client: TestClient) -> None:
        response = client.get("/api/v1/storage/objects/ai-models/m.json")
        assert response.status_code == 401

    def test_signed_url_requires_an_administrator(
        self, client: TestClient, viewer_headers: dict
    ) -> None:
        response = client.post(
            "/api/v1/storage/objects/ai-models/m.json/signed-url",
            headers=viewer_headers,
        )
        assert response.status_code == 403

    def test_bucket_listing_reports_all_four_as_private(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        body = client.get("/api/v1/storage/buckets", headers=admin_headers).json()
        names = {entry["bucket"] for entry in body["buckets"]}
        assert names == {
            "source-documents",
            "agricultural-images",
            "knowledge-packages",
            "ai-models",
        }
        assert all(entry["private"] for entry in body["buckets"])

    def test_bucket_listing_requires_authentication(self, client: TestClient) -> None:
        assert client.get("/api/v1/storage/buckets").status_code == 401

    def test_traversal_in_a_download_key_is_refused(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        response = client.get(
            "/api/v1/storage/objects/ai-models/..%2F..%2Fetc%2Fpasswd",
            headers=admin_headers,
        )
        assert response.status_code in (400, 404)
        assert "passwd" not in response.text or response.status_code == 400


class TestApiRoundTrip:
    """A permitted upload is retrievable through the authenticated API."""

    @pytest.fixture
    def permitted_source(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> KnowledgeSource:
        record_permission(
            db,
            source=tnau_source,
            status="extraction_allowed",
            basis="Written permission on file from the rights holder (test fixture).",
            evidence_url="https://example.org/permission.pdf",
        )
        db.commit()
        return tnau_source

    def test_upload_then_download_through_the_api(
        self,
        client: TestClient,
        admin_headers: dict,
        permitted_source: KnowledgeSource,
    ) -> None:
        upload = client.post(
            f"/api/v1/storage/sources/{permitted_source.id}/objects",
            data={"bucket": "source-documents", "kind": "documents"},
            files={"file": ("fixture.pdf", PDF, "application/pdf")},
            headers=admin_headers,
        )
        assert upload.status_code == 201, upload.text
        body = upload.json()
        assert body["bucket"] == "source-documents"
        assert body["size"] == len(PDF)
        assert body["checksum_sha256"]
        assert body["capability_required"] == "extract_content"

        download = client.get(
            f"/api/v1/storage/objects/source-documents/{body['key']}",
            headers=admin_headers,
        )
        assert download.status_code == 200
        assert download.content == PDF
        # Private material must not be cached by an intermediary.
        assert "no-store" in download.headers["cache-control"]

    def test_uploaded_objects_are_listed_per_source(
        self,
        client: TestClient,
        admin_headers: dict,
        permitted_source: KnowledgeSource,
    ) -> None:
        client.post(
            f"/api/v1/storage/sources/{permitted_source.id}/objects",
            data={"bucket": "source-documents", "kind": "documents"},
            files={"file": ("fixture.pdf", PDF, "application/pdf")},
            headers=admin_headers,
        )
        body = client.get(
            f"/api/v1/storage/sources/{permitted_source.id}/objects"
            "?bucket=source-documents",
            headers=admin_headers,
        ).json()
        assert body["total"] == 1
        assert body["items"][0]["key"].startswith(f"sources/{permitted_source.id}/")

    def test_a_signed_url_is_minted_for_a_stored_object(
        self,
        client: TestClient,
        admin_headers: dict,
        permitted_source: KnowledgeSource,
    ) -> None:
        upload = client.post(
            f"/api/v1/storage/sources/{permitted_source.id}/objects",
            data={"bucket": "source-documents", "kind": "documents"},
            files={"file": ("fixture.pdf", PDF, "application/pdf")},
            headers=admin_headers,
        ).json()
        signed = client.post(
            f"/api/v1/storage/objects/source-documents/{upload['key']}/signed-url"
            "?expires_in_seconds=60",
            headers=admin_headers,
        )
        assert signed.status_code == 200
        assert signed.json()["expires_in_seconds"] == 60
        assert signed.json()["bucket"] == "source-documents"

    def test_a_wrong_mime_type_is_refused_by_the_bucket_policy(
        self,
        client: TestClient,
        admin_headers: dict,
        permitted_source: KnowledgeSource,
    ) -> None:
        response = client.post(
            f"/api/v1/storage/sources/{permitted_source.id}/objects",
            data={"bucket": "source-documents", "kind": "documents"},
            files={"file": ("payload.exe", b"MZ", "application/x-msdownload")},
            headers=admin_headers,
        )
        # A rejected media type is a client error, not an upstream failure.
        assert response.status_code == 415
        assert "not accepted" in response.json()["detail"]

    def test_a_missing_object_download_is_a_404(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        response = client.get(
            "/api/v1/storage/objects/source-documents/sources/none/documents/x.pdf",
            headers=admin_headers,
        )
        assert response.status_code == 404
