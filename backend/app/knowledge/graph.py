"""Knowledge graph service: entities, edges, traversal and conflicts.

Everything that writes to the graph goes through here, so normalisation and
provenance cannot be bypassed.

Three behaviours are deliberate:

* **Entities are deduplicated on a normalised name.** "Oryza sativa",
  "oryza  sativa" and "ORYZA SATIVA." are one node. Without this a graph
  accumulates near-duplicate nodes and traversal silently misses edges.
* **Merging never deletes.** The loser keeps its row with ``merged_into_id``
  set, so an external reference still resolves instead of 404-ing.
* **Contradictions are detected, not resolved.** Two edges that assert
  different values under the *same* qualifiers are flagged for review. Two
  that differ in region or season are both kept -- they are differently
  scoped, not in conflict. This mirrors the evidence module, because the
  graph and the claims are describing the same world.
"""
from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.database.models import (
    EntityType,
    GraphEntity,
    GraphEvent,
    GraphRelationship,
    RelationshipType,
    User,
    VerificationStatus,
)
from app.services import audit

#: Upper bound on traversal breadth, so a hub node cannot return the graph.
MAX_NEIGHBOURS = 200

#: Upper bound on traversal depth. Agricultural questions are answered within
#: two or three hops; beyond that the results stop being relevant.
MAX_DEPTH = 3

_SPACES = re.compile(r"\s+")

#: Unicode general categories dropped during normalisation: punctuation (P*)
#: and symbols (S*). Marks (M*) are deliberately kept -- a regex class like
#: ``[^\w\s-]`` looks right but strips Tamil vowel signs and the virama,
#: turning "நெல்" into "ந ல". Combining marks carry meaning, not decoration.
_DROPPED_CATEGORIES = ("P", "S")

#: Verification states a person has actually signed off.
HUMAN_VERIFIED: frozenset[VerificationStatus] = frozenset(
    {VerificationStatus.HUMAN_REVIEWED, VerificationStatus.EXPERT_VERIFIED}
)


class GraphError(ValueError):
    """Raised when a graph operation is not valid."""


@dataclass
class Neighbour:
    relationship_id: str
    relationship_type: str
    direction: str  # outgoing | incoming
    entity_id: str
    entity_type: str
    entity_name: str
    confidence: float | None
    verification_status: str
    qualifiers: dict = field(default_factory=dict)
    source_document_id: str | None = None
    claim_id: str | None = None


@dataclass
class ConflictPair:
    left_relationship_id: str
    right_relationship_id: str
    relationship_type: str
    subject_name: str
    reason: str
    left_value: object = None
    right_value: object = None
    shared_qualifiers: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "left_relationship_id": self.left_relationship_id,
            "right_relationship_id": self.right_relationship_id,
            "relationship_type": self.relationship_type,
            "subject_name": self.subject_name,
            "reason": self.reason,
            "left_value": self.left_value,
            "right_value": self.right_value,
            "shared_qualifiers": self.shared_qualifiers,
        }


def _now() -> datetime:
    return datetime.now(UTC)


def tidy_name(value: str) -> str:
    """The display form: original case and punctuation, tidy whitespace.

    Distinct from :func:`normalise_name`, which produces the dedupe key. A
    pasted name often carries doubled spaces, and storing "Oryza  sativa" as
    the label would show that to a reviewer for ever.
    """
    return _SPACES.sub(" ", (value or "").strip())


def normalise_name(value: str) -> str:
    """The dedupe key for an entity name.

    Unicode-normalised, lowercased, punctuation stripped, whitespace collapsed.
    Tamil and other Indic scripts survive this unchanged -- only punctuation
    and case are touched -- so a vernacular name normalises as predictably as
    a Latin one.
    """
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", value).strip().lower()
    text = "".join(
        " " if unicodedata.category(ch).startswith(_DROPPED_CATEGORIES) else ch
        for ch in text
    )
    return _SPACES.sub(" ", text).strip()


def _record(
    db: Session,
    *,
    target_type: str,
    target_id: uuid.UUID,
    action: str,
    actor: User | None = None,
    message: str | None = None,
    payload: dict | None = None,
) -> GraphEvent:
    event = GraphEvent(
        created_at=_now(),
        target_type=target_type,
        target_id=target_id,
        action=action,
        actor_id=actor.id if actor else None,
        actor_label=actor.email if actor else None,
        message=message,
        payload=payload or {},
    )
    db.add(event)
    db.flush()
    return event


