"""Cross-cutting quality: contradictions and duplicate candidates.

Every module detects its own duplicates and contradictions, each with the
rules that make sense for its data: byte and perceptual hashes for images, DOI
and title for studies, normalised names for graph entities, qualifier-aware
comparison for graph edges and claims. A reviewer should not have to visit six
screens to find out what needs deciding, so this router gathers them.

It only *gathers*. Nothing here resolves, merges or picks a winner -- that
stays true across all of them, and it is the reason the counts are worth
looking at at all.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    ConflictOverviewResponse,
    DuplicateOverviewResponse,
    QualityGroupRead,
)
from app.auth.dependencies import require_any_user
from app.database.models import (
    ConflictRecord,
    DuplicateCandidate,
    EvidenceRecord,
    GraphEntity,
    ImageAsset,
    KnowledgeClaim,
    ResearchStudy,
    SourceDocument,
    User,
)
from app.database.session import get_db
from app.images import service as images
from app.knowledge import graph as graph_service
from app.research import service as research_service

router = APIRouter(prefix="/quality", tags=["quality"])


def _label(value: str | None, fallback: str) -> str:
    return value if value else fallback


@router.get("/conflicts", response_model=ConflictOverviewResponse)
def list_conflicts(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    limit: int = Query(default=100, ge=1, le=500),
) -> ConflictOverviewResponse:
    """Everything that genuinely contradicts, from every module.

    The shared rule across all of them: two statements conflict only when they
    assert different things under the *same* conditions. Differing region,
    season, soil or growth stage means differently scoped knowledge, and both
    are kept. Nothing on this screen has been resolved automatically.
    """
    groups: list[QualityGroupRead] = []

    # --- claim-level contradictions ---------------------------------------
    claim_conflicts = db.scalars(
        select(ConflictRecord)
        .where(ConflictRecord.resolved_at.is_(None))
        .order_by(ConflictRecord.created_at.desc())
        .limit(limit)
    ).all()
    for record in claim_conflicts:
        left = db.get(KnowledgeClaim, record.left_claim_id)
        right = db.get(KnowledgeClaim, record.right_claim_id)
        groups.append(
            QualityGroupRead(
                source="claims",
                kind=record.conflict_type,
                severity=record.severity.value,
                summary=(
                    f"{_label(left.statement if left else None, 'A claim')[:120]} "
                    f"vs {_label(right.statement if right else None, 'another claim')[:120]}"
                ),
                reason=(
                    "Two claims assert different values under conditions that "
                    "matched on every dimension compared."
                ),
                item_ids=[str(record.left_claim_id), str(record.right_claim_id)],
                details=record.comparison or {},
                review_path=f"/claims/{record.left_claim_id}",
            )
        )

    # --- graph-level contradictions ---------------------------------------
    for conflict in graph_service.detect_conflicts(db, limit=limit):
        groups.append(
            QualityGroupRead(
                source="knowledge_graph",
                kind=conflict.relationship_type,
                severity="moderate",
                summary=f"{conflict.subject_name}: {conflict.relationship_type}",
                reason=conflict.reason,
                item_ids=[
                    conflict.left_relationship_id,
                    conflict.right_relationship_id,
                ],
                details={
                    "shared_qualifiers": conflict.shared_qualifiers,
                    "left_value": conflict.left_value,
                    "right_value": conflict.right_value,
                },
                review_path="/knowledge-graph",
            )
        )

    # --- retracted studies still cited -------------------------------------
    #
    # Not a contradiction between two statements, but it belongs on the same
    # screen: a claim whose support has been withdrawn needs the same decision.
    retracted = db.scalars(
        select(ResearchStudy).where(ResearchStudy.is_retracted.is_(True)).limit(limit)
    ).all()
    for study in retracted:
        affected = (
            db.scalar(
                select(func.count(func.distinct(EvidenceRecord.claim_id))).where(
                    EvidenceRecord.research_study_id == study.id,
                    EvidenceRecord.is_active.is_(True),
                )
            )
            or 0
        )
        if affected == 0:
            continue
        groups.append(
            QualityGroupRead(
                source="research",
                kind="retracted_support",
                severity="high",
                summary=f"Retracted: {study.title[:140]}",
                reason=(
                    f"{affected} claim(s) still cite this retracted study. A "
                    "retraction removes the support, not the claim, so each one "
                    "must be re-reviewed."
                ),
                item_ids=[str(study.id)],
                details={"affected_claims": affected},
                review_path="/research",
            )
        )

    by_source: dict[str, int] = {}
    for group in groups:
        by_source[group.source] = by_source.get(group.source, 0) + 1

    return ConflictOverviewResponse(
        items=groups[:limit],
        total=len(groups),
        by_source=by_source,
        notice=(
            "Nothing here has been resolved automatically. Differently scoped "
            "knowledge is not a conflict and does not appear."
        ),
    )


@router.get("/duplicates", response_model=DuplicateOverviewResponse)
def list_duplicates(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    limit: int = Query(default=100, ge=1, le=500),
) -> DuplicateOverviewResponse:
    """Duplicate candidates from every module. Nothing is merged."""
    groups: list[QualityGroupRead] = []

    # --- documents: identical stored content -------------------------------
    rows = db.execute(
        select(SourceDocument.content_sha256, func.count())
        .where(SourceDocument.content_sha256.is_not(None))
        .group_by(SourceDocument.content_sha256)
        .having(func.count() > 1)
        .limit(limit)
    ).all()
    for checksum, count in rows:
        documents = db.scalars(
            select(SourceDocument).where(SourceDocument.content_sha256 == checksum)
        ).all()
        groups.append(
            QualityGroupRead(
                source="documents",
                kind="exact_content",
                severity="low",
                summary=f"{count} documents with identical content",
                reason=(
                    "The stored bytes are identical, so these URLs serve the "
                    "same page. Usually a site publishing one article at "
                    "several addresses."
                ),
                item_ids=[str(d.id) for d in documents],
                details={"content_sha256": checksum},
                review_path="/documents",
            )
        )

    # --- images: exact and perceptual --------------------------------------
    for group in images.find_duplicates(db, limit=limit):
        groups.append(
            QualityGroupRead(
                source="images",
                kind=f"image_{group.kind}",
                severity="low",
                summary=(
                    "Byte-identical images"
                    if group.kind == "exact"
                    else f"Perceptually identical, {group.distance} bit(s) apart"
                ),
                reason=group.reason,
                item_ids=group.image_ids,
                details={"distance": group.distance},
                review_path="/images",
            )
        )

    # --- studies: DOI and title --------------------------------------------
    seen_pairs: set[tuple[str, ...]] = set()
    for study in db.scalars(
        select(ResearchStudy).where(ResearchStudy.duplicate_of_id.is_(None)).limit(500)
    ):
        for match in research_service.find_possible_duplicates(db, study=study):
            pair = tuple(sorted((str(study.id), match.study_id)))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            groups.append(
                QualityGroupRead(
                    source="research",
                    kind=f"study_{match.basis}",
                    severity="moderate" if match.basis == "title" else "low",
                    summary=f"{study.title[:120]} / {match.title[:120]}",
                    reason=match.reason,
                    item_ids=list(pair),
                    details={"basis": match.basis},
                    review_path="/research",
                )
            )
            if len(groups) >= limit:
                break

    # --- recorded candidates from earlier passes ---------------------------
    for candidate in db.scalars(
        select(DuplicateCandidate)
        .where(DuplicateCandidate.resolved_at.is_(None))
        .limit(limit)
    ):
        groups.append(
            QualityGroupRead(
                source="recorded",
                kind=candidate.method.value,
                severity="low",
                summary=f"{candidate.entity_type} pair awaiting a decision",
                reason=(
                    "Recorded by an earlier detection pass and not yet resolved."
                ),
                item_ids=[str(candidate.left_id), str(candidate.right_id)],
                details={"similarity": candidate.similarity, **(candidate.details or {})},
                review_path="/duplicates",
            )
        )

    by_source: dict[str, int] = {}
    for group in groups:
        by_source[group.source] = by_source.get(group.source, 0) + 1

    return DuplicateOverviewResponse(
        items=groups[:limit],
        total=len(groups),
        by_source=by_source,
        notice=(
            "Candidates only. Nothing is merged automatically anywhere in the "
            "platform; a person confirms each one, and the losing record is "
            "kept so existing references still resolve."
        ),
    )


@router.get("/graph-entities/by-type", response_model=dict)
def entities_by_type(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> dict:
    """Entity counts per type, for the domain screens.

    The domain pages -- crops, soils, diseases, livestock and the rest -- are
    views onto the knowledge graph filtered by entity type, rather than seven
    separate tables nothing populates. This tells each one whether it has
    anything to show.
    """
    counts = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): row[1]
        for row in db.execute(
            select(GraphEntity.entity_type, func.count())
            .where(GraphEntity.merged_into_id.is_(None))
            .group_by(GraphEntity.entity_type)
        ).all()
    }
    return {
        "counts": counts,
        "total": sum(counts.values()),
        "images": db.scalar(select(func.count()).select_from(ImageAsset)) or 0,
    }
