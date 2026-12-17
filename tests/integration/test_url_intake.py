"""URL intake, ingestion preview and document registration.

This is the workflow an operator uses to say "here are the URLs I want
collected". The properties worth protecting are that intake fetches nothing,
that it cannot be used to pull a source onto a domain it does not own, and
that every rejected URL comes back with a reason rather than vanishing.
"""
from __future__ import annotations

import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import (
    DocumentStatus,
    KnowledgeSource,
    PageDiscoveryStatus,
    SourceDocument,
    SourcePage,
)
from app.services.sources import record_permission
from app.services.url_intake import MAX_URLS_PER_REQUEST, parse_url_text

BASE = "https://agritech.tnau.ac.in"


@pytest.fixture
def no_network():
    """Assert the whole flow makes zero outbound requests."""
    with respx.mock(assert_all_called=False) as router:
        yield router


class TestUrlTextParsing:
    def test_newline_list(self) -> None:
        assert parse_url_text("https://a.test/1\nhttps://a.test/2") == [
            "https://a.test/1",
            "https://a.test/2",
        ]

    def test_blank_lines_and_comments_are_skipped(self) -> None:
        text = "\n# a comment\nhttps://a.test/1\n\n   \nhttps://a.test/2\n"
        assert parse_url_text(text) == ["https://a.test/1", "https://a.test/2"]

    def test_csv_with_url_column(self) -> None:
        text = "title,url,notes\nPaddy,https://a.test/p,extension\nRagi,https://a.test/r,bulletin\n"
        assert parse_url_text(text) == ["https://a.test/p", "https://a.test/r"]

    def test_csv_with_link_column(self) -> None:
        text = "name,link\nA,https://a.test/a\n"
        assert parse_url_text(text) == ["https://a.test/a"]

    def test_semicolon_csv(self) -> None:
        text = "title;url\nA;https://a.test/a\n"
        assert parse_url_text(text) == ["https://a.test/a"]

    def test_title_comma_url_without_header(self) -> None:
        # No recognised header: treated line-by-line, URL token taken.
        assert parse_url_text("Paddy guide,https://a.test/p") == ["https://a.test/p"]

    def test_crlf_is_handled(self) -> None:
        assert parse_url_text("https://a.test/1\r\nhttps://a.test/2\r\n") == [
            "https://a.test/1",
            "https://a.test/2",
        ]

    def test_empty_input(self) -> None:
        assert parse_url_text("") == []
        assert parse_url_text("   \n  \n") == []


