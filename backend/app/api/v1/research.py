"""Research intelligence API.

Studies, their DOI identity, retraction handling and their link to claims.
Citing a study goes through the evidence module, so a citation follows the
same review path as any other evidence.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    ClaimSupportResponse,
    DocumentDoiResponse,
    ResearchCiteRequest,
    ResearchListResponse,
    ResearchMergeRequest,
    ResearchRetractionRequest,
    ResearchReviewRequest,
    ResearchStatisticsResponse,
    ResearchStudyCreateRequest,
    ResearchStudyRead,
    RetractionImpactResponse,
    StudyMatchListResponse,
    StudyMatchRead,
)
from app.auth.dependencies import (
    client_fingerprint,
    require_any_user,
    require_reviewer,
)
from app.database.models import (
    EvidenceClass,
    EvidenceRecord,
    KnowledgeClaim,
    ResearchStudy,
    SourceDocument,
    User,
    VerificationStatus,
)
from app.database.session import get_db
from app.knowledge.evidence import EvidenceError
from app.research import service as research
from app.research.doi import InvalidDoiError, is_doi
from app.services import audit

router = APIRouter(prefix="/research", tags=["research"])


def _load_study(db: Session, study_id: uuid.UUID) -> ResearchStudy:
    study = db.get(ResearchStudy, study_id)
    if study is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Research study not found"
        )
    return study


def _study_read(db: Session, study: ResearchStudy) -> ResearchStudyRead:
    read = ResearchStudyRead.model_validate(study)
    read.citing_claims = (
        db.scalar(
            select(func.count(func.distinct(EvidenceRecord.claim_id))).where(
                EvidenceRecord.research_study_id == study.id,
                EvidenceRecord.is_active.is_(True),
            )
        )
        or 0
    )
    return read


# --- statistics and search ------------------------------------------------


@router.get("/statistics", response_model=ResearchStatisticsResponse)
def get_statistics(
    db: Session = Depends(get_db), _: User = Depends(require_any_user)
) -> ResearchStatisticsResponse:
    """Counts measured from the database."""
    return ResearchStatisticsResponse(**research.research_statistics(db))


@router.get("/studies", response_model=ResearchListResponse)
def list_studies(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    search: str | None = Query(default=None, max_length=300),
    evidence_class: EvidenceClass | None = Query(default=None),
    verification_status: VerificationStatus | None = Query(default=None),
    retracted: bool | None = Query(default=None),
    has_doi: bool | None = Query(default=None),
    include_merged: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ResearchListResponse:
    studies, total = research.search_studies(
        db,
        query=search,
        evidence_class=evidence_class,
        verification_status=verification_status,
        retracted=retracted,
        has_doi=has_doi,
        include_merged=include_merged,
        limit=limit,
        offset=offset,
    )
    return ResearchListResponse(
        items=[_study_read(db, s) for s in studies],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/studies", response_model=ResearchStudyRead, status_code=status.HTTP_201_CREATED
)
def create_study(
    payload: ResearchStudyCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> ResearchStudyRead:
    """Record a study, or return the existing one for the same DOI or title.

    A duplicate is not an error: an extraction pipeline needs the canonical
    record back.
    """
    document = None
    if payload.source_document_id is not None:
        document = db.get(SourceDocument, payload.source_document_id)
        if document is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Document not found"
            )

    try:
        study, created = research.register_study(
            db,
            title=payload.title,
            doi=payload.doi,
            authors=payload.authors,
            institution=payload.institution,
            journal=payload.journal,
            publication_date=payload.publication_date,
            methodology=payload.methodology,
            findings=payload.findings,
            limitations=payload.limitations,
            sample_size=payload.sample_size,
            study_region=payload.study_region,
            evidence_class=payload.evidence_class,
            peer_reviewed=payload.peer_reviewed,
            source_document=document,
            source_url=payload.source_url,
            metadata_source="manual",
            actor=current_user,
        )
    except research.ResearchError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="research.study_created" if created else "research.study_matched",
        actor=current_user,
        entity_type="research_study",
        entity_id=study.id,
        summary=study.title[:200],
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    db.refresh(study)
    return _study_read(db, study)


@router.get("/dois/validate")
def validate_doi(
    value: str = Query(min_length=1, max_length=300),
    _: User = Depends(require_any_user),
) -> dict:
    """Check and canonicalise a DOI without storing anything.

    Offline: no lookup is performed, so this says whether the identifier is
    well formed, not whether the paper exists.
    """
    from app.research.doi import clean_doi, doi_url, normalise_doi

    if not is_doi(value):
        try:
            clean_doi(value)
        except InvalidDoiError as exc:
            return {"valid": False, "reason": str(exc), "doi": None}
    return {
        "valid": True,
        "doi": clean_doi(value),
        "normalised": normalise_doi(value),
        "url": doi_url(value),
        "reason": (
            "Well formed. Existence is not checked: no external lookup is "
            "performed."
        ),
    }


@router.get("/documents/{document_id}/dois", response_model=DocumentDoiResponse)
def dois_in_document(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> DocumentDoiResponse:
    """Every DOI cited in a document's extracted text."""
    document = db.get(SourceDocument, document_id)
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Document not found"
        )
    found = research.dois_in_document(db, document=document)
    return DocumentDoiResponse(
        document_id=document.id, dois=found, total=len(found)
    )