# --- entities -------------------------------------------------------------


def upsert_entity(
    db: Session,
    *,
    entity_type: EntityType,
    name: str,
    aliases: list[str] | None = None,
    scientific_name: str | None = None,
    description: str | None = None,
    subject_type: str | None = None,
    subject_id: uuid.UUID | None = None,
    attributes: dict | None = None,
    external_ids: dict | None = None,
    created_method: str = "manual",
    source_id: uuid.UUID | None = None,
    actor: User | None = None,
) -> tuple[GraphEntity, bool]:
    """Create an entity, or return the existing one for this name.

    Returns ``(entity, created)``. Existing nodes are enriched rather than
    duplicated: new aliases, attributes and identifiers are merged in, but an
    existing human verification is never downgraded by an automated writer.
    """
    if not name or not name.strip():
        raise GraphError("An entity needs a name.")

    normalised = normalise_name(name)
    existing = db.scalar(
        select(GraphEntity).where(
            GraphEntity.entity_type == entity_type,
            GraphEntity.normalised_name == normalised,
        )
    )

    if existing is not None:
        # Follow a merge pointer so callers always land on the live node.
        while existing.merged_into_id is not None:
            successor = db.get(GraphEntity, existing.merged_into_id)
            if successor is None:
                break
            existing = successor

        changed: list[str] = []
        if aliases:
            merged = sorted(
                {*(existing.aliases or []), *aliases} - {tidy_name(name), existing.name}
            )
            if merged != (existing.aliases or []):
                existing.aliases = merged
                changed.append("aliases")
        if scientific_name and not existing.scientific_name:
            existing.scientific_name = scientific_name
            changed.append("scientific_name")
        if description and not existing.description:
            existing.description = description
            changed.append("description")
        if attributes:
            combined = {**(existing.attributes or {}), **attributes}
            if combined != (existing.attributes or {}):
                existing.attributes = combined
                changed.append("attributes")
        if external_ids:
            combined = {**(existing.external_ids or {}), **external_ids}
            if combined != (existing.external_ids or {}):
                existing.external_ids = combined
                changed.append("external_ids")
        if subject_id and not existing.subject_id:
            existing.subject_type = subject_type
            existing.subject_id = subject_id
            changed.append("subject")

        if changed:
            existing.revision += 1
            db.flush()
            _record(
                db,
                target_type="entity",
                target_id=existing.id,
                action="updated",
                actor=actor,
                message=f"Enriched from {created_method}: {', '.join(changed)}",
                payload={"changed": changed},
            )
        return existing, False

    entity = GraphEntity(
        entity_type=entity_type,
        name=tidy_name(name),
        normalised_name=normalised,
        aliases=sorted(set(aliases or [])),
        scientific_name=scientific_name,
        description=description,
        subject_type=subject_type,
        subject_id=subject_id,
        attributes=attributes or {},
        external_ids=external_ids or {},
        created_method=created_method,
        source_id=source_id,
        # Automated writers never create pre-verified nodes.
        verification_status=(
            VerificationStatus.MACHINE_EXTRACTED
            if created_method in {"ai", "rules", "import"}
            else VerificationStatus.UNVERIFIED
        ),
    )
    db.add(entity)
    db.flush()
    _record(
        db,
        target_type="entity",
        target_id=entity.id,
        action="created",
        actor=actor,
        message=f"{entity_type.value} '{entity.name}' created via {created_method}.",
    )
    return entity, True