class TestIntakeEndpoint:
    def test_accepts_a_plain_list_and_fetches_nothing(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        db: Session,
        no_network,
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/urls",
            json={
                "urls": [
                    f"{BASE}/agriculture/paddy.html",
                    f"{BASE}/horticulture/banana.html",
                ]
            },
            headers=admin_headers,
        )
        assert response.status_code == 201, response.text
        body = response.json()

        assert body["accepted"] == 2
        assert body["submitted_count"] == 2
        assert len(no_network.calls) == 0, "intake must not fetch anything"

        db.expire_all()
        pages = db.query(SourcePage).filter(SourcePage.source_id == tnau_source.id).all()
        assert len(pages) == 2
        assert all(p.discovered_via == "manual" for p in pages)
        assert all(p.status is PageDiscoveryStatus.DISCOVERED for p in pages)
        # Metadata only: no HTTP observation was recorded.
        assert all(p.http_status is None for p in pages)

    def test_accepts_pasted_text(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        no_network,
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/urls",
            json={"text": f"{BASE}/a.html\n{BASE}/b.html\n# skip\n{BASE}/c.html"},
            headers=admin_headers,
        )
        assert response.json()["accepted"] == 3

    def test_accepts_csv(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        no_network,
    ) -> None:
        csv_text = f"title,url\nPaddy,{BASE}/p.html\nBanana,{BASE}/b.html\n"
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/urls",
            json={"text": csv_text},
            headers=admin_headers,
        )
        assert response.json()["accepted"] == 2

    def test_external_urls_are_reported_not_collected(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        db: Session,
        no_network,
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/urls",
            json={"urls": [f"{BASE}/ok.html", "https://icar.gov.in/elsewhere.html"]},
            headers=admin_headers,
        )
        body = response.json()
        assert body["accepted"] == 1
        assert body["external"] == 1
        assert body["external_domains"]["icar.gov.in"] == 1

        external = next(v for v in body["verdicts"] if v["outcome"] == "external")
        assert "own source" in external["reason"]

        # Crucially, no page row was created for the other domain.
        db.expire_all()
        assert (
            db.query(SourcePage)
            .filter(SourcePage.source_id == tnau_source.id, SourcePage.domain == "icar.gov.in")
            .count()
            == 0
        )

    def test_invalid_urls_are_reported_with_a_reason(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        no_network,
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/urls",
            json={
                "urls": [
                    "file:///etc/passwd",
                    "javascript:alert(1)",
                    "not a url at all",
                    f"{BASE}/good.html",
                ]
            },
            headers=admin_headers,
        )
        body = response.json()
        assert body["accepted"] == 1
        assert body["invalid"] == 3
        for verdict in [v for v in body["verdicts"] if v["outcome"] == "invalid"]:
            assert verdict["reason"], "every rejection must state why"

    def test_duplicates_within_a_batch_are_collapsed(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        db: Session,
        no_network,
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/urls",
            json={
                "urls": [
                    f"{BASE}/agriculture/paddy.html",
                    f"{BASE}/agriculture/paddy.html?utm_source=mail",
                    f"{BASE}/agriculture//paddy.html",
                ]
            },
            headers=admin_headers,
        )
        body = response.json()
        assert body["accepted"] == 1
        assert body["duplicate_in_batch"] == 2
        db.expire_all()
        assert db.query(SourcePage).filter(SourcePage.source_id == tnau_source.id).count() == 1

    def test_resubmitting_a_known_url_does_not_duplicate_it(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        db: Session,
        no_network,
    ) -> None:
        payload = {"urls": [f"{BASE}/agriculture/paddy.html"]}
        first = client.post(
            f"/api/v1/sources/{tnau_source.id}/urls", json=payload, headers=admin_headers
        ).json()
        second = client.post(
            f"/api/v1/sources/{tnau_source.id}/urls", json=payload, headers=admin_headers
        ).json()
        assert first["accepted"] == 1
        assert second["accepted"] == 0
        assert second["already_known"] == 1
        db.expire_all()
        assert db.query(SourcePage).filter(SourcePage.source_id == tnau_source.id).count() == 1

    def test_section_is_classified_on_intake(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        no_network,
    ) -> None:
        body = client.post(
            f"/api/v1/sources/{tnau_source.id}/urls",
            json={"urls": [f"{BASE}/horticulture/banana.html"]},
            headers=admin_headers,
        ).json()
        accepted = next(v for v in body["verdicts"] if v["outcome"] == "accepted")
        assert accepted["section"] == "horticulture"

    def test_empty_submission_is_refused(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/urls", json={}, headers=admin_headers
        )
        assert response.status_code == 422

    def test_oversized_batch_is_refused(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/urls",
            json={"urls": [f"{BASE}/p{i}.html" for i in range(MAX_URLS_PER_REQUEST + 1)]},
            headers=admin_headers,
        )
        assert response.status_code == 422

    def test_viewer_cannot_submit_urls(
        self, client: TestClient, viewer_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/urls",
            json={"urls": [f"{BASE}/x.html"]},
            headers=viewer_headers,
        )
        assert response.status_code == 403

    def test_intake_works_with_no_permission_recorded(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        no_network,
    ) -> None:
        """Recording that a URL exists is not collection."""
        assert tnau_source.permission_status.value == "pending"
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/urls",
            json={"urls": [f"{BASE}/x.html"]},
            headers=admin_headers,
        )
        assert response.status_code == 201
        assert response.json()["accepted"] == 1