@router.get("/claims/{claim_id}/support", response_model=ClaimSupportResponse)
def get_claim_support(
    claim_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> ClaimSupportResponse:
    """How this claim's research backing stands.

    ``may_present_as_extension_guidance`` is the one that matters: a claim
    resting only on primary research is a finding, not guidance, however good
    the research is.
    """
    claim = db.get(KnowledgeClaim, claim_id)
    if claim is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Claim not found"
        )
    return ClaimSupportResponse(**research.claim_support(db, claim=claim).as_dict())


@router.get("/studies/{study_id}", response_model=ResearchStudyRead)
def get_study(
    study_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> ResearchStudyRead:
    return _study_read(db, _load_study(db, study_id))


@router.get("/studies/{study_id}/duplicates", response_model=StudyMatchListResponse)
def list_duplicates(
    study_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> StudyMatchListResponse:
    """Possible duplicates. Nothing is merged automatically."""
    study = _load_study(db, study_id)
    matches = research.find_possible_duplicates(db, study=study)
    return StudyMatchListResponse(
        items=[StudyMatchRead(**m.as_dict()) for m in matches], total=len(matches)
    )


@router.post("/studies/{study_id}/merge", response_model=ResearchStudyRead)
def merge_study(
    study_id: uuid.UUID,
    payload: ResearchMergeRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> ResearchStudyRead:
    """Fold another study into this one, moving its evidence across."""
    keep = _load_study(db, study_id)
    merge = _load_study(db, payload.merge_study_id)
    try:
        research.merge_studies(
            db, keep=keep, merge=merge, reviewer=current_user, reason=payload.reason
        )
    except research.ResearchError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="research.merge_requested",
        actor=current_user,
        entity_type="research_study",
        entity_id=keep.id,
        summary=payload.reason,
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    db.refresh(keep)
    return _study_read(db, keep)


@router.post("/studies/{study_id}/review", response_model=ResearchStudyRead)
def review_study(
    study_id: uuid.UUID,
    payload: ResearchReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> ResearchStudyRead:
    study = _load_study(db, study_id)
    research.review_study(
        db,
        study=study,
        verified=payload.verified,
        reviewer=current_user,
        expert=payload.expert,
        notes=payload.notes,
    )
    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="research.review_recorded",
        actor=current_user,
        entity_type="research_study",
        entity_id=study.id,
        summary=f"-> {study.verification_status.value}",
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    db.refresh(study)
    return _study_read(db, study)


@router.post("/studies/{study_id}/retraction", response_model=RetractionImpactResponse)
def record_retraction(
    study_id: uuid.UUID,
    payload: ResearchRetractionRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> RetractionImpactResponse:
    """Flag a study as retracted and report which claims cite it.

    The study is kept. Deleting it would leave every citing claim still
    looking supported, which is the opposite of what a retraction means.
    """
    study = _load_study(db, study_id)
    try:
        affected = research.mark_retracted(
            db,
            study=study,
            reviewer=current_user,
            notes=payload.notes,
            retracted=payload.retracted,
        )
    except research.ResearchError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="research.retraction_recorded",
        actor=current_user,
        entity_type="research_study",
        entity_id=study.id,
        summary=f"{len(affected)} claim(s) need re-review",
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    return RetractionImpactResponse(
        study_id=study.id,
        is_retracted=study.is_retracted,
        affected_claim_ids=[c.id for c in affected],
        affected_claims=len(affected),
    )


@router.post("/studies/{study_id}/cite", status_code=status.HTTP_201_CREATED)
def cite_study(
    study_id: uuid.UUID,
    payload: ResearchCiteRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> dict:
    """Attach a study to a claim as evidence."""
    study = _load_study(db, study_id)
    claim = db.get(KnowledgeClaim, payload.claim_id)
    if claim is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Claim not found"
        )

    try:
        record = research.cite_study(
            db,
            claim=claim,
            study=study,
            stance=payload.stance.value,
            excerpt=payload.excerpt,
            actor=current_user,
        )
    except research.ResearchError as exc:
        # 409: the study exists but is not in a citable state.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except EvidenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="research.study_cited",
        actor=current_user,
        entity_type="research_study",
        entity_id=study.id,
        summary=f"Cited on claim {claim.id}",
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    return {
        "evidence_id": str(record.id),
        "claim_id": str(claim.id),
        "study_id": str(study.id),
        "stance": record.stance.value,
        "evidence_class": record.evidence_class.value,
        "verification_status": record.verification_status.value,
        "notice": (
            "Recorded as evidence and unverified. A citation does not make a "
            "claim verified; it goes through the same review as any other "
            "evidence."
        ),
    }
