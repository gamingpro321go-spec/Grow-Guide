"""Document lifecycle: registration, permission gating, extraction, review.

The central assertion of this file is that **no path reaches document content
without a recorded legal basis**. TNAU holds discovery-only permission, and
these tests pin that its documents can be inventoried but never read.
"""
from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import (
    AuditLog,
    DocumentCategory,
    DocumentSection,
    DocumentStatus,
    KnowledgeSource,
    SourceDocument,
    SourcePage,
    User,
)
from app.processing.documents import (
    DocumentPermissionError,
    archive_document,
    document_statistics,
    extract_document_record,
    register_document,
    register_documents_from_pages,
    review_document,
)
from app.services import audit
from app.services.sources import record_permission
from tests.fixtures import documents as fx

HTML = b"""<html lang="en"><head><title>Groundnut Pest Management</title></head>
<body><main>
<h1>Groundnut Pest Management</h1>
<p>Leaf miner larvae mine the leaflets during the vegetative stage.</p>
<h2>Integrated pest management</h2>
<p>Need based insecticide use is recommended at the economic threshold.</p>
<ul><li>Install pheromone traps</li><li>Spray only on confirmed incidence</li></ul>
<table><thead><tr><th>Stage</th><th>Dose</th></tr></thead>
<tbody><tr><td>Vegetative</td><td>2 ml/l</td></tr></tbody></table>
</main></body></html>"""


def _permit_extraction(db: Session, source: KnowledgeSource) -> None:
    """Record a genuine extraction grant with a legal basis."""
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


# --- registration ----------------------------------------------------------