def find_entities(
    db: Session,
    *,
    query: str | None = None,
    entity_type: EntityType | None = None,
    verification_status: VerificationStatus | None = None,
    include_merged: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[GraphEntity], int]:
    """Search entities by name, alias or scientific name."""
    # Kept separate from the text match so the alias pass below can reuse the
    # filters without having to inspect SQL expressions to tell them apart.
    base = []
    if entity_type is not None:
        base.append(GraphEntity.entity_type == entity_type)
    if verification_status is not None:
        base.append(GraphEntity.verification_status == verification_status)
    if not include_merged:
        base.append(GraphEntity.merged_into_id.is_(None))
        base.append(GraphEntity.is_active.is_(True))

    needle = normalise_name(query) if query and query.strip() else None
    conditions = list(base)
    if needle:
        raw = f"%{query.strip().lower()}%"
        conditions.append(
            or_(
                GraphEntity.normalised_name.like(f"%{needle}%"),
                func.lower(GraphEntity.name).like(raw),
                func.lower(func.coalesce(GraphEntity.scientific_name, "")).like(raw),
            )
        )

    total = db.scalar(select(func.count()).select_from(GraphEntity).where(*conditions)) or 0
    rows = db.scalars(
        select(GraphEntity)
        .where(*conditions)
        .order_by(GraphEntity.entity_type, GraphEntity.name)
        .limit(limit)
        .offset(offset)
    ).all()

    # An alias lives in a JSON array, which cannot be matched portably across
    # PostgreSQL and SQLite, so alias hits are resolved here and folded in.
    if needle:
        known = {r.id for r in rows}
        extra = [
            candidate
            for candidate in db.scalars(select(GraphEntity).where(*base))
            if candidate.id not in known
            and any(needle in normalise_name(a) for a in (candidate.aliases or []))
        ]
        if extra:
            rows = list(rows) + extra[: max(0, limit - len(rows))]
            total += len(extra)

    return list(rows), total


def merge_entities(
    db: Session,
    *,
    keep: GraphEntity,
    merge: GraphEntity,
    actor: User | None = None,
    reason: str | None = None,
) -> GraphEntity:
    """Fold one entity into another, moving its edges across.

    The merged row is retained with ``merged_into_id`` set, so any external
    reference to the old id still resolves to the surviving node.
    """
    if keep.id == merge.id:
        raise GraphError("An entity cannot be merged into itself.")
    if keep.entity_type is not merge.entity_type:
        raise GraphError(
            f"Refusing to merge a {merge.entity_type.value} into a "
            f"{keep.entity_type.value}; they are different kinds of thing."
        )
    if merge.merged_into_id is not None:
        raise GraphError("That entity has already been merged.")

    moved = 0
    for rel in db.scalars(
        select(GraphRelationship).where(
            or_(
                GraphRelationship.subject_entity_id == merge.id,
                GraphRelationship.object_entity_id == merge.id,
            )
        )
    ):
        if rel.subject_entity_id == merge.id:
            rel.subject_entity_id = keep.id
        if rel.object_entity_id == merge.id:
            rel.object_entity_id = keep.id
        # A merge can create a self-loop; retire it rather than keep nonsense.
        if rel.subject_entity_id == rel.object_entity_id:
            rel.is_active = False
            rel.retired_reason = "Became a self-reference after an entity merge."
        moved += 1

    keep.aliases = sorted(
        {*(keep.aliases or []), *(merge.aliases or []), merge.name} - {keep.name}
    )
    keep.attributes = {**(merge.attributes or {}), **(keep.attributes or {})}
    keep.external_ids = {**(merge.external_ids or {}), **(keep.external_ids or {})}
    keep.revision += 1

    merge.merged_into_id = keep.id
    merge.is_active = False
    db.flush()

    _record(
        db,
        target_type="entity",
        target_id=merge.id,
        action="merged",
        actor=actor,
        message=reason or f"Merged into '{keep.name}'.",
        payload={"kept": str(keep.id), "relationships_moved": moved},
    )
    audit.record(
        db,
        action="graph.entities_merged",
        actor=actor,
        actor_default=audit.system_actor("graph"),
        entity_type="graph_entity",
        entity_id=keep.id,
        summary=f"Merged '{merge.name}' into '{keep.name}' ({moved} edge(s) moved)",
    )
    return keep


def review_entity(
    db: Session, *, entity: GraphEntity, verified: bool, reviewer: User,
    expert: bool = False, notes: str | None = None,
) -> GraphEntity:
    """Record a human decision on an entity."""
    entity.verification_status = (
        (VerificationStatus.EXPERT_VERIFIED if expert else VerificationStatus.HUMAN_REVIEWED)
        if verified
        else VerificationStatus.DISPUTED
    )
    entity.reviewed_by_id = reviewer.id
    entity.reviewed_at = _now()
    db.flush()
    _record(
        db,
        target_type="entity",
        target_id=entity.id,
        action="verified" if verified else "disputed",
        actor=reviewer,
        message=notes,
    )
    return entity


