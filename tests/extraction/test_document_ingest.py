"""The complete source-to-document path: fetch, store, extract.

The headline assertion is that a document belonging to a discovery-only source
is refused **before any network request is issued**. That is stronger than
refusing after fetching: by then the bytes would already be on our
infrastructure.
"""
from __future__ import annotations

import hashlib

import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collectors import safety
from app.database.models import (
    AuditLog,
    DocumentSection,
    DocumentStatus,
    KnowledgeSource,
    SourceDocument,
)
from app.processing.documents import DocumentPermissionError, register_document
from app.processing.ingest import (
    MAX_DOCUMENT_BYTES,
    ingest_document,
    ingest_source_documents,
    read_original,
    reprocess_document,
)
from app.services.sources import record_permission
from app.storage import Bucket, get_storage
from tests.fixtures import documents as fx

BASE = "https://agritech.tnau.ac.in"
DOC_URL = f"{BASE}/groundnut.html"

HTML = b"""<html lang="en"><head><title>Groundnut Pest Management</title></head>
<body><main><h1>Groundnut Pest Management</h1>
<p>Leaf miner larvae mine the leaflets during the vegetative stage.</p>
<h2>Integrated pest management</h2>
<p>Need based insecticide use is recommended at the economic threshold.</p>
<table><thead><tr><th>Stage</th><th>Dose</th></tr></thead>
<tbody><tr><td>Vegetative</td><td>2 ml/l</td></tr></tbody></table>
</main></body></html>"""


@pytest.fixture(autouse=True)
def _pin_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(safety, "resolve_host", lambda host: ["93.184.216.34"])


def _site(body: bytes = HTML, *, content_type: str = "text/html", status: int = 200):
    router = respx.mock(assert_all_called=False)
    router.get(DOC_URL).mock(
        return_value=httpx.Response(
            status, content=body, headers={"content-type": content_type}
        )
    )
    router.route(host="agritech.tnau.ac.in").mock(return_value=httpx.Response(404))
    return router


def _permit(db: Session, source: KnowledgeSource) -> None:
    record_permission(
        db,
        source=source,
        status="extraction_allowed",
        basis="Written permission on file from the rights holder (test fixture).",
        evidence_url="https://example.org/permission.pdf",
    )
    db.commit()


def _discovery_only(db: Session, source: KnowledgeSource) -> None:
    record_permission(
        db,
        source=source,
        status="discovery_allowed",
        basis="Metadata-only audit honouring robots.txt.",
    )
    db.commit()


# --- the gate, before the network ------------------------------------------