class TestRegistration:
    def test_registering_retrieves_nothing(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        """Knowing a document exists is always safe; reading it is not."""
        document = register_document(
            db, source=tnau_source, url="https://agritech.tnau.ac.in/a.pdf"
        )
        db.commit()
        assert document.original_text is None
        assert document.cleaned_text is None
        assert document.content_sha256 is None

    def test_a_discovery_only_source_yields_permission_blocked(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _discovery_only(db, tnau_source)
        document = register_document(
            db, source=tnau_source, url="https://agritech.tnau.ac.in/a.pdf"
        )
        db.commit()
        assert document.status is DocumentStatus.PERMISSION_BLOCKED
        assert "extract_content" in document.status_reason

    def test_a_permitted_source_yields_discovered(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _permit_extraction(db, tnau_source)
        document = register_document(
            db, source=tnau_source, url="https://agritech.tnau.ac.in/a.pdf"
        )
        db.commit()
        assert document.status is DocumentStatus.DISCOVERED
        assert document.status_reason is None

    def test_registration_is_idempotent(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        first = register_document(db, source=tnau_source, url="https://x.test/a.pdf")
        second = register_document(db, source=tnau_source, url="https://x.test/a.pdf")
        db.commit()
        assert first.id == second.id
        assert len(list(db.scalars(select(SourceDocument)))) == 1

    def test_the_licence_is_copied_from_the_source(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        tnau_source.licence = "CC BY 4.0"
        tnau_source.attribution_text = "Test University"
        db.commit()
        document = register_document(db, source=tnau_source, url="https://x.test/a.pdf")
        db.commit()
        assert document.licence == "CC BY 4.0"
        assert document.attribution_text == "Test University"

    def test_registration_is_audited_with_its_permission_state(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _discovery_only(db, tnau_source)
        register_document(db, source=tnau_source, url="https://x.test/a.pdf")
        db.commit()
        row = db.scalar(
            select(AuditLog).where(AuditLog.action == "document.registered")
        )
        assert row.outcome == "blocked"
        assert row.payload["extraction_permitted"] is False

    def test_a_whole_discovery_inventory_can_be_registered_safely(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        """A discovery-only source yields a complete blocked inventory."""
        _discovery_only(db, tnau_source)
        for index in range(3):
            db.add(
                SourcePage(
                    source_id=tnau_source.id,
                    url=f"https://agritech.tnau.ac.in/p{index}.html",
                    canonical_url=f"https://agritech.tnau.ac.in/p{index}.html",
                    url_sha256=f"{index:064d}",
                    domain="agritech.tnau.ac.in",
                )
            )
        db.commit()

        created = register_documents_from_pages(db, source=tnau_source)
        db.commit()
        assert len(created) == 3
        assert all(d.status is DocumentStatus.PERMISSION_BLOCKED for d in created)
        assert all(d.cleaned_text is None for d in created)


# --- the permission gate ---------------------------------------------------


class TestPermissionGate:
    def test_extraction_is_refused_for_a_discovery_only_source(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        """The headline rule, at the document layer."""
        _discovery_only(db, tnau_source)
        document = register_document(
            db, source=tnau_source, url="https://agritech.tnau.ac.in/a.html"
        )
        db.commit()

        with pytest.raises(DocumentPermissionError) as excinfo:
            extract_document_record(db, document=document, payload=HTML)
        assert excinfo.value.decision.capability.value == "extract_content"

    def test_a_refused_extraction_stores_no_content(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _discovery_only(db, tnau_source)
        document = register_document(db, source=tnau_source, url="https://x.test/a.html")
        db.commit()
        with pytest.raises(DocumentPermissionError):
            extract_document_record(db, document=document, payload=HTML)
        db.commit()

        db.expire_all()
        stored = db.get(SourceDocument, document.id)
        assert stored.status is DocumentStatus.PERMISSION_BLOCKED
        assert stored.original_text is None
        assert stored.cleaned_text is None
        assert stored.content_sha256 is None
        assert list(db.scalars(select(DocumentSection))) == []

    def test_a_refused_extraction_is_audited(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _discovery_only(db, tnau_source)
        document = register_document(db, source=tnau_source, url="https://x.test/a.html")
        db.commit()
        with pytest.raises(DocumentPermissionError):
            extract_document_record(db, document=document, payload=HTML)
        db.commit()
        row = db.scalar(
            select(AuditLog).where(AuditLog.action == "document.extraction_blocked")
        )
        assert row is not None
        assert row.outcome == "blocked"
        assert row.payload["required_capability"] == "extract_content"

    def test_pending_permission_also_refuses(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        document = register_document(db, source=tnau_source, url="https://x.test/a.html")
        db.commit()
        with pytest.raises(DocumentPermissionError):
            extract_document_record(db, document=document, payload=HTML)

    def test_a_status_without_a_basis_refuses(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        """Flipping the status alone must not open the gate."""
        record_permission(db, source=tnau_source, status="extraction_allowed", basis=None)
        db.commit()
        document = register_document(db, source=tnau_source, url="https://x.test/a.html")
        db.commit()
        with pytest.raises(DocumentPermissionError) as excinfo:
            extract_document_record(db, document=document, payload=HTML)
        assert "No legal basis" in excinfo.value.decision.reason

    def test_revoking_permission_blocks_a_later_extraction(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _permit_extraction(db, tnau_source)
        document = register_document(db, source=tnau_source, url="https://x.test/a.html")
        db.commit()
        extract_document_record(db, document=document, payload=HTML)
        db.commit()

        record_permission(
            db, source=tnau_source, status="restricted", basis="Rights holder objected."
        )
        db.commit()
        second = register_document(db, source=tnau_source, url="https://x.test/b.html")
        db.commit()
        with pytest.raises(DocumentPermissionError):
            extract_document_record(db, document=second, payload=HTML)


# --- successful extraction -------------------------------------------------


class TestExtraction:
    @pytest.fixture
    def permitted(self, db: Session, tnau_source: KnowledgeSource) -> KnowledgeSource:
        _permit_extraction(db, tnau_source)
        return tnau_source

    def test_html_is_extracted_and_persisted(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url="https://x.test/g.html")
        db.commit()
        outcome = extract_document_record(db, document=document, payload=HTML)
        db.commit()

        assert outcome.status is DocumentStatus.EXTRACTED
        assert outcome.document.title == "Groundnut Pest Management"
        assert "Leaf miner" in outcome.document.cleaned_text
        assert outcome.document.content_sha256
        assert outcome.document.character_count > 100
        assert outcome.document.language == "en"
        assert outcome.document.extraction_method == "html"
        assert outcome.document.extraction_version

    def test_original_and_cleaned_text_are_both_stored(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        """Normalisation must not destroy the evidence it was applied to.

        The payload carries typesetter hyphenation and a non-breaking space,
        so the two columns are genuinely different and the original survives.
        """
        nbsp = chr(0x00A0)
        payload = (
            "<html lang='en'><body><main><h1>Irrigation</h1>"
            f"<p>Irriga-\ntion is{nbsp}required at the critical stages.</p>"
            "</main></body></html>"
        ).encode()
        document = register_document(db, source=permitted, url="https://x.test/h.html")
        db.commit()
        extract_document_record(db, document=document, payload=payload)
        db.commit()

        assert document.original_text
        assert document.cleaned_text
        # Cleaned text rejoins the split word and collapses the odd space.
        assert "Irrigation is required" in document.cleaned_text
        # The two are stored separately, not one overwriting the other.
        assert document.original_text != document.cleaned_text
        assert document.character_count == len(document.cleaned_text)

    def test_sections_are_persisted_with_their_citations(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url="https://x.test/g.html")
        db.commit()
        outcome = extract_document_record(db, document=document, payload=HTML)
        db.commit()

        sections = list(
            db.scalars(
                select(DocumentSection)
                .where(DocumentSection.document_id == document.id)
                .order_by(DocumentSection.ordinal)
            )
        )
        assert len(sections) == outcome.section_count > 5
        kinds = {s.kind for s in sections}
        assert {"heading", "paragraph", "list_item", "table"} <= kinds
        # A claim must be able to cite a section path.
        assert any(
            s.section_path == "Groundnut Pest Management > Integrated pest management"
            for s in sections
        )

    def test_table_sections_keep_their_grid(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url="https://x.test/g.html")
        db.commit()
        extract_document_record(db, document=document, payload=HTML)
        db.commit()
        table = db.scalar(
            select(DocumentSection).where(
                DocumentSection.document_id == document.id,
                DocumentSection.kind == "table",
            )
        )
        assert table.table_data["headers"] == ["Stage", "Dose"]
        assert table.table_data["rows"] == [["Vegetative", "2 ml/l"]]

    def test_the_document_is_classified(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url="https://x.test/g.html")
        db.commit()
        extract_document_record(db, document=document, payload=HTML)
        db.commit()

        categories = list(
            db.scalars(
                select(DocumentCategory).where(
                    DocumentCategory.document_id == document.id
                )
            )
        )
        assert categories
        values = {c.category.value for c in categories}
        assert "plant_pests" in values
        assert "crop_protection" in values
        primary = next(c for c in categories if c.is_primary)
        assert primary.rule_version
        assert primary.matched_terms

    def test_the_permission_basis_is_snapshotted(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        """A stored document must evidence the basis it was kept under."""
        document = register_document(db, source=permitted, url="https://x.test/g.html")
        db.commit()
        extract_document_record(db, document=document, payload=HTML)
        db.commit()
        assert document.permission_status_at_extraction == "extraction_allowed"
        assert document.permission_basis

    def test_a_pdf_is_extracted_with_page_numbers(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(
            db,
            source=permitted,
            url="https://x.test/g.pdf",
            mime_type="application/pdf",
        )
        db.commit()
        extract_document_record(db, document=document, payload=fx.agronomy_pdf())
        db.commit()
        assert document.page_count == 2
        pages = {
            s.page_number
            for s in db.scalars(
                select(DocumentSection).where(DocumentSection.document_id == document.id)
            )
        }
        assert pages == {1, 2}

    def test_tamil_content_survives_the_round_trip(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(
            db, source=permitted, url="https://x.test/t.docx", mime_type=None
        )
        db.commit()
        extract_document_record(db, document=document, payload=fx.agronomy_docx())
        db.commit()
        db.expire_all()
        stored = db.get(SourceDocument, document.id)
        assert "தென்னை சாகுபடி நடைமுறைகள்" in stored.cleaned_text
        assert stored.detected_languages["ta"] > 0

    def test_extraction_is_audited(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url="https://x.test/g.html")
        db.commit()
        extract_document_record(db, document=document, payload=HTML)
        db.commit()
        row = db.scalar(select(AuditLog).where(AuditLog.action == "document.extracted"))
        assert row.payload["extractor"] == "html"
        assert row.payload["sections"] > 0
        assert row.payload["quality"] > 0


# --- failure handling ------------------------------------------------------


class TestFailureHandling:
    @pytest.fixture
    def permitted(self, db: Session, tnau_source: KnowledgeSource) -> KnowledgeSource:
        _permit_extraction(db, tnau_source)
        return tnau_source

    def test_an_unparseable_payload_fails_without_losing_the_row(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(
            db, source=permitted, url="https://x.test/a.pdf", mime_type="application/pdf"
        )
        db.commit()
        outcome = extract_document_record(
            db, document=document, payload=b"this is not a pdf"
        )
        db.commit()

        assert outcome.status is DocumentStatus.EXTRACTION_FAILED
        assert document.extraction_error
        assert document.extraction_attempts == 1
        # The document survives for a retry; the failure is not silent.
        assert db.get(SourceDocument, document.id) is not None

    def test_a_failure_is_distinct_from_an_empty_document(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        """A parser bug must never look like an empty source document."""
        failed = register_document(
            db, source=permitted, url="https://x.test/bad.pdf", mime_type="application/pdf"
        )
        empty = register_document(
            db, source=permitted, url="https://x.test/empty.html", mime_type="text/html"
        )
        db.commit()
        extract_document_record(db, document=failed, payload=b"garbage")
        extract_document_record(
            db, document=empty, payload=b"<html><body></body></html>"
        )
        db.commit()
        assert failed.status is DocumentStatus.EXTRACTION_FAILED
        assert empty.status is DocumentStatus.NEEDS_REVIEW

    def test_a_scanned_document_goes_to_review_not_to_extracted(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(
            db, source=permitted, url="https://x.test/s.pdf", mime_type="application/pdf"
        )
        db.commit()
        outcome = extract_document_record(
            db, document=document, payload=fx.scanned_pdf()
        )
        db.commit()
        assert outcome.status is DocumentStatus.NEEDS_REVIEW
        assert document.needs_ocr is True
        assert document.is_scanned is True

    def test_attempts_are_counted(self, db: Session, permitted: KnowledgeSource) -> None:
        document = register_document(
            db, source=permitted, url="https://x.test/a.pdf", mime_type="application/pdf"
        )
        db.commit()
        for _ in range(3):
            extract_document_record(db, document=document, payload=b"garbage")
        db.commit()
        assert document.extraction_attempts == 3


# --- versioning ------------------------------------------------------------


class TestVersioning:
    @pytest.fixture
    def permitted(self, db: Session, tnau_source: KnowledgeSource) -> KnowledgeSource:
        _permit_extraction(db, tnau_source)
        return tnau_source

    def test_reprocessing_creates_a_new_revision(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url="https://x.test/g.html")
        db.commit()
        extract_document_record(db, document=document, payload=HTML)
        db.commit()
        first_id = document.id

        revised = HTML.replace(b"2 ml/l", b"3 ml/l")
        outcome = extract_document_record(
            db, document=document, payload=revised, reprocess=True
        )
        db.commit()

        assert outcome.document.id != first_id
        assert outcome.document.revision == 2
        assert outcome.document.supersedes_id == first_id
        assert outcome.document.is_current is True

    def test_the_earlier_revision_is_preserved_and_readable(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        """A reviewer must be able to see what the previous extraction said."""
        document = register_document(db, source=permitted, url="https://x.test/g.html")
        db.commit()
        extract_document_record(db, document=document, payload=HTML)
        db.commit()
        original_text = document.cleaned_text

        extract_document_record(
            db, document=document, payload=HTML.replace(b"2 ml/l", b"3 ml/l"), reprocess=True
        )
        db.commit()
        db.expire_all()

        previous = db.get(SourceDocument, document.id)
        assert previous.is_current is False
        assert previous.cleaned_text == original_text
        assert "2 ml/l" in previous.cleaned_text

    def test_both_revisions_coexist(
        self, db: Session, permitted: KnowledgeSource
    ) -> None:
        document = register_document(db, source=permitted, url="https://x.test/g.html")
        db.commit()
        extract_document_record(db, document=document, payload=HTML)
        db.commit()
        extract_document_record(db, document=document, payload=HTML, reprocess=True)
        db.commit()
        rows = list(
            db.scalars(
                select(SourceDocument).where(SourceDocument.url == "https://x.test/g.html")
            )
        )
        assert len(rows) == 2
        assert sum(1 for r in rows if r.is_current) == 1


# --- duplicates ------------------------------------------------------------


class TestDuplicateDetection:
    def test_identical_content_at_two_urls_is_reported_not_merged(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _permit_extraction(db, tnau_source)
        first = register_document(db, source=tnau_source, url="https://x.test/a.html")
        second = register_document(db, source=tnau_source, url="https://x.test/b.html")
        db.commit()

        extract_document_record(db, document=first, payload=HTML)
        db.commit()
        outcome = extract_document_record(db, document=second, payload=HTML)
        db.commit()

        assert outcome.is_duplicate_of == first.id
        # Both rows survive: a duplicate is a reviewer's finding, not a deletion.
        assert db.get(SourceDocument, first.id) is not None
        assert db.get(SourceDocument, second.id) is not None
        assert first.content_sha256 == second.content_sha256

    def test_different_content_is_not_flagged(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _permit_extraction(db, tnau_source)
        first = register_document(db, source=tnau_source, url="https://x.test/a.html")
        second = register_document(db, source=tnau_source, url="https://x.test/b.html")
        db.commit()
        extract_document_record(db, document=first, payload=HTML)
        extract_document_record(
            db, document=second, payload=HTML.replace(b"Groundnut", b"Sesame")
        )
        db.commit()
        assert first.content_sha256 != second.content_sha256


# --- review ----------------------------------------------------------------


class TestReview:
    @pytest.fixture
    def extracted(self, db: Session, tnau_source: KnowledgeSource) -> SourceDocument:
        _permit_extraction(db, tnau_source)
        document = register_document(db, source=tnau_source, url="https://x.test/g.html")
        db.commit()
        extract_document_record(db, document=document, payload=HTML)
        db.commit()
        return document

    def test_approval_records_the_reviewer(
        self, db: Session, extracted: SourceDocument, reviewer_user: User
    ) -> None:
        review_document(
            db, document=extracted, approve=True, reviewer=reviewer_user, notes="Looks right"
        )
        db.commit()
        assert extracted.status is DocumentStatus.APPROVED
        assert extracted.reviewed_by_id == reviewer_user.id
        assert extracted.reviewed_at is not None
        assert extracted.review_notes == "Looks right"

    def test_rejection_is_recorded(
        self, db: Session, extracted: SourceDocument, reviewer_user: User
    ) -> None:
        review_document(
            db, document=extracted, approve=False, reviewer=reviewer_user, notes="Garbled"
        )
        db.commit()
        assert extracted.status is DocumentStatus.REJECTED

    def test_review_is_audited(
        self, db: Session, extracted: SourceDocument, reviewer_user: User
    ) -> None:
        review_document(db, document=extracted, approve=True, reviewer=reviewer_user)
        db.commit()
        row = db.scalar(select(AuditLog).where(AuditLog.action == "document.approved"))
        assert row.actor_email == reviewer_user.email

    def test_a_terminal_document_cannot_be_re_reviewed(
        self, db: Session, extracted: SourceDocument, reviewer_user: User
    ) -> None:
        review_document(db, document=extracted, approve=True, reviewer=reviewer_user)
        db.commit()
        with pytest.raises(ValueError, match="already approved"):
            review_document(db, document=extracted, approve=False, reviewer=reviewer_user)

    def test_archiving_retains_the_content(
        self, db: Session, extracted: SourceDocument
    ) -> None:
        """Archive removes a document from processing, never its evidence."""
        text = extracted.cleaned_text
        archive_document(db, document=extracted, reason="Superseded upstream")
        db.commit()
        assert extracted.status is DocumentStatus.ARCHIVED
        assert extracted.cleaned_text == text


# --- statistics ------------------------------------------------------------


class TestStatistics:
    def test_counts_are_real_not_estimated(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _permit_extraction(db, tnau_source)
        first = register_document(db, source=tnau_source, url="https://x.test/a.html")
        register_document(db, source=tnau_source, url="https://x.test/b.html")
        db.commit()
        extract_document_record(db, document=first, payload=HTML)
        db.commit()

        stats = document_statistics(db)
        assert stats["total"] == 2
        assert stats["by_status"]["extracted"] == 1
        assert stats["by_status"]["discovered"] == 1
        assert stats["by_category"]["plant_pests"] == 1
        assert stats["by_language"]["en"] == 1
        assert stats["sections"] > 0

    def test_blocked_documents_are_counted_separately(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        _discovery_only(db, tnau_source)
        register_document(db, source=tnau_source, url="https://x.test/a.html")
        db.commit()
        stats = document_statistics(db)
        assert stats["blocked_by_permission"] == 1


# --- actor attribution -----------------------------------------------------


class TestAttribution:
    def test_pipeline_actions_are_attributed_to_the_system_by_default(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        register_document(db, source=tnau_source, url="https://x.test/a.html")
        db.commit()
        row = db.scalar(select(AuditLog).where(AuditLog.action == "document.registered"))
        assert row.actor_type == "system"
        assert row.actor_label == "system:document-pipeline"

    def test_a_named_user_is_recorded_when_supplied(
        self, db: Session, tnau_source: KnowledgeSource, admin_user: User
    ) -> None:
        register_document(
            db,
            source=tnau_source,
            url="https://x.test/a.html",
            actor=audit.user_actor(admin_user),
        )
        db.commit()
        row = db.scalar(select(AuditLog).where(AuditLog.action == "document.registered"))
        assert row.actor_type == "user"
        assert row.actor_email == admin_user.email
