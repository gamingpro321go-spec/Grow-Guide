"""Claims, evidence and the evidence-review workflow.

Administrative surface over ``app.knowledge.evidence``. The workflow rules
live in that module so there is one place they are enforced; this router adds
HTTP shape, role checks and audit context.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    ClaimDetail,
    ClaimListResponse,
    ClaimRead,
    ClaimReadinessResponse,
    ClaimReviewRequest,
    ClaimReviewResponse,
    ClaimRevisionRead,
    ClaimUpdateRequest,
    EvidenceAttachRequest,
    EvidenceDetachRequest,
    EvidenceEventRead,
    EvidenceListResponse,
    EvidenceRead,
    EvidenceReviewRequest,
    EvidenceStatisticsResponse,
    ReviewQueueBackfillResponse,
    ReviewQueueItemRead,
    ReviewQueueResponse,
)
from app.auth.dependencies import (
    client_fingerprint,
    require_admin,
    require_any_user,
    require_reviewer,
)
from app.database.models import (
    ClaimRevision,
    ConflictRecord,
    EvidenceEvent,
    EvidenceRecord,
    EvidenceStance,
    KnowledgeClaim,
    ReviewQueueItem,
    ReviewState,
    SourceDocument,
    User,
    VerificationStatus,
)
from app.database.session import get_db
from app.knowledge import claims as claim_service
from app.knowledge.evidence import (
    EvidenceError,
    HighRiskReviewRefused,
    attach_evidence,
    claim_readiness,
    detach_evidence,
    evidence_for_claim,
    evidence_statistics,
    review_claim,
    review_evidence,
    update_claim,
)
from app.services import audit

router = APIRouter(tags=["evidence"])


def _load_claim(db: Session, claim_id: uuid.UUID) -> KnowledgeClaim:
    claim = db.get(KnowledgeClaim, claim_id)
    if claim is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Claim not found")
    return claim


def _load_evidence(db: Session, evidence_id: uuid.UUID) -> EvidenceRecord:
    evidence = db.get(EvidenceRecord, evidence_id)
    if evidence is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evidence not found")
    return evidence


def _claim_read(db: Session, claim: KnowledgeClaim) -> ClaimRead:
    read = ClaimRead.model_validate(claim)
    read.evidence_count = (
        db.scalar(
            select(func.count())
            .select_from(EvidenceRecord)
            .where(
                EvidenceRecord.claim_id == claim.id,
                EvidenceRecord.is_active.is_(True),
            )
        )
        or 0
    )
    read.contradicting_count = (
        db.scalar(
            select(func.count())
            .select_from(EvidenceRecord)
            .where(
                EvidenceRecord.claim_id == claim.id,
                EvidenceRecord.is_active.is_(True),
                EvidenceRecord.stance == EvidenceStance.CONTRADICTS,
            )
        )
        or 0
    )
    return read


# --- claims ---------------------------------------------------------------


@router.get("/claims", response_model=ClaimListResponse)
def list_claims(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    search: str | None = Query(default=None, max_length=300),
    crop: str | None = Query(default=None, max_length=200),
    region: str | None = Query(default=None, max_length=200),
    claim_type: str | None = Query(default=None, max_length=80),
    verification_status: VerificationStatus | None = Query(default=None),
    without_evidence: bool | None = Query(
        default=None, description="Only claims with no active supporting evidence."
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ClaimListResponse:
    conditions = []
    if crop:
        conditions.append(func.lower(KnowledgeClaim.crop_name) == crop.strip().lower())
    if region:
        conditions.append(func.lower(KnowledgeClaim.region) == region.strip().lower())
    if claim_type:
        conditions.append(KnowledgeClaim.claim_type == claim_type)
    if verification_status is not None:
        conditions.append(KnowledgeClaim.verification_status == verification_status)
    if search:
        pattern = f"%{search.strip().lower()}%"
        conditions.append(
            func.lower(KnowledgeClaim.statement).like(pattern)
            | func.lower(func.coalesce(KnowledgeClaim.crop_name, "")).like(pattern)
        )
    if without_evidence:
        conditions.append(
            KnowledgeClaim.id.notin_(
                select(EvidenceRecord.claim_id).where(EvidenceRecord.is_active.is_(True))
            )
        )

    total = db.scalar(select(func.count()).select_from(KnowledgeClaim).where(*conditions)) or 0
    claims = db.scalars(
        select(KnowledgeClaim)
        .where(*conditions)
        .order_by(KnowledgeClaim.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return ClaimListResponse(
        items=[_claim_read(db, c) for c in claims],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/claims/statistics", response_model=EvidenceStatisticsResponse)
def get_statistics(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> EvidenceStatisticsResponse:
    """Evidence counters for the review dashboard, computed from the database."""
    return EvidenceStatisticsResponse(**evidence_statistics(db))


@router.get("/claims/review-queue", response_model=ReviewQueueResponse)
def list_review_queue(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    expert_only: bool = Query(
        False, description="Only items a subject-matter reviewer must clear."
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_user),
) -> ReviewQueueResponse:
    """The review queue, most urgent first.

    Ordered by priority then age, so safety-critical statements surface ahead
    of routine observations instead of being buried by them.
    """
    conditions = [ReviewQueueItem.state == ReviewState.PENDING]
    if expert_only:
        conditions.append(ReviewQueueItem.requires_subject_matter_expert.is_(True))

    total = db.scalar(
        select(func.count()).select_from(ReviewQueueItem).where(*conditions)
    ) or 0
    pending = db.scalar(
        select(func.count())
        .select_from(ReviewQueueItem)
        .where(ReviewQueueItem.state == ReviewState.PENDING)
    ) or 0
    expert = db.scalar(
        select(func.count())
        .select_from(ReviewQueueItem)
        .where(
            ReviewQueueItem.state == ReviewState.PENDING,
            ReviewQueueItem.requires_subject_matter_expert.is_(True),
        )
    ) or 0

    rows = db.scalars(
        select(ReviewQueueItem)
        .where(*conditions)
        .order_by(ReviewQueueItem.priority, ReviewQueueItem.created_at)
        .offset(offset)
        .limit(limit)
    ).all()

    items: list[ReviewQueueItemRead] = []
    for row in rows:
        claim = db.get(KnowledgeClaim, row.claim_id) if row.claim_id else None
        evidence = None
        if claim is not None:
            evidence = db.scalar(
                select(EvidenceRecord)
                .where(EvidenceRecord.claim_id == claim.id)
                .limit(1)
            )
        items.append(
            ReviewQueueItemRead(
                id=str(row.id),
                claim_id=str(row.claim_id) if row.claim_id else None,
                record_id=str(row.record_id) if row.record_id else None,
                state=row.state.value,
                priority=row.priority,
                requires_subject_matter_expert=row.requires_subject_matter_expert,
                reason=row.reason,
                claim_type=claim.claim_type if claim else None,
                statement=claim.statement if claim else None,
                crop_name=claim.crop_name if claim else None,
                region=claim.region if claim else None,
                risk_level=claim.risk_level.value if claim else None,
                page_number=claim.page_number if claim else None,
                citation=evidence.citation if evidence else None,
                source_url=claim.source_url if claim else None,
            )
        )

    return ReviewQueueResponse(
        items=items,
        total=total,
        pending=pending,
        requiring_expert=expert,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/claims/review-queue/backfill", response_model=ReviewQueueBackfillResponse
)
def backfill_review_queue(
    request: Request,
    limit: int = Query(5000, ge=1, le=20000),
    db: Session = Depends(get_db),
    # Queueing work for reviewers is a review-stage action, not collection.
    current_user: User = Depends(require_reviewer),
) -> ReviewQueueBackfillResponse:
    """Queue claims that were proposed before the review queue was wired.

    Idempotent: a claim already in the queue is left alone, so this cannot
    stack duplicate work onto a reviewer.
    """
    result = claim_service.backfill_review_queue(db, limit=limit)

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="review.queue_backfilled",
        actor=audit.user_actor(current_user),
        entity_type="review_queue",
        summary=(
            f"Queued {result['queued']} claim(s) for review; "
            f"{result['already_queued']} were already queued"
        ),
        payload=result,
        ip_address=ip,
        user_agent=user_agent,
    )
    db.commit()
    return ReviewQueueBackfillResponse(**result)


@router.get("/claims/{claim_id}", response_model=ClaimDetail)
def get_claim(
    claim_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    include_detached: bool = Query(default=False),
) -> ClaimDetail:
    claim = _load_claim(db, claim_id)
    detail = ClaimDetail.model_validate(_claim_read(db, claim).model_dump())

    detail.evidence = [
        EvidenceRead.model_validate(e)
        for e in evidence_for_claim(db, claim.id, include_detached=include_detached)
    ]
    detail.revisions = [
        ClaimRevisionRead.model_validate(r)
        for r in db.scalars(
            select(ClaimRevision)
            .where(ClaimRevision.claim_id == claim.id)
            .order_by(ClaimRevision.revision.desc())
        )
    ]
    detail.readiness = ClaimReadinessResponse(**claim_readiness(db, claim).as_dict())
    detail.conflicts = [
        {
            "id": str(c.id),
            "conflict_type": c.conflict_type,
            "severity": c.severity.value,
            "other_claim_id": str(
                c.right_claim_id if c.left_claim_id == claim.id else c.left_claim_id
            ),
            "resolved": c.resolved_at is not None,
            "resolution": c.resolution,
            "comparison": c.comparison,
        }
        for c in db.scalars(
            select(ConflictRecord).where(
                (ConflictRecord.left_claim_id == claim.id)
                | (ConflictRecord.right_claim_id == claim.id)
            )
        )
    ]
    return detail


@router.get("/claims/{claim_id}/readiness", response_model=ClaimReadinessResponse)
def get_readiness(
    claim_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> ClaimReadinessResponse:
    """Whether this claim may be published, and precisely why not."""
    claim = _load_claim(db, claim_id)
    return ClaimReadinessResponse(**claim_readiness(db, claim).as_dict())


@router.patch("/claims/{claim_id}", response_model=ClaimDetail)
def patch_claim(
    claim_id: uuid.UUID,
    payload: ClaimUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> ClaimDetail:
    """Edit a claim.

    A substantive change writes a revision snapshot and RESETS any human
    verification: the wording that was approved is no longer the wording on
    file.
    """
    claim = _load_claim(db, claim_id)
    changes = payload.model_dump(exclude_unset=True, exclude={"change_reason"})
    if not changes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No fields supplied to change.",
        )

    update_claim(
        db,
        claim=claim,
        changes=changes,
        change_reason=payload.change_reason,
        actor=current_user,
    )
    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="claim.edited",
        actor=audit.user_actor(current_user),
        entity_type="knowledge_claim",
        entity_id=claim.id,
        summary=f"Edited claim {claim.id}",
        payload={"fields": sorted(changes)},
        ip_address=ip,
        user_agent=user_agent,
    )
    return get_claim(claim_id, db=db, _=current_user, include_detached=False)


# --- evidence -------------------------------------------------------------


@router.get("/evidence", response_model=EvidenceListResponse)
def list_evidence(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    claim_id: uuid.UUID | None = Query(default=None),
    stance: EvidenceStance | None = Query(default=None),
    verification_status: VerificationStatus | None = Query(default=None),
    include_detached: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> EvidenceListResponse:
    conditions = []
    if claim_id:
        conditions.append(EvidenceRecord.claim_id == claim_id)
    if stance is not None:
        conditions.append(EvidenceRecord.stance == stance)
    if verification_status is not None:
        conditions.append(EvidenceRecord.verification_status == verification_status)
    if not include_detached:
        conditions.append(EvidenceRecord.is_active.is_(True))

    total = db.scalar(select(func.count()).select_from(EvidenceRecord).where(*conditions)) or 0
    rows = db.scalars(
        select(EvidenceRecord)
        .where(*conditions)
        .order_by(EvidenceRecord.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return EvidenceListResponse(
        items=[EvidenceRead.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/claims/{claim_id}/evidence",
    response_model=EvidenceRead,
    status_code=status.HTTP_201_CREATED,
)
def post_evidence(
    claim_id: uuid.UUID,
    payload: EvidenceAttachRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> EvidenceRead:
    """Attach evidence to a claim."""
    claim = _load_claim(db, claim_id)
    document = None
    if payload.document_id is not None:
        document = db.get(SourceDocument, payload.document_id)
        if document is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Document not found"
            )

    try:
        evidence = attach_evidence(
            db,
            claim=claim,
            document=document,
            section_id=payload.section_id,
            research_study_id=payload.research_study_id,
            source_url=payload.source_url,
            page_number=payload.page_number,
            section_reference=payload.section_reference,
            quoted_excerpt=payload.quoted_excerpt,
            citation=payload.citation,
            evidence_class=payload.evidence_class,
            stance=payload.stance,
            strength=payload.strength,
            quality_factors=payload.quality_factors,
            extraction_method=payload.extraction_method,
            actor=current_user,
        )
    except EvidenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="evidence.attach_requested",
        actor=audit.user_actor(current_user),
        entity_type="evidence_record",
        entity_id=evidence.id,
        summary=f"Attached evidence to claim {claim.id}",
        ip_address=ip,
        user_agent=user_agent,
    )
    return EvidenceRead.model_validate(evidence)


@router.post("/evidence/{evidence_id}/detach", response_model=EvidenceRead)
def post_detach(
    evidence_id: uuid.UUID,
    payload: EvidenceDetachRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> EvidenceRead:
    """Detach evidence. The record is retained with its full history."""
    evidence = _load_evidence(db, evidence_id)
    try:
        detach_evidence(db, evidence=evidence, reason=payload.reason, actor=current_user)
    except EvidenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return EvidenceRead.model_validate(evidence)


@router.post("/evidence/{evidence_id}/review", response_model=EvidenceRead)
def post_evidence_review(
    evidence_id: uuid.UUID,
    payload: EvidenceReviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> EvidenceRead:
    """Verify or dispute evidence.

    ``expert=true`` requires the subject_matter_reviewer role: expert
    verification is what high-risk veterinary and agro-chemical content needs,
    so an ordinary reviewer cannot grant it.
    """
    evidence = _load_evidence(db, evidence_id)
    if payload.expert and current_user.role.value != "subject_matter_reviewer":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Expert verification requires the subject_matter_reviewer role."
            ),
        )
    review_evidence(
        db,
        evidence=evidence,
        verified=payload.verified,
        reviewer=current_user,
        expert=payload.expert,
        strength=payload.strength,
        quality_factors=payload.quality_factors,
        notes=payload.notes,
    )
    return EvidenceRead.model_validate(evidence)


@router.get("/evidence/{evidence_id}/events", response_model=list[EvidenceEventRead])
def list_events(
    evidence_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> list[EvidenceEventRead]:
    """Full append-only history of one evidence record."""
    _load_evidence(db, evidence_id)
    events = db.scalars(
        select(EvidenceEvent)
        .where(EvidenceEvent.evidence_id == evidence_id)
        .order_by(EvidenceEvent.created_at)
    ).all()
    return [EvidenceEventRead.model_validate(e) for e in events]


@router.delete("/evidence/{evidence_id}", status_code=status.HTTP_405_METHOD_NOT_ALLOWED)
def delete_evidence(evidence_id: uuid.UUID, _: User = Depends(require_admin)) -> None:
    """Deleting evidence is not supported.

    Evidence is detached, never destroyed: a reviewer must always be able to
    see what a claim once rested on.
    """
    raise HTTPException(
        status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
        detail=(
            "Evidence is never deleted. Detach it instead, with a reason -- the "
            "record and its history are retained."
        ),
    )


@router.post("/claims/{claim_id}/review", response_model=ClaimReviewResponse)
def post_claim_review(
    claim_id: uuid.UUID,
    payload: ClaimReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> ClaimReviewResponse:
    """Approve, reject, or send a claim back for correction.

    Approving a HIGH-risk claim -- pesticide, chemical, dose, veterinary --
    requires the REVIEW_HIGH_RISK capability, which the administrator role
    deliberately does not hold. Rejecting one does not: refusing something is
    never the dangerous direction.

    Only approved claims become publishable; the package builder filters on
    the status this endpoint sets.
    """
    claim = _load_claim(db, claim_id)
    try:
        review_claim(
            db,
            claim=claim,
            decision=payload.decision,
            reviewer=current_user,
            notes=payload.notes,
        )
    except HighRiskReviewRefused as exc:
        # 403, not 400: this is a permission decision, and the message names
        # what the reviewer can still do instead.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    item = db.scalar(
        select(ReviewQueueItem).where(ReviewQueueItem.claim_id == claim.id)
    )
    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="claim.review_submitted",
        actor=audit.user_actor(current_user),
        entity_type="knowledge_claim",
        entity_id=claim.id,
        summary=f"{payload.decision} recorded on claim {claim.id}",
        payload={"decision": payload.decision, "notes": payload.notes},
        ip_address=ip,
        user_agent=user_agent,
    )
    db.commit()

    return ClaimReviewResponse(
        claim_id=str(claim.id),
        decision=payload.decision,
        verification_status=claim.verification_status.value,
        risk_level=claim.risk_level.value,
        reviewed_by=current_user.email,
        reviewed_at=claim.reviewed_at.isoformat() if claim.reviewed_at else None,
        expert_review=claim.verification_status is VerificationStatus.EXPERT_VERIFIED,
        queue_state=item.state.value if item else None,
        notes=payload.notes,
    )