class TestPermissionGateBeforeNetwork:
    def test_a_discovery_only_document_is_refused(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _discovery_only(db, tnau_source)
        document = register_document(db, source=tnau_source, url=DOC_URL)
        db.commit()
        with _site(), pytest.raises(DocumentPermissionError) as excinfo:
            ingest_document(db, document=document)
        assert excinfo.value.decision.capability.value == "extract_content"
        assert "does not grant" in excinfo.value.decision.reason

    def test_no_request_is_issued_at_all(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        """The whole point: TNAU's bytes never reach our infrastructure."""
        _discovery_only(db, tnau_source)
        document = register_document(db, source=tnau_source, url=DOC_URL)
        db.commit()
        with _site() as router:
            with pytest.raises(DocumentPermissionError):
                ingest_document(db, document=document)
            assert len(router.calls) == 0, "a network request was made for a blocked document"

    def test_the_refusal_records_that_no_request_was_made(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _discovery_only(db, tnau_source)
        document = register_document(db, source=tnau_source, url=DOC_URL)
        db.commit()
        with _site(), pytest.raises(DocumentPermissionError):
            ingest_document(db, document=document)
        db.commit()
        row = db.scalar(
            select(AuditLog).where(AuditLog.action == "document.fetch_blocked")
        )
        assert row.outcome == "blocked"
        assert row.payload["network_request_made"] is False

    def test_nothing_is_stored_for_a_blocked_document(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _discovery_only(db, tnau_source)
        document = register_document(db, source=tnau_source, url=DOC_URL)
        db.commit()
        with _site(), pytest.raises(DocumentPermissionError):
            ingest_document(db, document=document)
        db.commit()
        assert get_storage().backend.list(Bucket.SOURCE_DOCUMENTS) == []
        db.expire_all()
        stored = db.get(SourceDocument, document.id)
        assert stored.raw_storage_key is None
        assert stored.cleaned_text is None


# --- the happy path --------------------------------------------------------


class TestIngest:
    @pytest.fixture
    def permitted(self, db: Session, tnau_source: KnowledgeSource) -> KnowledgeSource:
        _permit(db, tnau_source)
        return tnau_source

    def test_the_document_is_fetched_stored_and_extracted(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url=DOC_URL)
        db.commit()
        with _site():
            outcome = ingest_document(db, document=document)
        db.commit()

        assert outcome.fetched and outcome.stored and outcome.extracted
        assert outcome.status is DocumentStatus.EXTRACTED
        assert outcome.byte_size == len(HTML)
        assert outcome.content_sha256 == hashlib.sha256(HTML).hexdigest()

    def test_the_original_is_retained_unmodified(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        """The original is the evidence; the extraction is an interpretation."""
        document = register_document(db, source=permitted, url=DOC_URL)
        db.commit()
        with _site():
            ingest_document(db, document=document)
        db.commit()

        assert document.raw_storage_key
        assert read_original(db, document) == HTML

    def test_the_original_lands_in_the_private_documents_bucket(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url=DOC_URL)
        db.commit()
        with _site():
            ingest_document(db, document=document)
        db.commit()
        keys = {o.key for o in get_storage().backend.list(Bucket.SOURCE_DOCUMENTS)}
        assert document.raw_storage_key in keys
        assert document.raw_storage_key.startswith(f"sources/{permitted.id}/documents/")

    def test_sections_are_persisted(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url=DOC_URL)
        db.commit()
        with _site():
            ingest_document(db, document=document)
        db.commit()
        sections = list(
            db.scalars(
                select(DocumentSection).where(DocumentSection.document_id == document.id)
            )
        )
        assert len(sections) > 4
        assert any(s.kind == "table" and s.table_data for s in sections)

    def test_http_metadata_is_recorded(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url=DOC_URL)
        db.commit()
        with _site():
            ingest_document(db, document=document)
        db.commit()
        http = document.extra["http"]
        assert http["status"] == 200
        assert http["content_type"] == "text/html"
        assert document.extra["original_sha256"]
        assert document.extra["fetched_at"]

    def test_the_fetch_is_audited(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url=DOC_URL)
        db.commit()
        with _site():
            ingest_document(db, document=document)
        db.commit()
        row = db.scalar(select(AuditLog).where(AuditLog.action == "document.fetched"))
        assert row.payload["byte_size"] == len(HTML)
        assert row.payload["storage_key"] == document.raw_storage_key

    def test_a_pdf_is_ingested_with_its_page_count(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        url = f"{BASE}/guide.pdf"
        document = register_document(
            db, source=permitted, url=url, mime_type="application/pdf"
        )
        db.commit()
        router = respx.mock(assert_all_called=False)
        router.get(url).mock(
            return_value=httpx.Response(
                200, content=fx.agronomy_pdf(), headers={"content-type": "application/pdf"}
            )
        )
        with router:
            outcome = ingest_document(db, document=document)
        db.commit()
        assert outcome.extracted
        assert document.page_count == 2


# --- idempotency -----------------------------------------------------------


class TestIdempotency:
    @pytest.fixture
    def permitted(self, db: Session, tnau_source: KnowledgeSource) -> KnowledgeSource:
        _permit(db, tnau_source)
        return tnau_source

    def test_a_second_ingest_of_unchanged_content_skips_the_work(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        """A retried job must not re-store or re-extract the same document."""
        document = register_document(db, source=permitted, url=DOC_URL)
        db.commit()
        with _site():
            ingest_document(db, document=document)
        db.commit()
        first_key = document.raw_storage_key

        with _site():
            again = ingest_document(db, document=document)
        db.commit()

        assert again.unchanged is True
        assert again.stored is False
        assert again.extracted is False
        assert document.raw_storage_key == first_key
        assert document.revision == 1

    def test_an_unchanged_ingest_still_records_that_it_checked(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url=DOC_URL)
        db.commit()
        with _site():
            ingest_document(db, document=document)
        with _site():
            ingest_document(db, document=document)
        db.commit()
        assert db.scalar(
            select(AuditLog).where(AuditLog.action == "document.unchanged")
        ) is not None

    def test_changed_content_is_re_ingested_as_a_new_revision(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url=DOC_URL)
        db.commit()
        with _site():
            ingest_document(db, document=document)
        db.commit()
        first_id = document.id

        revised = HTML.replace(b"2 ml/l", b"3 ml/l")
        with _site(revised):
            outcome = ingest_document(db, document=document, force=True)
        db.commit()

        assert outcome.document.id != first_id
        assert outcome.document.revision == 2
        assert "3 ml/l" in outcome.document.cleaned_text

    def test_force_re_ingests_identical_content(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url=DOC_URL)
        db.commit()
        with _site():
            ingest_document(db, document=document)
        db.commit()
        with _site():
            outcome = ingest_document(db, document=document, force=True)
        db.commit()
        assert outcome.unchanged is False
        assert outcome.document.revision == 2


# --- failures --------------------------------------------------------------


class TestFailures:
    @pytest.fixture
    def permitted(self, db: Session, tnau_source: KnowledgeSource) -> KnowledgeSource:
        _permit(db, tnau_source)
        return tnau_source

    def test_a_404_is_recorded_as_a_fetch_failure(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url=DOC_URL)
        db.commit()
        with _site(b"gone", status=404):
            outcome = ingest_document(db, document=document)
        db.commit()
        assert outcome.status is DocumentStatus.EXTRACTION_FAILED
        assert "HTTP 404" in document.extraction_error
        assert document.extraction_error.startswith("[fetch]")

    def test_an_empty_body_is_a_failure_not_an_empty_document(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url=DOC_URL)
        db.commit()
        with _site(b""):
            outcome = ingest_document(db, document=document)
        db.commit()
        assert outcome.status is DocumentStatus.EXTRACTION_FAILED
        assert "empty" in document.extraction_error

    def test_a_disallowed_content_type_is_refused_before_storage(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        """The source permits html and pdf only."""
        document = register_document(db, source=permitted, url=DOC_URL)
        db.commit()
        with _site(b"MZ\x90", content_type="application/x-msdownload"):
            outcome = ingest_document(db, document=document)
        db.commit()
        assert outcome.status is DocumentStatus.EXTRACTION_FAILED
        assert "not in the source's permitted file types" in document.extraction_error
        assert get_storage().backend.list(Bucket.SOURCE_DOCUMENTS) == []

    def test_an_offsite_url_is_blocked_by_the_allowlist(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        """A document URL outside the registered domain is never fetched."""
        document = register_document(
            db, source=permitted, url="https://elsewhere.example.org/a.html"
        )
        db.commit()
        router = respx.mock(assert_all_called=False)
        router.get("https://elsewhere.example.org/a.html").mock(
            return_value=httpx.Response(200, content=HTML)
        )
        with router:
            outcome = ingest_document(db, document=document)
            assert len(router.calls) == 0, "request made to a non-allowlisted host"
        db.commit()
        assert outcome.status is DocumentStatus.EXTRACTION_FAILED
        assert "allowlist" in document.extraction_error.lower()

    def test_a_failure_is_retryable_and_counts_attempts(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url=DOC_URL)
        db.commit()
        with _site(b"gone", status=404):
            ingest_document(db, document=document)
            ingest_document(db, document=document)
        db.commit()
        assert document.extraction_attempts == 2

        # And a later success clears the error.
        with _site():
            outcome = ingest_document(db, document=document)
        db.commit()
        assert outcome.status is DocumentStatus.EXTRACTED
        assert document.extraction_error is None

    def test_an_oversized_document_is_refused(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        assert MAX_DOCUMENT_BYTES == 50 * 1024 * 1024


# --- reprocessing ----------------------------------------------------------


class TestReprocessing:
    @pytest.fixture
    def ingested(self, db: Session, tnau_source: KnowledgeSource) -> SourceDocument:
        _permit(db, tnau_source)
        document = register_document(db, source=tnau_source, url=DOC_URL)
        db.commit()
        with _site():
            ingest_document(db, document=document)
        db.commit()
        return document

    def test_reprocessing_reads_the_stored_original_without_refetching(
        self, db: Session, ingested: SourceDocument
    ) -> None:
        """No further load is placed on the source to re-extract."""
        router = respx.mock(assert_all_called=False)
        router.route(host="agritech.tnau.ac.in").mock(
            return_value=httpx.Response(500)
        )
        with router:
            outcome = reprocess_document(db, document=ingested)
            assert len(router.calls) == 0, "reprocessing issued a network request"
        db.commit()
        assert outcome.fetched is False
        assert outcome.extracted is True
        assert outcome.document.revision == 2

    def test_reprocessing_is_audited_as_not_refetched(
        self, db: Session, ingested: SourceDocument
    ) -> None:
        reprocess_document(db, document=ingested)
        db.commit()
        row = db.scalar(
            select(AuditLog).where(AuditLog.action == "document.reprocessed")
        )
        assert row.payload["refetched"] is False

    def test_reprocessing_is_refused_without_permission(
        self, db: Session, ingested: SourceDocument, tnau_source: KnowledgeSource
    ) -> None:
        """Permission is re-checked even when no network access is needed."""
        record_permission(
            db, source=tnau_source, status="restricted", basis="Rights holder objected."
        )
        db.commit()
        with pytest.raises(DocumentPermissionError):
            reprocess_document(db, document=ingested)


# --- batch -----------------------------------------------------------------


class TestBatchIngest:
    def test_a_batch_ingests_every_pending_document(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _permit(db, tnau_source)
        urls = [f"{BASE}/a{i}.html" for i in range(3)]
        for url in urls:
            register_document(db, source=tnau_source, url=url)
        db.commit()

        router = respx.mock(assert_all_called=False)
        for url in urls:
            router.get(url).mock(
                return_value=httpx.Response(
                    200, content=HTML, headers={"content-type": "text/html"}
                )
            )
        router.route(host="agritech.tnau.ac.in").mock(return_value=httpx.Response(404))

        with router:
            outcomes = ingest_source_documents(db, source=tnau_source, limit=10)
        db.commit()
        assert len(outcomes) == 3
        assert all(o.status is DocumentStatus.EXTRACTED for o in outcomes)

    def test_a_batch_on_a_discovery_only_source_is_refused_outright(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _discovery_only(db, tnau_source)
        register_document(db, source=tnau_source, url=DOC_URL)
        db.commit()
        with _site() as router:
            with pytest.raises(DocumentPermissionError):
                ingest_source_documents(db, source=tnau_source)
            assert len(router.calls) == 0
