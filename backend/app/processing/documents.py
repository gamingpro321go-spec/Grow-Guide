"""Document lifecycle: registration, permitted retrieval, extraction, review.

This is where the extraction engine meets the permission ledger. Every path
into document content runs through :func:`extract_document_record`, and that
function re-evaluates :data:`Capability.EXTRACT_CONTENT` against the owning
source *before any byte is fetched or stored*.

The two-state truth
-------------------
A document row can exist without any content having been retained:

* ``permission_blocked`` -- discovery told us the document exists. Nothing was
  downloaded. This is where every TNAU document sits today, and
  :func:`register_document` puts it there automatically when the source lacks
  extraction permission.
* everything else -- a legal basis is recorded, so content may be retained.

Registering a document is therefore always safe; retrieving its content is
not, and only the second is gated.

Versioning
----------
Re-extraction never overwrites. A new revision is inserted with
``supersedes_id`` pointing at the previous row, the previous row is marked
``is_current = False``, and both remain readable. A reviewer can always see
what an earlier extraction said.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.collectors.permissions import Capability, PermissionDecision
from app.database.models import (
    AgriculturalCategory,
    DocumentCategory,
    DocumentSection,
    DocumentStatus,
    IngestionJob,
    KnowledgeSource,
    SourceDocument,
    SourcePage,
    User,
)
from app.extractors import (
    ExtractionFailedError,
    UnsupportedFormatError,
    extract_document,
    score_extraction,
)
from app.extractors.base import ExtractedDocument
from app.knowledge.classification import RULE_VERSION, classify_document
from app.services import audit
from app.services.sources import check_capability

# A document is sent to review rather than straight to "extracted" when its
# quality score falls below this. It is not discarded: poor extraction is a
# reviewer's problem to look at, not a reason to lose the document.
REVIEW_QUALITY_THRESHOLD = 0.70

# Attempts before a failing document stops being retried automatically.
MAX_EXTRACTION_ATTEMPTS = 3


class DocumentPermissionError(PermissionError):
    """Raised when content retrieval is refused by the permission gate."""

    def __init__(self, source: KnowledgeSource, decision: PermissionDecision) -> None:
        self.source = source
        self.decision = decision
        super().__init__(
            f"Content extraction for {source.name!r} requires "
            f"{decision.capability.value!r}: {decision.reason}"
        )


@dataclass
class ExtractionOutcome:
    """Result of extracting one document."""

    document: SourceDocument
    extracted: ExtractedDocument | None
    status: DocumentStatus
    quality: float | None = None
    section_count: int = 0
    category_count: int = 0
    is_duplicate_of: uuid.UUID | None = None
    message: str | None = None


# --- registration ----------------------------------------------------------


def register_document(
    db: Session,
    *,
    source: KnowledgeSource,
    url: str,
    page: SourcePage | None = None,
    title: str | None = None,
    mime_type: str | None = None,
    actor: audit.Actor | User | None = None,
) -> SourceDocument:
    """Record that a document exists, without retrieving anything.

    Safe for ANY source regardless of permission: it stores a URL and a title,
    which discovery already established. The resulting status tells the truth
    about what may happen next.
    """
    existing = db.scalar(
        select(SourceDocument).where(
            SourceDocument.source_id == source.id,
            SourceDocument.url == url,
            SourceDocument.is_current.is_(True),
        )
    )
    if existing is not None:
        return existing

    decision = check_capability(db, source, Capability.EXTRACT_CONTENT)
    status = (
        DocumentStatus.DISCOVERED if decision.allowed else DocumentStatus.PERMISSION_BLOCKED
    )

    document = SourceDocument(
        source_id=source.id,
        page_id=page.id if page is not None else None,
        url=url,
        title=title,
        mime_type=mime_type,
        institution=source.organisation,
        status=status,
        status_reason=None if decision.allowed else decision.reason,
        licence=source.licence,
        licence_url=source.licence_url,
        attribution_text=source.attribution_text,
        revision=1,
        is_current=True,
    )
    db.add(document)
    db.flush()

    audit.record(
        db,
        action="document.registered",
        actor=actor,
        actor_default=audit.system_actor("document-pipeline"),
        entity_type="source_document",
        entity_id=document.id,
        summary=f"Registered document {url} ({status.value})",
        payload={
            "source_id": str(source.id),
            "url": url,
            "status": status.value,
            "permission_status": source.permission_status.value,
            "extraction_permitted": decision.allowed,
        },
        outcome="success" if decision.allowed else "blocked",
    )
    return document


def register_documents_from_pages(
    db: Session,
    *,
    source: KnowledgeSource,
    limit: int = 500,
    actor: audit.Actor | User | None = None,
) -> list[SourceDocument]:
    """Register a document row for every discovered page of a source.

    Still retrieves nothing. On a discovery-only source this produces a
    complete inventory of ``permission_blocked`` documents, which is exactly
    the honest picture: we know what is there and we may not read it.
    """
    pages = db.scalars(
        select(SourcePage)
        .where(
            SourcePage.source_id == source.id,
            SourcePage.is_external.is_(False),
        )
        .limit(limit)
    ).all()
    return [
        register_document(
            db,
            source=source,
            url=page.canonical_url,
            page=page,
            title=page.title,
            mime_type=page.content_type,
            actor=actor,
        )
        for page in pages
    ]


# --- extraction ------------------------------------------------------------


def extract_document_record(
    db: Session,
    *,
    document: SourceDocument,
    payload: bytes,
    job: IngestionJob | None = None,
    actor: audit.Actor | User | None = None,
    reprocess: bool = False,
) -> ExtractionOutcome:
    """Extract one document's content, if permission allows.

    The permission gate runs FIRST, before the payload is parsed, so a refused
    document never has its bytes examined at all.

    Args:
        payload: The document's bytes. The caller is responsible for having
            fetched these through the permitted path; this function re-checks
            permission regardless.
        reprocess: Create a new revision rather than filling in this row.
    """
    source = db.get(KnowledgeSource, document.source_id)
    if source is None:
        raise ValueError(f"Document {document.id} has no source")

    decision = check_capability(db, source, Capability.EXTRACT_CONTENT)
    if not decision.allowed:
        document.status = DocumentStatus.PERMISSION_BLOCKED
        document.status_reason = decision.reason
        db.flush()
        audit.record(
            db,
            action="document.extraction_blocked",
            actor=actor,
            actor_default=audit.system_actor("document-pipeline"),
            entity_type="source_document",
            entity_id=document.id,
            summary=(
                f"Refused to extract {document.url}: {decision.reason}"
            ),
            payload={
                "source_id": str(source.id),
                "required_capability": decision.capability.value,
                "permission_status": decision.status.value,
            },
            outcome="blocked",
        )
        raise DocumentPermissionError(source, decision)

    target = _new_revision(db, document) if reprocess else document
    target.status = DocumentStatus.EXTRACTING
    target.extraction_attempts = (target.extraction_attempts or 0) + 1
    target.extraction_job_id = job.id if job is not None else None
    db.flush()

    try:
        extracted = extract_document(
            payload,
            media_type=target.mime_type,
            filename=_filename_for(target.url),
            source_url=target.url,
        )
    except (ExtractionFailedError, UnsupportedFormatError) as exc:
        target.status = DocumentStatus.EXTRACTION_FAILED
        target.extraction_error = f"{type(exc).__name__}: {exc}"
        target.status_reason = str(exc)
        db.flush()
        audit.record(
            db,
            action="document.extraction_failed",
            actor=actor,
            actor_default=audit.system_actor("document-pipeline"),
            entity_type="source_document",
            entity_id=target.id,
            summary=f"Extraction failed for {target.url}: {exc}",
            payload={"attempts": target.extraction_attempts, "error": str(exc)[:500]},
            outcome="failure",
        )
        return ExtractionOutcome(
            document=target,
            extracted=None,
            status=target.status,
            message=str(exc),
        )

    quality = score_extraction(extracted)
    duplicate_of = _find_duplicate(db, source.id, extracted.content_sha256, target.id)

    _apply_extraction(target, extracted, quality, source, decision)
    section_count = _store_sections(db, target, extracted)
    category_count = _store_categories(db, target, extracted)

    # A poor extraction goes to review, never to the bin.
    if extracted.needs_ocr or quality.needs_review:
        target.status = DocumentStatus.NEEDS_REVIEW
        target.status_reason = "; ".join(quality.reasons[:3]) or "Quality below threshold"
    else:
        target.status = DocumentStatus.EXTRACTED
        target.status_reason = None
    db.flush()

    audit.record(
        db,
        action="document.extracted",
        actor=actor,
        actor_default=audit.system_actor("document-pipeline"),
        entity_type="source_document",
        entity_id=target.id,
        summary=(
            f"Extracted {target.url} via {extracted.extractor}: "
            f"{extracted.character_count} characters, {section_count} sections, "
            f"quality {quality.score:.2f}"
        ),
        payload={
            "extractor": extracted.extractor,
            "extraction_version": extracted.extractor_version,
            "quality": quality.score,
            "grade": quality.grade,
            "sections": section_count,
            "categories": category_count,
            "languages": extracted.detected_languages,
            "needs_ocr": extracted.needs_ocr,
            "status": target.status.value,
            "duplicate_of": str(duplicate_of) if duplicate_of else None,
            "revision": target.revision,
        },
    )

    return ExtractionOutcome(
        document=target,
        extracted=extracted,
        status=target.status,
        quality=quality.score,
        section_count=section_count,
        category_count=category_count,
        is_duplicate_of=duplicate_of,
    )


def _apply_extraction(
    document: SourceDocument,
    extracted: ExtractedDocument,
    quality,
    source: KnowledgeSource,
    decision: PermissionDecision,
) -> None:
    """Copy extraction results onto the document row."""
    document.title = extracted.title or document.title
    document.author = "; ".join(extracted.authors)[:300] if extracted.authors else None
    document.publication_date = extracted.published_on
    document.document_type = extracted.extractor
    document.mime_type = extracted.media_type or document.mime_type
    document.page_count = extracted.page_count
    document.language = extracted.language
    document.detected_languages = extracted.detected_languages
    document.content_sha256 = extracted.content_sha256
    document.byte_size = len(extracted.raw_text.encode("utf-8"))

    # The two forms are stored separately and deliberately: the original is
    # evidence, the cleaned form is what search and AI consume.
    document.original_text = extracted.raw_text
    document.cleaned_text = extracted.cleaned_text
    document.character_count = extracted.character_count
    document.word_count = extracted.word_count

    document.extraction_method = extracted.extractor
    document.extraction_version = extracted.extractor_version
    document.extracted_at = datetime.now(UTC)
    document.extraction_quality = quality.score
    document.extraction_quality_detail = quality.as_dict()
    document.extraction_error = None
    document.needs_ocr = extracted.needs_ocr
    document.is_scanned = extracted.is_scanned
    document.ocr_applied = extracted.ocr_applied
    document.ocr_confidence = extracted.ocr_confidence
    document.unreadable_pages = [
        i.as_dict() for i in extracted.issues if i.page_number is not None
    ]

    # Permission snapshot: what was true at the moment content was retained.
    document.permission_status_at_extraction = decision.status.value
    document.permission_basis = decision.reason
    document.licence = source.licence
    document.licence_url = source.licence_url
    document.attribution_text = source.attribution_text

    document.extra = {
        **(document.extra or {}),
        "extraction": extracted.metadata_summary(),
    }


def _store_sections(
    db: Session, document: SourceDocument, extracted: ExtractedDocument
) -> int:
    """Replace this document revision's sections with the new extraction.

    Deleted by statement rather than by walking ``document.sections``. The
    session is configured with ``expire_on_commit=False``, so after a commit
    that collection can still hold the stale (often empty) value it had before
    the sections existed -- and then nothing would be deleted and the re-insert
    would collide with ``uq_document_sections_ordinal``.
    """
    db.execute(
        delete(DocumentSection).where(DocumentSection.document_id == document.id)
    )
    db.flush()

    tables_by_ordinal = {t.ordinal: t for t in extracted.tables}
    stored = 0
    for block in extracted.blocks:
        table_data: dict = {}
        if block.kind.value == "table":
            table = tables_by_ordinal.get(block.extra.get("table_ordinal"))
            if table is not None:
                # The grid is preserved, not flattened: an agronomic table's
                # meaning is in the row/column pairing.
                table_data = {
                    "headers": table.headers,
                    "rows": table.rows,
                    "caption": table.caption,
                    "is_partial": table.is_partial,
                    "row_count": table.row_count,
                    "column_count": table.column_count,
                }
        db.add(
            DocumentSection(
                document_id=document.id,
                ordinal=block.ordinal,
                kind=block.kind.value,
                text=block.text,
                heading_level=block.level,
                page_number=block.page_number,
                section_path=block.section_path,
                language=block.language,
                table_data=table_data,
                character_count=len(block.text),
                extra=block.extra or {},
            )
        )
        stored += 1
    db.flush()
    return stored


def _store_categories(
    db: Session, document: SourceDocument, extracted: ExtractedDocument
) -> int:
    """Classify the document and replace its category rows.

    Deleted by statement for the same reason as the sections above: a stale
    relationship collection would leave the old rows in place and the re-insert
    would collide with uq_document_categories_document_category.
    """
    db.execute(
        delete(DocumentCategory).where(DocumentCategory.document_id == document.id)
    )
    db.flush()

    result = classify_document(extracted)
    for assignment in result.assignments:
        db.add(
            DocumentCategory(
                document_id=document.id,
                category=AgriculturalCategory(assignment.category.value),
                confidence=assignment.confidence,
                is_primary=assignment.is_primary,
                matched_terms=assignment.matched_terms[:25],
                rule_version=assignment.rule_version,
                method=assignment.method,
            )
        )
    document.extra = {
        **(document.extra or {}),
        "classification": {
            "rule_version": RULE_VERSION,
            "primary": result.primary.category.value if result.primary else None,
            "implied": [a.category.value for a in result.assignments if a.is_implied],
        },
    }
    db.flush()
    return len(result.assignments)


def _new_revision(db: Session, document: SourceDocument) -> SourceDocument:
    """Create the next revision of a document, preserving the old one."""
    highest = (
        db.scalar(
            select(func.max(SourceDocument.revision)).where(
                SourceDocument.source_id == document.source_id,
                SourceDocument.url == document.url,
            )
        )
        or document.revision
    )
    document.is_current = False
    replacement = SourceDocument(
        source_id=document.source_id,
        page_id=document.page_id,
        url=document.url,
        title=document.title,
        institution=document.institution,
        mime_type=document.mime_type,
        licence=document.licence,
        licence_url=document.licence_url,
        attribution_text=document.attribution_text,
        status=DocumentStatus.QUEUED,
        revision=highest + 1,
        supersedes_id=document.id,
        is_current=True,
        extraction_attempts=0,
    )
    db.add(replacement)
    db.flush()
    return replacement


def _find_duplicate(
    db: Session, source_id: uuid.UUID, content_hash: str, exclude_id: uuid.UUID
) -> uuid.UUID | None:
    """Find another current document with identical content.

    Reported, never auto-merged: two URLs serving the same text is a fact a
    reviewer should see, not something to silently resolve.
    """
    if not content_hash:
        return None
    return db.scalar(
        select(SourceDocument.id).where(
            SourceDocument.content_sha256 == content_hash,
            SourceDocument.id != exclude_id,
            SourceDocument.is_current.is_(True),
            SourceDocument.source_id == source_id,
        )
    )


def _filename_for(url: str) -> str | None:
    tail = url.rstrip("/").rsplit("/", 1)[-1]
    return tail or None


# --- review ----------------------------------------------------------------


def review_document(
    db: Session,
    *,
    document: SourceDocument,
    approve: bool,
    reviewer: User,
    notes: str | None = None,
) -> SourceDocument:
    """Record a human decision on an extracted document."""
    if document.status in DocumentStatus.terminal():
        raise ValueError(
            f"Document is already {document.status.value}; reopen it before reviewing."
        )
    document.status = DocumentStatus.APPROVED if approve else DocumentStatus.REJECTED
    document.reviewed_by_id = reviewer.id
    document.reviewed_at = datetime.now(UTC)
    document.review_notes = notes
    db.flush()

    audit.record(
        db,
        action="document.approved" if approve else "document.rejected",
        actor=audit.user_actor(reviewer),
        entity_type="source_document",
        entity_id=document.id,
        summary=(
            f"{'Approved' if approve else 'Rejected'} document {document.url}"
        ),
        payload={"notes": notes, "revision": document.revision},
    )
    return document


def archive_document(
    db: Session,
    *,
    document: SourceDocument,
    actor: audit.Actor | User | None = None,
    reason: str | None = None,
) -> SourceDocument:
    """Archive a document. Content is retained; it leaves active processing."""
    document.status = DocumentStatus.ARCHIVED
    document.status_reason = reason
    db.flush()
    audit.record(
        db,
        action="document.archived",
        actor=actor,
        actor_default=audit.system_actor("document-pipeline"),
        entity_type="source_document",
        entity_id=document.id,
        summary=f"Archived document {document.url}",
        payload={"reason": reason},
    )
    return document


def document_statistics(db: Session, source_id: uuid.UUID | None = None) -> dict:
    """Real counts for the Documents dashboard. No estimates."""
    conditions = [SourceDocument.is_current.is_(True)]
    if source_id is not None:
        conditions.append(SourceDocument.source_id == source_id)

    by_status = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): row[1]
        for row in db.execute(
            select(SourceDocument.status, func.count())
            .where(*conditions)
            .group_by(SourceDocument.status)
        ).all()
    }
    by_category = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): row[1]
        for row in db.execute(
            select(DocumentCategory.category, func.count())
            .join(SourceDocument, SourceDocument.id == DocumentCategory.document_id)
            .where(*conditions)
            .group_by(DocumentCategory.category)
        ).all()
    }
    by_language = {
        str(row[0]): row[1]
        for row in db.execute(
            select(SourceDocument.language, func.count())
            .where(*conditions, SourceDocument.language.is_not(None))
            .group_by(SourceDocument.language)
        ).all()
    }
    return {
        "total": sum(by_status.values()),
        "by_status": by_status,
        "by_category": by_category,
        "by_language": by_language,
        "sections": db.scalar(
            select(func.count())
            .select_from(DocumentSection)
            .join(SourceDocument, SourceDocument.id == DocumentSection.document_id)
            .where(*conditions)
        )
        or 0,
        "blocked_by_permission": by_status.get("permission_blocked", 0),
        "needs_review": by_status.get("needs_review", 0),
        "failed": by_status.get("extraction_failed", 0),
    }


__all__ = [
    "MAX_EXTRACTION_ATTEMPTS",
    "REVIEW_QUALITY_THRESHOLD",
    "DocumentPermissionError",
    "ExtractionOutcome",
    "archive_document",
    "document_statistics",
    "extract_document_record",
    "register_document",
    "register_documents_from_pages",
    "review_document",
]
