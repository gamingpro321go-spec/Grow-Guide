"""API integration: the document library, viewer, lifecycle and review.

These tests exercise the administrative surface over the already-tested
extraction engine. The point of interest is the boundary: that the API cannot
be used to retain content the permission gate would refuse, that revision
history stays reachable, and that roles are enforced.
"""
from __future__ import annotations

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.collectors import safety
from app.database.models import DocumentStatus, KnowledgeSource, SourceDocument, User
from app.processing.documents import register_document
from app.services.sources import record_permission
from tests.conftest import auth_headers

DOC_URL = "https://agritech.tnau.ac.in/agriculture/paddy-guide.html"

DOC_HTML = """<html lang="en"><head><title>Paddy Cultivation Guide</title>
<meta name="author" content="TNAU Extension"></head>
<body>
<h1>Paddy Cultivation</h1>
<p>Paddy requires a well puddled clay loam soil with good water retention.</p>
<h2>Spacing</h2>
<p>Adopt a spacing of 20 cm between rows and 10 cm between plants.</p>
<table><tr><th>Stage</th><th>Days</th></tr><tr><td>Nursery</td><td>25</td></tr></table>
</body></html>
"""


@pytest.fixture(autouse=True)
def _pin_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(safety, "resolve_host", lambda host: ["93.184.216.34"])


@pytest.fixture
def mocked_doc():
    with respx.mock(assert_all_called=False) as router:
        router.get(DOC_URL).mock(
            return_value=httpx.Response(
                200,
                text=DOC_HTML,
                headers={"content-type": "text/html; charset=utf-8"},
            )
        )
        yield router


@pytest.fixture
def blocked_document(db: Session, tnau_source: KnowledgeSource) -> SourceDocument:
    """A registered document on a source with NO extraction permission."""
    document = register_document(db, source=tnau_source, url=DOC_URL, title="Paddy guide")
    db.commit()
    return document


@pytest.fixture
def permitted_document(db: Session, tnau_source: KnowledgeSource) -> SourceDocument:
    """A registered document on a source that may be extracted."""
    record_permission(
        db,
        source=tnau_source,
        status="extraction_allowed",
        basis="Written permission on file for extension text, non-commercial advisory use.",
    )
    document = register_document(db, source=tnau_source, url=DOC_URL, title="Paddy guide")
    db.commit()
    return document


class TestPermissionBoundary:
    def test_registered_document_without_permission_is_blocked(
        self, blocked_document: SourceDocument
    ) -> None:
        assert blocked_document.status is DocumentStatus.PERMISSION_BLOCKED

    def test_ingest_is_refused_and_makes_no_request(
        self,
        client: TestClient,
        admin_headers: dict,
        blocked_document: SourceDocument,
        mocked_doc,
    ) -> None:
        response = client.post(
            f"/api/v1/documents/{blocked_document.id}/ingest",
            json={"force": False},
            headers=admin_headers,
        )
        assert response.status_code == 403
        assert "extract_content" in response.json()["detail"]
        # The gate runs before the network: nothing was fetched.
        assert len(mocked_doc.calls) == 0

    def test_reprocess_is_refused_without_permission(
        self,
        client: TestClient,
        admin_headers: dict,
        blocked_document: SourceDocument,
        mocked_doc,
    ) -> None:
        response = client.post(
            f"/api/v1/documents/{blocked_document.id}/reprocess", headers=admin_headers
        )
        assert response.status_code == 403
        assert len(mocked_doc.calls) == 0