# --- relationships --------------------------------------------------------


def add_relationship(
    db: Session,
    *,
    subject: GraphEntity,
    relationship_type: RelationshipType,
    object_: GraphEntity,
    qualifiers: dict | None = None,
    attributes: dict | None = None,
    claim_id: uuid.UUID | None = None,
    evidence_id: uuid.UUID | None = None,
    source_id: uuid.UUID | None = None,
    source_document_id: uuid.UUID | None = None,
    confidence: float | None = None,
    created_method: str = "manual",
    actor: User | None = None,
) -> tuple[GraphRelationship, bool]:
    """Assert an edge. Returns ``(relationship, created)``.

    An edge needs provenance: a claim, an evidence record or a source
    document. An unattributed assertion is refused, because the whole point of
    the graph is that a farmer-facing answer can be traced back.
    """
    if subject.id == object_.id:
        raise GraphError("An entity cannot be related to itself.")
    if claim_id is None and evidence_id is None and source_document_id is None:
        raise GraphError(
            "A relationship needs provenance: supply a claim, an evidence "
            "record or a source document."
        )

    existing = db.scalar(
        select(GraphRelationship).where(
            GraphRelationship.subject_entity_id == subject.id,
            GraphRelationship.relationship_type == relationship_type,
            GraphRelationship.object_entity_id == object_.id,
            GraphRelationship.source_document_id == source_document_id,
        )
    )
    if existing is not None:
        if not existing.is_active:
            existing.is_active = True
            existing.retired_reason = None
            db.flush()
            _record(
                db,
                target_type="relationship",
                target_id=existing.id,
                action="reinstated",
                actor=actor,
            )
        return existing, False

    rel = GraphRelationship(
        subject_entity_id=subject.id,
        relationship_type=relationship_type,
        object_entity_id=object_.id,
        qualifiers=qualifiers or {},
        attributes=attributes or {},
        claim_id=claim_id,
        evidence_id=evidence_id,
        source_id=source_id,
        source_document_id=source_document_id,
        confidence=confidence,
        created_method=created_method,
        verification_status=(
            VerificationStatus.MACHINE_EXTRACTED
            if created_method in {"ai", "rules", "import"}
            else VerificationStatus.UNVERIFIED
        ),
    )
    db.add(rel)
    db.flush()
    _record(
        db,
        target_type="relationship",
        target_id=rel.id,
        action="created",
        actor=actor,
        message=(
            f"{subject.name} --{relationship_type.value}--> {object_.name} "
            f"({created_method})"
        ),
    )
    return rel, True


def retire_relationship(
    db: Session, *, relationship: GraphRelationship, reason: str, actor: User | None = None
) -> GraphRelationship:
    """Retire an edge without destroying it."""
    if not reason or not reason.strip():
        raise GraphError("Retiring a relationship requires a reason.")
    if not relationship.is_active:
        raise GraphError("That relationship is already retired.")
    relationship.is_active = False
    relationship.retired_reason = reason.strip()
    db.flush()
    _record(
        db,
        target_type="relationship",
        target_id=relationship.id,
        action="retired",
        actor=actor,
        message=reason.strip(),
    )
    return relationship


def review_relationship(
    db: Session, *, relationship: GraphRelationship, verified: bool, reviewer: User,
    expert: bool = False, notes: str | None = None,
) -> GraphRelationship:
    relationship.verification_status = (
        (VerificationStatus.EXPERT_VERIFIED if expert else VerificationStatus.HUMAN_REVIEWED)
        if verified
        else VerificationStatus.DISPUTED
    )
    relationship.reviewed_by_id = reviewer.id
    relationship.reviewed_at = _now()
    relationship.review_notes = notes
    db.flush()
    _record(
        db,
        target_type="relationship",
        target_id=relationship.id,
        action="verified" if verified else "disputed",
        actor=reviewer,
        message=notes,
    )
    return relationship


# --- traversal ------------------------------------------------------------


