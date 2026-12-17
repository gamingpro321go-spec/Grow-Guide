"""The agricultural knowledge graph API.

HTTP shape, role checks and audit context over ``app.knowledge.graph``. Every
rule that matters -- normalisation, provenance, merge safety, the refusal to
resolve a conflict automatically -- lives in that service module so it cannot
be bypassed by reaching the database another way.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    GraphConflictListResponse,
    GraphConflictRead,
    GraphEntityCreateRequest,
    GraphEntityListResponse,
    GraphEntityMergeRequest,
    GraphEntityRead,
    GraphEventRead,
    GraphRelationshipCreateRequest,
    GraphRelationshipListResponse,
    GraphRelationshipRead,
    GraphRetireRequest,
    GraphReviewRequest,
    GraphStatisticsResponse,
    GraphTraversalResponse,
    GraphVocabularyResponse,
)
from app.auth.dependencies import (
    client_fingerprint,
    require_any_user,
    require_reviewer,
)
from app.database.models import (
    EntityType,
    EvidenceRecord,
    GraphEntity,
    GraphEvent,
    GraphRelationship,
    KnowledgeClaim,
    RelationshipType,
    SourceDocument,
    User,
    VerificationStatus,
)
from app.database.session import get_db
from app.knowledge import graph as g
from app.services import audit

router = APIRouter(prefix="/graph", tags=["knowledge-graph"])


def _load_entity(db: Session, entity_id: uuid.UUID) -> GraphEntity:
    entity = db.get(GraphEntity, entity_id)
    if entity is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Graph entity not found"
        )
    return entity


def _load_relationship(db: Session, relationship_id: uuid.UUID) -> GraphRelationship:
    rel = db.get(GraphRelationship, relationship_id)
    if rel is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Graph relationship not found"
        )
    return rel


def _degree(db: Session, entity_id: uuid.UUID) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(GraphRelationship)
            .where(
                GraphRelationship.is_active.is_(True),
                or_(
                    GraphRelationship.subject_entity_id == entity_id,
                    GraphRelationship.object_entity_id == entity_id,
                ),
            )
        )
        or 0
    )


def _entity_read(db: Session, entity: GraphEntity) -> GraphEntityRead:
    read = GraphEntityRead.model_validate(entity)
    read.relationship_count = _degree(db, entity.id)
    return read


def _relationship_read(db: Session, rel: GraphRelationship) -> GraphRelationshipRead:
    read = GraphRelationshipRead.model_validate(rel)
    subject = db.get(GraphEntity, rel.subject_entity_id)
    object_ = db.get(GraphEntity, rel.object_entity_id)
    read.subject_name = subject.name if subject else None
    read.object_name = object_.name if object_ else None
    return read


# --- vocabulary and statistics -------------------------------------------


@router.get("/vocabulary", response_model=GraphVocabularyResponse)
def get_vocabulary(_: User = Depends(require_any_user)) -> GraphVocabularyResponse:
    """The accepted entity and relationship types.

    Served from the enums so the dashboard's dropdowns cannot drift from what
    the backend will actually accept.
    """
    return GraphVocabularyResponse(
        entity_types=[e.value for e in EntityType],
        relationship_types=[r.value for r in RelationshipType],
        conflict_candidate_types=sorted(
            r.value for r in RelationshipType.numeric_conflict_candidates()
        ),
    )


@router.get("/statistics", response_model=GraphStatisticsResponse)
def get_statistics(
    db: Session = Depends(get_db), _: User = Depends(require_any_user)
) -> GraphStatisticsResponse:
    """Counts measured from the database. Never estimated or seeded."""
    return GraphStatisticsResponse(**g.graph_statistics(db))


# --- entities -------------------------------------------------------------


@router.get("/entities", response_model=GraphEntityListResponse)
def list_entities(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    search: str | None = Query(default=None, max_length=300),
    entity_type: EntityType | None = Query(default=None),
    verification_status: VerificationStatus | None = Query(default=None),
    include_merged: bool = Query(
        default=False, description="Include entities folded into another node."
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> GraphEntityListResponse:
    entities, total = g.find_entities(
        db,
        query=search,
        entity_type=entity_type,
        verification_status=verification_status,
        include_merged=include_merged,
        limit=limit,
        offset=offset,
    )
    return GraphEntityListResponse(
        items=[_entity_read(db, e) for e in entities],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/entities", response_model=GraphEntityRead, status_code=status.HTTP_201_CREATED
)
def create_entity(
    payload: GraphEntityCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> GraphEntityRead:
    """Create an entity, or return the existing node for the same name.

    A duplicate name is not an error: the service returns the canonical node,
    which is the behaviour an extraction pipeline needs.
    """
    try:
        entity, created = g.upsert_entity(
            db,
            entity_type=payload.entity_type,
            name=payload.name,
            aliases=payload.aliases,
            scientific_name=payload.scientific_name,
            description=payload.description,
            subject_type=payload.subject_type,
            subject_id=payload.subject_id,
            attributes=payload.attributes,
            external_ids=payload.external_ids,
            created_method="manual",
            source_id=payload.source_id,
            actor=current_user,
        )
    except g.GraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="graph.entity_created" if created else "graph.entity_enriched",
        actor=current_user,
        entity_type="graph_entity",
        entity_id=entity.id,
        summary=f"{entity.entity_type.value}: {entity.name}",
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    db.refresh(entity)
    return _entity_read(db, entity)


@router.get("/entities/{entity_id}", response_model=GraphEntityRead)
def get_entity(
    entity_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> GraphEntityRead:
    return _entity_read(db, _load_entity(db, entity_id))


@router.get("/entities/{entity_id}/relationships", response_model=GraphRelationshipListResponse)
def list_entity_relationships(
    entity_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    include_retired: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> GraphRelationshipListResponse:
    entity = _load_entity(db, entity_id)
    conditions = [
        or_(
            GraphRelationship.subject_entity_id == entity.id,
            GraphRelationship.object_entity_id == entity.id,
        )
    ]
    if not include_retired:
        conditions.append(GraphRelationship.is_active.is_(True))

    total = (
        db.scalar(
            select(func.count()).select_from(GraphRelationship).where(and_(*conditions))
        )
        or 0
    )
    rows = db.scalars(
        select(GraphRelationship)
        .where(and_(*conditions))
        .order_by(GraphRelationship.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return GraphRelationshipListResponse(
        items=[_relationship_read(db, r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/entities/{entity_id}/graph", response_model=GraphTraversalResponse)
def traverse_from_entity(
    entity_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    depth: int = Query(default=2, ge=1, le=g.MAX_DEPTH),
    verified_only: bool = Query(
        default=False, description="Only edges a human has signed off."
    ),
    relationship_type: list[RelationshipType] | None = Query(default=None),
    max_nodes: int = Query(default=g.MAX_NEIGHBOURS, ge=5, le=g.MAX_NEIGHBOURS),
) -> GraphTraversalResponse:
    """Neighbourhood around an entity, for the explorer."""
    entity = _load_entity(db, entity_id)
    result = g.traverse(
        db,
        start=entity,
        depth=depth,
        relationship_types=relationship_type,
        verified_only=verified_only,
        max_nodes=max_nodes,
    )
    return GraphTraversalResponse.model_validate(result)


@router.get("/entities/{entity_id}/events", response_model=list[GraphEventRead])
def list_entity_events(
    entity_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[GraphEventRead]:
    entity = _load_entity(db, entity_id)
    rows = db.scalars(
        select(GraphEvent)
        .where(GraphEvent.target_type == "entity", GraphEvent.target_id == entity.id)
        .order_by(GraphEvent.created_at.desc())
        .limit(limit)
    ).all()
    return [GraphEventRead.model_validate(r) for r in rows]


@router.post("/entities/{entity_id}/merge", response_model=GraphEntityRead)
def merge_entity(
    entity_id: uuid.UUID,
    payload: GraphEntityMergeRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> GraphEntityRead:
    """Fold another entity into this one.

    The merged row is retained with a pointer to the survivor, so links held
    elsewhere still resolve.
    """
    keep = _load_entity(db, entity_id)
    merge = _load_entity(db, payload.merge_entity_id)
    try:
        g.merge_entities(
            db, keep=keep, merge=merge, actor=current_user, reason=payload.reason
        )
    except g.GraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="graph.entity_merge_requested",
        actor=current_user,
        entity_type="graph_entity",
        entity_id=keep.id,
        summary=payload.reason,
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    db.refresh(keep)
    return _entity_read(db, keep)


@router.post("/entities/{entity_id}/review", response_model=GraphEntityRead)
def review_entity(
    entity_id: uuid.UUID,
    payload: GraphReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> GraphEntityRead:
    """Record a human decision. The only route to a verified status."""
    entity = _load_entity(db, entity_id)
    g.review_entity(
        db,
        entity=entity,
        verified=payload.verified,
        reviewer=current_user,
        expert=payload.expert,
        notes=payload.notes,
    )
    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="graph.entity_reviewed",
        actor=current_user,
        entity_type="graph_entity",
        entity_id=entity.id,
        summary=f"{entity.name} -> {entity.verification_status.value}",
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    db.refresh(entity)
    return _entity_read(db, entity)


# --- relationships --------------------------------------------------------


@router.get("/relationships", response_model=GraphRelationshipListResponse)
def list_relationships(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    relationship_type: RelationshipType | None = Query(default=None),
    verification_status: VerificationStatus | None = Query(default=None),
    include_retired: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> GraphRelationshipListResponse:
    conditions = []
    if relationship_type is not None:
        conditions.append(GraphRelationship.relationship_type == relationship_type)
    if verification_status is not None:
        conditions.append(GraphRelationship.verification_status == verification_status)
    if not include_retired:
        conditions.append(GraphRelationship.is_active.is_(True))

    total = db.scalar(select(func.count()).select_from(GraphRelationship).where(*conditions)) or 0
    rows = db.scalars(
        select(GraphRelationship)
        .where(*conditions)
        .order_by(GraphRelationship.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return GraphRelationshipListResponse(
        items=[_relationship_read(db, r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/relationships",
    response_model=GraphRelationshipRead,
    status_code=status.HTTP_201_CREATED,
)
def create_relationship(
    payload: GraphRelationshipCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> GraphRelationshipRead:
    """Assert an edge.

    Provenance is mandatory and the referenced claim, evidence record or
    document must exist -- a dangling identifier would make the edge
    untraceable, which defeats the purpose of recording it.
    """
    subject = _load_entity(db, payload.subject_entity_id)
    object_ = _load_entity(db, payload.object_entity_id)

    if payload.claim_id is not None and db.get(KnowledgeClaim, payload.claim_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Referenced claim not found"
        )
    if payload.evidence_id is not None and db.get(EvidenceRecord, payload.evidence_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Referenced evidence not found"
        )
    if (
        payload.source_document_id is not None
        and db.get(SourceDocument, payload.source_document_id) is None
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Referenced document not found"
        )

    try:
        rel, created = g.add_relationship(
            db,
            subject=subject,
            relationship_type=payload.relationship_type,
            object_=object_,
            qualifiers=payload.qualifiers,
            attributes=payload.attributes,
            claim_id=payload.claim_id,
            evidence_id=payload.evidence_id,
            source_id=payload.source_id,
            source_document_id=payload.source_document_id,
            confidence=payload.confidence,
            created_method="manual",
            actor=current_user,
        )
    except g.GraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="graph.relationship_created" if created else "graph.relationship_exists",
        actor=current_user,
        entity_type="graph_relationship",
        entity_id=rel.id,
        summary=(
            f"{subject.name} --{rel.relationship_type.value}--> {object_.name}"
        ),
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    db.refresh(rel)
    return _relationship_read(db, rel)


@router.post("/relationships/{relationship_id}/retire", response_model=GraphRelationshipRead)
def retire_relationship(
    relationship_id: uuid.UUID,
    payload: GraphRetireRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> GraphRelationshipRead:
    """Retire an edge. It is kept, not deleted, with the reason recorded."""
    rel = _load_relationship(db, relationship_id)
    try:
        g.retire_relationship(
            db, relationship=rel, reason=payload.reason, actor=current_user
        )
    except g.GraphError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="graph.relationship_retired",
        actor=current_user,
        entity_type="graph_relationship",
        entity_id=rel.id,
        summary=payload.reason,
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    db.refresh(rel)
    return _relationship_read(db, rel)


@router.post("/relationships/{relationship_id}/review", response_model=GraphRelationshipRead)
def review_relationship(
    relationship_id: uuid.UUID,
    payload: GraphReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> GraphRelationshipRead:
    rel = _load_relationship(db, relationship_id)
    g.review_relationship(
        db,
        relationship=rel,
        verified=payload.verified,
        reviewer=current_user,
        expert=payload.expert,
        notes=payload.notes,
    )
    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="graph.relationship_reviewed",
        actor=current_user,
        entity_type="graph_relationship",
        entity_id=rel.id,
        summary=f"-> {rel.verification_status.value}",
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    db.refresh(rel)
    return _relationship_read(db, rel)


# --- conflicts ------------------------------------------------------------


@router.get("/conflicts", response_model=GraphConflictListResponse)
def list_conflicts(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    entity_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> GraphConflictListResponse:
    """Edges that genuinely contradict each other.

    Only edges sharing a subject, a type *and* the same qualifiers are
    reported. Differing region, season or growth stage means differently
    scoped knowledge, and both are kept. Nothing here is resolved
    automatically -- a person decides.
    """
    entity = _load_entity(db, entity_id) if entity_id is not None else None
    conflicts = g.detect_conflicts(db, entity=entity, limit=limit)
    return GraphConflictListResponse(
        items=[GraphConflictRead(**c.as_dict()) for c in conflicts],
        total=len(conflicts),
    )