class TestIngestionPreview:
    def _submit(self, client: TestClient, headers: dict, source_id, urls) -> None:
        client.post(f"/api/v1/sources/{source_id}/urls", json={"urls": urls}, headers=headers)

    def test_preview_of_an_empty_source(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        body = client.get(
            f"/api/v1/sources/{tnau_source.id}/preview", headers=admin_headers
        ).json()
        assert body["urls_total"] == 0
        assert body["can_fetch"] is False
        assert any("No URLs are recorded" in a for a in body["next_actions"])

    def test_preview_reports_formats_and_ocr_need(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        no_network,
    ) -> None:
        self._submit(
            client,
            admin_headers,
            tnau_source.id,
            [
                f"{BASE}/a.html",
                f"{BASE}/b.html",
                f"{BASE}/docs/guide.pdf",
                f"{BASE}/data/yields.csv",
                f"{BASE}/legacy/report.doc",
            ],
        )
        body = client.get(
            f"/api/v1/sources/{tnau_source.id}/preview", headers=admin_headers
        ).json()

        types = {f["media_type"]: f for f in body["formats"]}
        assert types["text/html"]["count"] == 2
        assert types["text/html"]["supported"] is True
        assert types["application/pdf"]["may_need_ocr"] is True
        assert types["text/csv"]["supported"] is True
        # A legacy Office format has no extractor and must be reported as such.
        assert types["application/msword"]["supported"] is False
        assert "no extractor" in types["application/msword"]["note"]

        assert body["may_need_ocr_count"] == 1
        assert body["unsupported_count"] == 1
        assert body["ocr_available"] in (True, False)
        assert body["ocr_detail"]

    def test_preview_states_the_permission_blockers(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        no_network,
    ) -> None:
        self._submit(client, admin_headers, tnau_source.id, [f"{BASE}/a.html"])
        body = client.get(
            f"/api/v1/sources/{tnau_source.id}/preview", headers=admin_headers
        ).json()
        assert body["can_fetch"] is False
        joined = " ".join(body["permission_blockers"])
        assert "extract_content" in joined or "Content extraction is BLOCKED" in joined
        assert any("extraction_allowed" in a for a in body["next_actions"])

    def test_preview_tracks_discovery_method(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        no_network,
    ) -> None:
        self._submit(client, admin_headers, tnau_source.id, [f"{BASE}/a.html"])
        body = client.get(
            f"/api/v1/sources/{tnau_source.id}/preview", headers=admin_headers
        ).json()
        assert body["by_discovery_method"]["manual"] == 1

    def test_preview_counts_external_separately(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        db: Session,
        no_network,
    ) -> None:
        # An external page can only arrive from a discovery audit, so insert one.
        db.add(
            SourcePage(
                source_id=tnau_source.id,
                url="https://icar.gov.in/x",
                canonical_url="https://icar.gov.in/x",
                url_sha256="f" * 64,
                domain="icar.gov.in",
                is_external=True,
                status=PageDiscoveryStatus.EXTERNAL,
                discovered_via="link",
            )
        )
        db.commit()
        body = client.get(
            f"/api/v1/sources/{tnau_source.id}/preview", headers=admin_headers
        ).json()
        assert body["urls_external"] == 1
        assert body["urls_internal"] == 0
        assert any("never fetched" in n for n in body["notes"])

    def test_viewer_may_read_the_preview(
        self, client: TestClient, viewer_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        assert (
            client.get(
                f"/api/v1/sources/{tnau_source.id}/preview", headers=viewer_headers
            ).status_code
            == 200
        )


class TestDocumentRegistration:
    def test_registers_blocked_documents_without_permission(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        db: Session,
        no_network,
    ) -> None:
        client.post(
            f"/api/v1/sources/{tnau_source.id}/urls",
            json={"urls": [f"{BASE}/a.html", f"{BASE}/b.html"]},
            headers=admin_headers,
        )
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/documents",
            json={"limit": 500},
            headers=admin_headers,
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["registered"] == 2
        assert body["blocked_by_permission"] == 2
        assert len(no_network.calls) == 0

        db.expire_all()
        documents = (
            db.query(SourceDocument)
            .filter(SourceDocument.source_id == tnau_source.id)
            .all()
        )
        assert all(d.status is DocumentStatus.PERMISSION_BLOCKED for d in documents)
        assert all(d.content_sha256 is None for d in documents), "nothing was fetched"

    def test_registers_fetchable_documents_with_permission(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        db: Session,
        no_network,
    ) -> None:
        record_permission(
            db,
            source=tnau_source,
            status="extraction_allowed",
            basis="Written permission on file.",
        )
        db.commit()
        client.post(
            f"/api/v1/sources/{tnau_source.id}/urls",
            json={"urls": [f"{BASE}/a.html"]},
            headers=admin_headers,
        )
        body = client.post(
            f"/api/v1/sources/{tnau_source.id}/documents",
            json={"limit": 500},
            headers=admin_headers,
        ).json()
        assert body["registered"] == 1
        assert body["blocked_by_permission"] == 0

        preview = client.get(
            f"/api/v1/sources/{tnau_source.id}/preview", headers=admin_headers
        ).json()
        assert preview["can_fetch"] is True
        assert preview["ready_to_process"] == 1
        assert any("ready to fetch" in a for a in preview["next_actions"])

    def test_re_registering_does_not_duplicate(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        no_network,
    ) -> None:
        client.post(
            f"/api/v1/sources/{tnau_source.id}/urls",
            json={"urls": [f"{BASE}/a.html"]},
            headers=admin_headers,
        )
        first = client.post(
            f"/api/v1/sources/{tnau_source.id}/documents",
            json={"limit": 500},
            headers=admin_headers,
        ).json()
        second = client.post(
            f"/api/v1/sources/{tnau_source.id}/documents",
            json={"limit": 500},
            headers=admin_headers,
        ).json()
        assert first["registered"] == 1
        assert second["registered"] == 0
        assert second["already_present"] == 1

    def test_viewer_cannot_register_documents(
        self, client: TestClient, viewer_headers: dict, tnau_source: KnowledgeSource
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/documents",
            json={"limit": 10},
            headers=viewer_headers,
        )
        assert response.status_code == 403