def neighbours(
    db: Session,
    *,
    entity: GraphEntity,
    relationship_types: list[RelationshipType] | None = None,
    verified_only: bool = False,
    limit: int = MAX_NEIGHBOURS,
) -> list[Neighbour]:
    """Direct neighbours, in both directions."""
    conditions = [
        GraphRelationship.is_active.is_(True),
        or_(
            GraphRelationship.subject_entity_id == entity.id,
            GraphRelationship.object_entity_id == entity.id,
        ),
    ]
    if relationship_types:
        conditions.append(GraphRelationship.relationship_type.in_(relationship_types))
    if verified_only:
        conditions.append(GraphRelationship.verification_status.in_(list(HUMAN_VERIFIED)))

    rows = db.scalars(
        select(GraphRelationship).where(and_(*conditions)).limit(limit)
    ).all()

    out: list[Neighbour] = []
    for rel in rows:
        outgoing = rel.subject_entity_id == entity.id
        other_id = rel.object_entity_id if outgoing else rel.subject_entity_id
        other = db.get(GraphEntity, other_id)
        if other is None:
            continue
        out.append(
            Neighbour(
                relationship_id=str(rel.id),
                relationship_type=rel.relationship_type.value,
                direction="outgoing" if outgoing else "incoming",
                entity_id=str(other.id),
                entity_type=other.entity_type.value,
                entity_name=other.name,
                confidence=rel.confidence,
                verification_status=rel.verification_status.value,
                qualifiers=rel.qualifiers or {},
                source_document_id=(
                    str(rel.source_document_id) if rel.source_document_id else None
                ),
                claim_id=str(rel.claim_id) if rel.claim_id else None,
            )
        )
    return out


def traverse(
    db: Session,
    *,
    start: GraphEntity,
    depth: int = 2,
    relationship_types: list[RelationshipType] | None = None,
    verified_only: bool = False,
    max_nodes: int = MAX_NEIGHBOURS,
) -> dict:
    """Breadth-first traversal out to ``depth`` hops.

    Bounded on both depth and node count: a well-connected crop would
    otherwise pull back most of the graph and time the request out.
    """
    depth = max(1, min(int(depth), MAX_DEPTH))
    seen: dict[str, dict] = {
        str(start.id): {
            "id": str(start.id),
            "entity_type": start.entity_type.value,
            "name": start.name,
            "depth": 0,
            "verification_status": start.verification_status.value,
        }
    }
    edges: list[dict] = []
    frontier = [start]

    for level in range(1, depth + 1):
        next_frontier: list[GraphEntity] = []
        for node in frontier:
            if len(seen) >= max_nodes:
                break
            for n in neighbours(
                db,
                entity=node,
                relationship_types=relationship_types,
                verified_only=verified_only,
            ):
                edges.append(
                    {
                        "id": n.relationship_id,
                        "from": str(node.id) if n.direction == "outgoing" else n.entity_id,
                        "to": n.entity_id if n.direction == "outgoing" else str(node.id),
                        "relationship_type": n.relationship_type,
                        "verification_status": n.verification_status,
                        "confidence": n.confidence,
                        "qualifiers": n.qualifiers,
                    }
                )
                if n.entity_id not in seen and len(seen) < max_nodes:
                    seen[n.entity_id] = {
                        "id": n.entity_id,
                        "entity_type": n.entity_type,
                        "name": n.entity_name,
                        "depth": level,
                        "verification_status": n.verification_status,
                    }
                    candidate = db.get(GraphEntity, uuid.UUID(n.entity_id))
                    if candidate is not None:
                        next_frontier.append(candidate)
        frontier = next_frontier
        if not frontier:
            break

    # De-duplicate edges that both endpoints contributed.
    unique = {e["id"]: e for e in edges}
    return {
        "root_id": str(start.id),
        "nodes": list(seen.values()),
        "edges": list(unique.values()),
        "truncated": len(seen) >= max_nodes,
        "depth": depth,
    }


# --- conflicts ------------------------------------------------------------