class TestIngestAndViewer:
    def _ingest(self, client: TestClient, headers: dict, document_id) -> dict:
        response = client.post(
            f"/api/v1/documents/{document_id}/ingest",
            json={"force": False},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        return response.json()

    def test_ingest_extracts_and_reports_real_counters(
        self,
        client: TestClient,
        admin_headers: dict,
        permitted_document: SourceDocument,
        mocked_doc,
    ) -> None:
        body = self._ingest(client, admin_headers, permitted_document.id)

        assert body["fetched"] is True
        assert body["extracted"] is True
        assert body["content_sha256"]
        assert body["section_count"] > 0
        assert body["document"]["title"] == "Paddy Cultivation Guide"
        assert body["document"]["character_count"] > 0
        # Provenance is stamped onto the document, not just the source.
        assert body["document"]["permission_status_at_extraction"] == "extraction_allowed"

    def test_sections_preserve_order_and_tables(
        self,
        client: TestClient,
        admin_headers: dict,
        permitted_document: SourceDocument,
        mocked_doc,
    ) -> None:
        self._ingest(client, admin_headers, permitted_document.id)
        sections = client.get(
            f"/api/v1/documents/{permitted_document.id}/sections", headers=admin_headers
        ).json()

        assert sections
        assert [s["ordinal"] for s in sections] == sorted(s["ordinal"] for s in sections)
        tables = [s for s in sections if s["kind"] == "table"]
        assert tables, "the table in the fixture should be extracted as a table section"
        assert tables[0]["table_data"], "row/column grid must be preserved"

    def test_section_filtering(
        self,
        client: TestClient,
        admin_headers: dict,
        permitted_document: SourceDocument,
        mocked_doc,
    ) -> None:
        self._ingest(client, admin_headers, permitted_document.id)
        headings = client.get(
            f"/api/v1/documents/{permitted_document.id}/sections?kind=heading",
            headers=admin_headers,
        ).json()
        assert all(s["kind"] == "heading" for s in headings)

    def test_document_text_is_opt_in(
        self,
        client: TestClient,
        admin_headers: dict,
        permitted_document: SourceDocument,
        mocked_doc,
    ) -> None:
        self._ingest(client, admin_headers, permitted_document.id)
        without = client.get(
            f"/api/v1/documents/{permitted_document.id}", headers=admin_headers
        ).json()
        assert without["cleaned_text"] is None

        with_text = client.get(
            f"/api/v1/documents/{permitted_document.id}?include_text=true",
            headers=admin_headers,
        ).json()
        assert with_text["cleaned_text"]
        assert "puddled clay loam" in with_text["cleaned_text"]


class TestRevisionHistory:
    def test_reprocess_creates_a_revision_and_keeps_the_old_one(
        self,
        client: TestClient,
        admin_headers: dict,
        permitted_document: SourceDocument,
        db: Session,
        mocked_doc,
    ) -> None:
        client.post(
            f"/api/v1/documents/{permitted_document.id}/ingest",
            json={"force": False},
            headers=admin_headers,
        )
        again = client.post(
            f"/api/v1/documents/{permitted_document.id}/reprocess", headers=admin_headers
        )
        assert again.status_code == 200, again.text
        new_id = again.json()["document"]["id"]

        db.expire_all()
        revisions = (
            db.query(SourceDocument)
            .filter(SourceDocument.url == DOC_URL)
            .order_by(SourceDocument.revision)
            .all()
        )
        assert len(revisions) >= 2, "the earlier revision must be preserved"
        assert sum(1 for r in revisions if r.is_current) == 1

        detail = client.get(f"/api/v1/documents/{new_id}", headers=admin_headers).json()
        assert len(detail["revisions"]) >= 2
        assert sum(1 for r in detail["revisions"] if r["is_current"]) == 1

    def test_listing_hides_superseded_revisions_by_default(
        self,
        client: TestClient,
        admin_headers: dict,
        permitted_document: SourceDocument,
        mocked_doc,
    ) -> None:
        client.post(
            f"/api/v1/documents/{permitted_document.id}/ingest",
            json={"force": False},
            headers=admin_headers,
        )
        client.post(
            f"/api/v1/documents/{permitted_document.id}/reprocess", headers=admin_headers
        )

        current = client.get("/api/v1/documents", headers=admin_headers).json()
        everything = client.get(
            "/api/v1/documents?current_only=false", headers=admin_headers
        ).json()
        assert everything["total"] > current["total"]
        assert all(d["is_current"] for d in current["items"])


class TestListingAndStatistics:
    def test_filters_and_search(
        self,
        client: TestClient,
        admin_headers: dict,
        permitted_document: SourceDocument,
        mocked_doc,
    ) -> None:
        client.post(
            f"/api/v1/documents/{permitted_document.id}/ingest",
            json={"force": False},
            headers=admin_headers,
        )
        assert client.get("/api/v1/documents?search=paddy", headers=admin_headers).json()[
            "total"
        ] >= 1
        assert (
            client.get(
                "/api/v1/documents?search=zzzznomatch", headers=admin_headers
            ).json()["total"]
            == 0
        )
        typed = client.get("/api/v1/documents?type=html", headers=admin_headers).json()
        assert all(d["document_type"] == "html" for d in typed["items"])

    def test_statistics_match_the_database(
        self,
        client: TestClient,
        admin_headers: dict,
        permitted_document: SourceDocument,
        db: Session,
        mocked_doc,
    ) -> None:
        client.post(
            f"/api/v1/documents/{permitted_document.id}/ingest",
            json={"force": False},
            headers=admin_headers,
        )
        stats = client.get("/api/v1/documents/statistics", headers=admin_headers).json()
        db.expire_all()
        current = (
            db.query(SourceDocument).filter(SourceDocument.is_current.is_(True)).count()
        )
        assert stats["total"] == current
        assert stats["sections"] > 0

    def test_statistics_are_zero_on_an_empty_library(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        stats = client.get("/api/v1/documents/statistics", headers=admin_headers).json()
        assert stats["total"] == 0
        assert stats["sections"] == 0

    def test_unknown_document_is_404(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        import uuid as _uuid

        assert (
            client.get(
                f"/api/v1/documents/{_uuid.uuid4()}", headers=admin_headers
            ).status_code
            == 404
        )


class TestReviewWorkflow:
    def test_reviewer_can_approve(
        self,
        client: TestClient,
        admin_headers: dict,
        reviewer_user: User,
        permitted_document: SourceDocument,
        mocked_doc,
    ) -> None:
        client.post(
            f"/api/v1/documents/{permitted_document.id}/ingest",
            json={"force": False},
            headers=admin_headers,
        )
        headers = auth_headers(client, reviewer_user.email)
        response = client.post(
            f"/api/v1/documents/{permitted_document.id}/review",
            json={"approved": True, "notes": "Checked spacing against the source table."},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "approved"
        assert response.json()["review_notes"]

    def test_rejection_is_recorded(
        self,
        client: TestClient,
        admin_headers: dict,
        reviewer_user: User,
        permitted_document: SourceDocument,
        mocked_doc,
    ) -> None:
        client.post(
            f"/api/v1/documents/{permitted_document.id}/ingest",
            json={"force": False},
            headers=admin_headers,
        )
        headers = auth_headers(client, reviewer_user.email)
        response = client.post(
            f"/api/v1/documents/{permitted_document.id}/review",
            json={"approved": False, "notes": "Tables garbled; re-extract needed."},
            headers=headers,
        )
        assert response.status_code == 200
        assert response.json()["status"] == "rejected"

    def test_viewer_cannot_review(
        self,
        client: TestClient,
        viewer_headers: dict,
        permitted_document: SourceDocument,
    ) -> None:
        response = client.post(
            f"/api/v1/documents/{permitted_document.id}/review",
            json={"approved": True},
            headers=viewer_headers,
        )
        assert response.status_code == 403

    def test_viewer_cannot_ingest(
        self,
        client: TestClient,
        viewer_headers: dict,
        permitted_document: SourceDocument,
        mocked_doc,
    ) -> None:
        response = client.post(
            f"/api/v1/documents/{permitted_document.id}/ingest",
            json={"force": False},
            headers=viewer_headers,
        )
        assert response.status_code == 403
        assert len(mocked_doc.calls) == 0

    def test_unauthenticated_access_is_refused(
        self, client: TestClient, permitted_document: SourceDocument
    ) -> None:
        assert client.get("/api/v1/documents").status_code == 401
        assert (
            client.post(f"/api/v1/documents/{permitted_document.id}/ingest", json={}).status_code
            == 401
        )
