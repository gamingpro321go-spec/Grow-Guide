"""Document library, viewer, extraction review and lifecycle endpoints.

The extraction engine (``app.extractors``) and the document pipeline
(``app.processing.documents`` / ``app.processing.ingest``) were already
implemented and tested; this router is the administrative surface over them.
It adds no extraction logic of its own, so there remains exactly one code path
that writes a document revision.

Permission note: nothing here can cause content to be retained. Ingest and
reprocess both run the permission gate BEFORE any network request or payload
parsing, and refuse unless the owning source records ``extraction_allowed``
with a legal basis.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    ClaimProposalRequest,
    ClaimProposalResponse,
    DocumentDetail,
    DocumentIngestRequest,
    DocumentListResponse,
    DocumentRead,
    DocumentReviewRequest,
    DocumentSectionRead,
    DocumentStatisticsResponse,
    IngestResultRead,
)
from app.auth.dependencies import (
    client_fingerprint,
    require_any_user,
    require_collector,
    require_reviewer,
)
from app.database.models import (
    AgriculturalCategory,
    DocumentCategory,
    DocumentSection,
    DocumentStatus,
    KnowledgeSource,
    SourceDocument,
    User,
)
from app.database.session import get_db
from app.knowledge import claims as claim_service
from app.processing.documents import (
    DocumentPermissionError,
    document_statistics,
    review_document,
)
from app.processing.ingest import DocumentFetchError, ingest_document, reprocess_document
from app.services import audit

router = APIRouter(prefix="/documents", tags=["documents"])


def _load_document(db: Session, document_id: uuid.UUID) -> SourceDocument:
    document = db.get(SourceDocument, document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return document


def _categories_for(db: Session, document_id: uuid.UUID) -> list[DocumentCategory]:
    return list(
        db.scalars(
            select(DocumentCategory)
            .where(DocumentCategory.document_id == document_id)
            .order_by(DocumentCategory.is_primary.desc(), DocumentCategory.confidence.desc())
        )
    )


def _to_read(db: Session, document: SourceDocument) -> DocumentRead:
    read = DocumentRead.model_validate(document)
    source = db.get(KnowledgeSource, document.source_id)
    read.source_name = source.name if source else None
    read.section_count = (
        db.scalar(
            select(func.count())
            .select_from(DocumentSection)
            .where(DocumentSection.document_id == document.id)
        )
        or 0
    )
    read.categories = [
        c.category.value if hasattr(c.category, "value") else str(c.category)
        for c in _categories_for(db, document.id)
    ]
    return read


@router.get("", response_model=DocumentListResponse)
def list_documents(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    source_id: uuid.UUID | None = Query(default=None),
    document_status: DocumentStatus | None = Query(default=None, alias="status"),
    document_type: str | None = Query(default=None, max_length=40),
    category: AgriculturalCategory | None = Query(default=None),
    language: str | None = Query(default=None, max_length=16),
    needs_ocr: bool | None = Query(default=None),
    search: str | None = Query(default=None, max_length=300),
    current_only: bool = Query(
        default=True,
        description="Show only current revisions. History stays reachable per document.",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> DocumentListResponse:
    conditions = []
    if source_id:
        conditions.append(SourceDocument.source_id == source_id)
    if document_status is not None:
        conditions.append(SourceDocument.status == document_status)
    if document_type:
        conditions.append(SourceDocument.document_type == document_type)
    if language:
        conditions.append(SourceDocument.language == language)
    if needs_ocr is not None:
        conditions.append(SourceDocument.needs_ocr.is_(needs_ocr))
    if current_only:
        conditions.append(SourceDocument.is_current.is_(True))
    if search:
        pattern = f"%{search.strip().lower()}%"
        conditions.append(
            func.lower(func.coalesce(SourceDocument.title, "")).like(pattern)
            | func.lower(SourceDocument.url).like(pattern)
            | func.lower(func.coalesce(SourceDocument.author, "")).like(pattern)
        )
    if category is not None:
        conditions.append(
            SourceDocument.id.in_(
                select(DocumentCategory.document_id).where(
                    DocumentCategory.category == category
                )
            )
        )

    total = (
        db.scalar(select(func.count()).select_from(SourceDocument).where(*conditions)) or 0
    )
    documents = db.scalars(
        select(SourceDocument)
        .where(*conditions)
        .order_by(SourceDocument.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return DocumentListResponse(
        items=[_to_read(db, d) for d in documents],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/statistics", response_model=DocumentStatisticsResponse)
def get_statistics(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    source_id: uuid.UUID | None = Query(default=None),
) -> DocumentStatisticsResponse:
    """Document-library counters, computed from the database on each call."""
    return DocumentStatisticsResponse(**document_statistics(db, source_id))


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    include_text: bool = Query(
        default=False, description="Include the extracted text bodies in the response."
    ),
) -> DocumentDetail:
    document = _load_document(db, document_id)
    detail = DocumentDetail.model_validate(_to_read(db, document).model_dump())

    detail.category_detail = [
        {
            "category": c.category.value if hasattr(c.category, "value") else str(c.category),
            "confidence": c.confidence,
            "is_primary": c.is_primary,
            "matched_terms": c.matched_terms,
            "method": c.method,
            "rule_version": c.rule_version,
        }
        for c in _categories_for(db, document.id)
    ]

    # Revision chain for this URL, newest first. Old revisions are preserved.
    detail.revisions = [
        {
            "id": str(revision.id),
            "revision": revision.revision,
            "status": revision.status.value,
            "extracted_at": (
                revision.extracted_at.isoformat() if revision.extracted_at else None
            ),
            "extraction_quality": revision.extraction_quality,
            "character_count": revision.character_count,
            "section_count": db.scalar(
                select(func.count())
                .select_from(DocumentSection)
                .where(DocumentSection.document_id == revision.id)
            )
            or 0,
            "is_current": bool(revision.is_current),
        }
        for revision in db.scalars(
            select(SourceDocument)
            .where(
                SourceDocument.source_id == document.source_id,
                SourceDocument.url == document.url,
            )
            .order_by(SourceDocument.revision.desc())
        )
    ]

    if include_text:
        detail.original_text = document.original_text
        detail.cleaned_text = document.cleaned_text
    return detail


@router.get("/{document_id}/sections", response_model=list[DocumentSectionRead])
def list_sections(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    kind: str | None = Query(default=None, max_length=30),
    page_number: int | None = Query(default=None, ge=1),
    limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
) -> list[DocumentSectionRead]:
    """Ordered sections for the document viewer.

    Table sections carry their preserved row/column grid in ``table_data``.
    """
    _load_document(db, document_id)
    conditions = [DocumentSection.document_id == document_id]
    if kind:
        conditions.append(DocumentSection.kind == kind)
    if page_number is not None:
        conditions.append(DocumentSection.page_number == page_number)
    sections = db.scalars(
        select(DocumentSection)
        .where(*conditions)
        .order_by(DocumentSection.ordinal)
        .limit(limit)
        .offset(offset)
    ).all()
    return [DocumentSectionRead.model_validate(s) for s in sections]


def _ingest_result(db: Session, outcome) -> IngestResultRead:
    return IngestResultRead(
        document=_to_read(db, outcome.document),
        fetched=outcome.fetched,
        stored=outcome.stored,
        extracted=outcome.extracted,
        unchanged=outcome.unchanged,
        status=outcome.status.value,
        byte_size=outcome.byte_size,
        content_sha256=outcome.content_sha256,
        storage_key=outcome.storage_key,
        message=outcome.message,
        section_count=db.scalar(
            select(func.count())
            .select_from(DocumentSection)
            .where(DocumentSection.document_id == outcome.document.id)
        )
        or 0,
        extraction_quality=outcome.document.extraction_quality,
        extraction_error=outcome.document.extraction_error,
    )


@router.post("/{document_id}/ingest", response_model=IngestResultRead)
def post_ingest(
    document_id: uuid.UUID,
    payload: DocumentIngestRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_collector),
) -> IngestResultRead:
    """Fetch, store and extract a registered document.

    Refused with 403 unless the owning source records ``extraction_allowed``
    with a legal basis. The gate runs before any network request.
    """
    document = _load_document(db, document_id)
    try:
        outcome = ingest_document(
            db,
            document=document,
            actor=audit.user_actor(current_user),
            force=payload.force,
        )
    except DocumentPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DocumentFetchError as exc:
        # A fetch/content-policy refusal is a bad gateway, not a server fault.
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="document.ingest_requested",
        actor=audit.user_actor(current_user),
        entity_type="source_document",
        entity_id=outcome.document.id,
        summary=f"Ingest of {outcome.document.url}: {outcome.status.value}",
        payload=outcome.as_dict(),
        ip_address=ip,
        user_agent=user_agent,
    )
    return _ingest_result(db, outcome)


@router.post("/{document_id}/reprocess", response_model=IngestResultRead)
def post_reprocess(
    document_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_collector),
) -> IngestResultRead:
    """Re-extract from the retained original, creating a NEW revision.

    The previous revision is preserved, so an extractor regression is always
    recoverable. Falls back to a fresh fetch only when no original was kept.
    """
    document = _load_document(db, document_id)
    try:
        outcome = reprocess_document(
            db, document=document, actor=audit.user_actor(current_user)
        )
    except DocumentPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DocumentFetchError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="document.reprocess_requested",
        actor=audit.user_actor(current_user),
        entity_type="source_document",
        entity_id=outcome.document.id,
        summary=(
            f"Re-extract of {outcome.document.url} "
            f"(revision {outcome.document.revision})"
        ),
        payload=outcome.as_dict(),
        ip_address=ip,
        user_agent=user_agent,
    )
    return _ingest_result(db, outcome)


@router.post("/{document_id}/review", response_model=DocumentRead)
def post_review(
    document_id: uuid.UUID,
    payload: DocumentReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> DocumentRead:
    """Approve or reject an extraction. Reviewer role or above."""
    document = _load_document(db, document_id)
    try:
        updated = review_document(
            db,
            document=document,
            approve=payload.approved,
            reviewer=current_user,
            notes=payload.notes,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="document.review_submitted",
        actor=audit.user_actor(current_user),
        entity_type="source_document",
        entity_id=updated.id,
        summary=(
            f"{'Approved' if payload.approved else 'Rejected'} extraction of {updated.url}"
        ),
        payload={"approved": payload.approved, "status": updated.status.value},
        ip_address=ip,
        user_agent=user_agent,
    )
    return _to_read(db, updated)


@router.post(
    "/{document_id}/claims",
    response_model=ClaimProposalResponse,
    status_code=status.HTTP_201_CREATED,
)
def propose_claims(
    document_id: uuid.UUID,
    payload: ClaimProposalRequest,
    request: Request,
    db: Session = Depends(get_db),
    # Proposing candidates is collection work, not a review decision. Nothing
    # here approves anything: every claim lands unverified.
    current_user: User = Depends(require_collector),
) -> ClaimProposalResponse:
    """Propose candidate knowledge claims from this document's stored text.

    Runs the deterministic extractor over the document's sections and writes
    the sentences that carry a quantity as unverified candidate claims, each
    with evidence pointing at the page it came from.

    Idempotent: a claim is identified by its document and normalised statement,
    so re-running adds nothing. Safety-critical statements are marked high risk
    and their record is routed to ``HIGH_RISK`` review, which an ordinary
    reviewer cannot clear.
    """
    document = db.get(SourceDocument, document_id)
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Document not found"
        )

    try:
        result = claim_service.propose_claims(
            db,
            document=document,
            max_claims=payload.max_claims,
            actor=current_user,
        )
    except claim_service.ClaimsNotPermitted as exc:
        # 403: a permission decision, and the message says what to record.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="document.claims_proposed",
        actor=audit.user_actor(current_user),
        entity_type="source_document",
        entity_id=document.id,
        summary=(
            f"Proposed {result.claims_created} candidate claim(s) "
            f"({result.high_risk} high risk) from {document.url}"
        ),
        payload=result.as_dict(),
        ip_address=ip,
        user_agent=user_agent,
    )
    db.commit()
    return ClaimProposalResponse(**result.as_dict())


@router.post("/{document_id}/approve-and-publish")
def approve_and_publish(
    document_id: uuid.UUID,
    payload: DocumentReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> dict:
    """One-click review approval + public package publish.

    Approves the document, and immediately rebuilds & publishes the public
    ``growguide-public`` knowledge package so the approved content goes online
    for the app and public API right away.
    """
    import tempfile
    from datetime import UTC, datetime
    from pathlib import Path

    from app.packages.builder import PackageSpec
    from app.packages.publisher import PackagePublishError, build_and_publish

    document = _load_document(db, document_id)
    if document.status is not DocumentStatus.APPROVED:
        try:
            document = review_document(
                db,
                document=document,
                approve=True,
                reviewer=current_user,
                notes=payload.notes or "Approved and published online.",
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc

    version_tag = datetime.now(UTC).strftime("%Y.%m.%d.%H%M%S")
    spec = PackageSpec(
        key="growguide-public",
        display_name="GrowGuide Public Knowledge",
        version=version_tag,
        language=document.language or "en",
        description="Published public knowledge bundle updated directly from document review.",
        include_species=True,
        include_claims=True,
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        try:
            published = build_and_publish(
                db,
                spec,
                output_dir=Path(tmpdir),
                actor=audit.user_actor(current_user),
                allow_empty=False,
            )
        except PackagePublishError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="document.approved_and_published",
        actor=audit.user_actor(current_user),
        entity_type="source_document",
        entity_id=document.id,
        summary=f"Approved and published {document.url} in {published.package.package_key}@{published.version.version}",
        ip_address=ip,
        user_agent=user_agent,
    )
    db.commit()
    return {
        "document": _to_read(db, document).model_dump(mode="json"),
        "package_key": published.package.package_key,
        "version": published.version.version,
        "record_count": published.version.record_count,
        "claim_count": published.version.claim_count,
        "download_url": f"/api/v1/packages/{published.package.package_key}/download",
    }