def detect_conflicts(
    db: Session, *, entity: GraphEntity | None = None, limit: int = 100
) -> list[ConflictPair]:
    """Find edges that genuinely contradict each other.

    Two edges conflict only when they share a subject, a relationship type and
    the same qualifiers but assert different values. Differing qualifiers --
    a different region, season or growth stage -- make them differently scoped
    knowledge, which is kept rather than flagged. Silently preferring one
    would be the single most damaging thing this module could do.
    """
    conditions = [
        GraphRelationship.is_active.is_(True),
        GraphRelationship.relationship_type.in_(
            list(RelationshipType.numeric_conflict_candidates())
        ),
    ]
    if entity is not None:
        conditions.append(GraphRelationship.subject_entity_id == entity.id)

    rows = db.scalars(select(GraphRelationship).where(and_(*conditions))).all()

    grouped: dict[tuple, list[GraphRelationship]] = {}
    for rel in rows:
        key = (
            rel.subject_entity_id,
            rel.relationship_type,
            tuple(sorted((rel.qualifiers or {}).items(), key=lambda kv: kv[0])),
        )
        grouped.setdefault(key, []).append(rel)

    conflicts: list[ConflictPair] = []
    for (subject_id, rel_type, qualifiers), group in grouped.items():
        if len(group) < 2:
            continue
        subject = db.get(GraphEntity, subject_id)
        subject_name = subject.name if subject else str(subject_id)

        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                left, right = group[i], group[j]
                left_value = (left.attributes or {}).get("value")
                right_value = (right.attributes or {}).get("value")

                if left.object_entity_id != right.object_entity_id:
                    reason = (
                        "Same subject, relationship and conditions, but different "
                        "objects. Both sources cannot be describing the same "
                        "requirement."
                    )
                elif (
                    left_value is not None
                    and right_value is not None
                    and left_value != right_value
                ):
                    reason = (
                        f"Both sources state a value under identical conditions, "
                        f"but disagree: {left_value!r} vs {right_value!r}."
                    )
                else:
                    continue

                conflicts.append(
                    ConflictPair(
                        left_relationship_id=str(left.id),
                        right_relationship_id=str(right.id),
                        relationship_type=rel_type.value,
                        subject_name=subject_name,
                        reason=reason,
                        left_value=left_value,
                        right_value=right_value,
                        shared_qualifiers=dict(qualifiers),
                    )
                )
                if len(conflicts) >= limit:
                    return conflicts
    return conflicts


# --- statistics -----------------------------------------------------------


def graph_statistics(db: Session) -> dict:
    """Real counts for the explorer. Never estimates."""
    by_entity_type = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): row[1]
        for row in db.execute(
            select(GraphEntity.entity_type, func.count())
            .where(GraphEntity.merged_into_id.is_(None))
            .group_by(GraphEntity.entity_type)
        ).all()
    }
    by_rel_type = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): row[1]
        for row in db.execute(
            select(GraphRelationship.relationship_type, func.count())
            .where(GraphRelationship.is_active.is_(True))
            .group_by(GraphRelationship.relationship_type)
        ).all()
    }
    by_verification = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): row[1]
        for row in db.execute(
            select(GraphEntity.verification_status, func.count())
            .where(GraphEntity.merged_into_id.is_(None))
            .group_by(GraphEntity.verification_status)
        ).all()
    }

    entities = (
        db.scalar(
            select(func.count())
            .select_from(GraphEntity)
            .where(GraphEntity.merged_into_id.is_(None))
        )
        or 0
    )
    relationships = (
        db.scalar(
            select(func.count())
            .select_from(GraphRelationship)
            .where(GraphRelationship.is_active.is_(True))
        )
        or 0
    )
    # An edge with no provenance should be impossible; counted so a regression
    # is visible rather than silent.
    unattributed = (
        db.scalar(
            select(func.count())
            .select_from(GraphRelationship)
            .where(
                GraphRelationship.is_active.is_(True),
                GraphRelationship.claim_id.is_(None),
                GraphRelationship.evidence_id.is_(None),
                GraphRelationship.source_document_id.is_(None),
            )
        )
        or 0
    )
    return {
        "entities": entities,
        "relationships": relationships,
        "merged_entities": db.scalar(
            select(func.count())
            .select_from(GraphEntity)
            .where(GraphEntity.merged_into_id.is_not(None))
        )
        or 0,
        "retired_relationships": db.scalar(
            select(func.count())
            .select_from(GraphRelationship)
            .where(GraphRelationship.is_active.is_(False))
        )
        or 0,
        "by_entity_type": dict(sorted(by_entity_type.items(), key=lambda kv: -kv[1])),
        "by_relationship_type": dict(sorted(by_rel_type.items(), key=lambda kv: -kv[1])),
        "by_verification_status": by_verification,
        "awaiting_review": sum(
            by_verification.get(s, 0) for s in ("unverified", "machine_extracted")
        ),
        "unattributed_relationships": unattributed,
    }
