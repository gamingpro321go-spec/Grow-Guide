"""Document intelligence: turning stored text into reviewable candidates.

Two extractors, used together rather than as alternatives:

* A **deterministic** pass over the document's sections, matching agricultural
  vocabulary and numeric patterns. It needs no model, so it works in
  production, and the same document always yields the same candidates -- which
  is what makes a review queue meaningful.
* An optional **model** pass that proposes relationships the vocabulary pass
  cannot see, when a local model is reachable.

Everything either pass produces is a *candidate*. Entities and relationships
are written with ``created_method="ai"``, which the graph service maps to
``machine_extracted``; nothing reaches a verified state without a person
recording that decision. Values are copied verbatim -- never converted,
rounded or normalised -- because a rounded dose is a wrong dose.

Extraction also refuses to run at all on a source without recorded
``extract_content`` permission. Having text in the database is not permission
to derive from it.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.providers import AiProviderError, AiUnavailable, build_provider
from app.collectors.permissions import Capability, granted_capabilities
from app.database.models import (
    DocumentSection,
    EntityType,
    GraphEntity,
    KnowledgeSource,
    RelationshipType,
    SourceDocument,
    User,
)
from app.knowledge import graph as g

#: Vocabulary the deterministic pass recognises. Intentionally small and
#: explicit: a curated list that is right is worth more than a large one that
#: mislabels, because every false candidate costs a reviewer time.
VOCABULARY: dict[EntityType, tuple[str, ...]] = {
    EntityType.NUTRIENT: (
        "nitrogen", "phosphorus", "potassium", "potash", "calcium", "magnesium",
        "sulphur", "sulfur", "zinc", "boron", "iron", "manganese", "molybdenum",
    ),
    EntityType.SOIL_TYPE: (
        "clay loam", "sandy loam", "red loam", "black soil", "alluvial soil",
        "laterite soil", "sandy soil", "clay soil", "loamy soil",
    ),
    EntityType.GROWTH_STAGE: (
        "germination", "seedling", "tillering", "panicle initiation", "flowering",
        "grain filling", "maturity", "vegetative stage", "transplanting",
    ),
    EntityType.IRRIGATION_METHOD: (
        "drip irrigation", "sprinkler irrigation", "furrow irrigation",
        "flood irrigation", "basin irrigation",
    ),
}

#: A quantity with its unit, captured exactly as written.
_QUANTITY = re.compile(
    r"(\d+(?:[.,]\d+)?(?:\s*(?:-|–|to)\s*\d+(?:[.,]\d+)?)?)\s*"  # noqa: RUF001 - sources write ranges with an en dash
    r"(kg\s*/\s*ha|kg/ha|kg per ha|g\s*/\s*l|g/l|ml\s*/\s*l|ml/l|t\s*/\s*ha|t/ha|"
    r"kg|g|ml|l|cm|mm|m|%|ppm)\b",
    flags=re.IGNORECASE,
)

#: Nutrient requirement phrasing, e.g. "apply 120 kg/ha of nitrogen".
_REQUIREMENT_WINDOW = 120


@dataclass
class Candidate:
    """One proposed graph fact, not yet written."""

    kind: str  # entity | relationship
    entity_type: str | None = None
    name: str | None = None
    subject: str | None = None
    relationship_type: str | None = None
    object: str | None = None
    value: str | None = None
    qualifiers: dict = field(default_factory=dict)
    section_id: str | None = None
    evidence_text: str | None = None
    method: str = "rules"
    confidence: float | None = None

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "entity_type": self.entity_type,
            "name": self.name,
            "subject": self.subject,
            "relationship_type": self.relationship_type,
            "object": self.object,
            "value": self.value,
            "qualifiers": self.qualifiers,
            "section_id": self.section_id,
            "evidence_text": self.evidence_text,
            "method": self.method,
            "confidence": self.confidence,
        }


@dataclass
class ExtractionResult:
    document_id: str
    sections_examined: int
    candidates: list[Candidate] = field(default_factory=list)
    model: str | None = None
    provider: str | None = None
    model_used: bool = False
    degraded_reason: str | None = None
    written_entities: int = 0
    written_relationships: int = 0

    def as_dict(self) -> dict:
        return {
            "document_id": self.document_id,
            "sections_examined": self.sections_examined,
            "candidates": [c.as_dict() for c in self.candidates],
            "candidate_count": len(self.candidates),
            "model": self.model,
            "provider": self.provider,
            "model_used": self.model_used,
            "degraded_reason": self.degraded_reason,
            "written_entities": self.written_entities,
            "written_relationships": self.written_relationships,
            "verification_notice": (
                "Every candidate is machine-extracted and unverified. None of it "
                "is approved agricultural knowledge until a reviewer says so."
            ),
        }


class ExtractionNotPermitted(PermissionError):
    """The source has not recorded permission to derive from its content."""


def _require_extraction_permission(db: Session, document: SourceDocument) -> KnowledgeSource:
    source = db.get(KnowledgeSource, document.source_id)
    if source is None:
        raise ExtractionNotPermitted("The document's source no longer exists.")
    from app.core.config import settings
    from app.database.models.enums import PermissionStatus

    if source.permission_status in (PermissionStatus.RESTRICTED, PermissionStatus.REJECTED):
        raise ExtractionNotPermitted(
            f"{source.name!r} is explicitly restricted or rejected."
        )
    if not settings.open_extraction_mode and Capability.EXTRACT_CONTENT not in granted_capabilities(
        source.permission_status
    ):
        raise ExtractionNotPermitted(
            f"{source.name!r} has permission status "
            f"{source.permission_status.value!r}, which does not grant "
            "extract_content. Record a permission with a legal basis first."
        )
    return source


def _subject_for(document: SourceDocument, section: DocumentSection) -> str | None:
    """Best available subject for a requirement found in this section.

    The document title is used rather than a guess: for an extension page
    titled "Paddy Cultivation" every requirement on it is about paddy. When
    there is no title there is no subject, and the candidate is emitted as a
    bare observation for a reviewer to attach.
    """
    for haystack in (section.section_path, document.title):
        if not haystack:
            continue
        cleaned = re.split(r"[-–—:|]", haystack)[0].strip()  # noqa: RUF001 - en/em dashes are real title separators
        if 2 < len(cleaned) <= 80:
            return cleaned
    return None


def extract_with_rules(
    db: Session, *, document: SourceDocument, limit: int = 300
) -> list[Candidate]:
    """Deterministic vocabulary and quantity extraction."""
    sections = db.scalars(
        select(DocumentSection)
        .where(DocumentSection.document_id == document.id)
        .order_by(DocumentSection.ordinal)
        .limit(limit)
    ).all()

    candidates: list[Candidate] = []
    seen: set[tuple] = set()

    for section in sections:
        text = section.text or ""
        lowered = text.lower()

        for entity_type, words in VOCABULARY.items():
            for word in words:
                position = lowered.find(word)
                if position == -1:
                    continue
                key = ("entity", entity_type.value, word)
                if key not in seen:
                    seen.add(key)
                    candidates.append(
                        Candidate(
                            kind="entity",
                            entity_type=entity_type.value,
                            name=word,
                            section_id=str(section.id),
                            evidence_text=text[
                                max(0, position - 60) : position + len(word) + 60
                            ].strip(),
                        )
                    )

                # A nutrient named near a quantity is a requirement worth
                # proposing. The value is copied exactly as the source wrote it.
                if entity_type is not EntityType.NUTRIENT:
                    continue
                window = text[
                    max(0, position - _REQUIREMENT_WINDOW) : position
                    + len(word)
                    + _REQUIREMENT_WINDOW
                ]
                match = _QUANTITY.search(window)
                subject = _subject_for(document, section)
                if match is None or subject is None:
                    continue
                value = f"{match.group(1)} {match.group(2)}".strip()
                key = ("rel", subject.lower(), word, value.lower())
                if key in seen:
                    continue
                seen.add(key)
                candidates.append(
                    Candidate(
                        kind="relationship",
                        subject=subject,
                        relationship_type=RelationshipType.REQUIRES_NUTRIENT.value,
                        object=word,
                        value=value,
                        section_id=str(section.id),
                        evidence_text=window.strip(),
                    )
                )

    return candidates


MODEL_INSTRUCTION = (
    "Extract agricultural facts from the passage as JSON. Reply with a JSON "
    "array and nothing else. Each item must be:\n"
    '{"subject": "...", "relationship": "...", "object": "...", '
    '"value": "...", "region": "...", "season": "..."}\n'
    "Rules:\n"
    "1. Only facts stated in the passage. Invent nothing.\n"
    "2. Copy every quantity and unit exactly as written. Do not convert or "
    "round.\n"
    '3. "relationship" must be one of: {allowed}\n'
    '4. Leave a field as "" when the passage does not state it.\n'
    "5. If the passage states no such fact, reply with []"
)

#: The relationship types the model may propose. A closed list keeps its
#: output inside the graph's vocabulary instead of inventing edge types.
MODEL_RELATIONSHIPS = (
    RelationshipType.REQUIRES_NUTRIENT,
    RelationshipType.GROWS_IN_SOIL,
    RelationshipType.AFFECTED_BY_PEST,
    RelationshipType.AFFECTED_BY_DISEASE,
    RelationshipType.TREATMENT_ADDRESSES,
)


def _parse_model_candidates(raw: str, section_id: str) -> list[Candidate]:
    """Parse the model's JSON, discarding anything outside the vocabulary.

    A small local model will occasionally wrap JSON in prose or invent a
    relationship name. Both are handled by discarding, never by guessing at
    what was meant.
    """
    match = re.search(r"\[.*\]", raw, flags=re.DOTALL)
    if match is None:
        return []
    try:
        items = json.loads(match.group(0))
    except (ValueError, TypeError):
        return []
    if not isinstance(items, list):
        return []

    allowed = {r.value for r in MODEL_RELATIONSHIPS}
    out: list[Candidate] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        relationship = str(item.get("relationship", "")).strip().lower()
        subject = str(item.get("subject", "")).strip()
        object_ = str(item.get("object", "")).strip()
        if relationship not in allowed or not subject or not object_:
            continue
        qualifiers = {
            key: str(item.get(key, "")).strip()
            for key in ("region", "season")
            if str(item.get(key, "")).strip()
        }
        out.append(
            Candidate(
                kind="relationship",
                subject=subject,
                relationship_type=relationship,
                object=object_,
                value=str(item.get("value", "")).strip() or None,
                qualifiers=qualifiers,
                section_id=section_id,
                method="ai",
            )
        )
    return out


def extract_document(
    db: Session,
    *,
    document: SourceDocument,
    use_model: bool = True,
    max_model_sections: int = 5,
) -> ExtractionResult:
    """Run both extraction passes over a document.

    Nothing is written to the graph here -- this produces candidates for
    review. :func:`write_candidates` is the separate, explicit step.
    """
    _require_extraction_permission(db, document)

    sections = db.scalars(
        select(DocumentSection)
        .where(DocumentSection.document_id == document.id)
        .order_by(DocumentSection.ordinal)
    ).all()

    result = ExtractionResult(
        document_id=str(document.id), sections_examined=len(sections)
    )
    result.candidates = extract_with_rules(db, document=document)

    if not use_model:
        result.degraded_reason = "Model extraction was not requested."
        return result

    provider = build_provider()
    # Plain substitution, not str.format: the template contains JSON braces,
    # and format() reads those as fields.
    instruction = MODEL_INSTRUCTION.replace(
        "__ALLOWED__", ", ".join(r.value for r in MODEL_RELATIONSHIPS)
    )
    # Only the substantial prose sections are worth a model round trip; a
    # heading has nothing to extract and a small local model is slow.
    prose = [
        s
        for s in sections
        if s.kind in {"paragraph", "list_item"} and len(s.text or "") > 120
    ]

    for section in prose[:max_model_sections]:
        try:
            completion = provider.complete(
                prompt=f"Passage:\n{section.text}", system=instruction
            )
        except (AiUnavailable, AiProviderError) as exc:
            result.degraded_reason = (
                f"{exc} Deterministic extraction still ran, so the vocabulary "
                "and quantity candidates below are complete."
            )
            return result
        result.model_used = True
        result.model = completion.model
        result.provider = completion.provider
        result.candidates.extend(
            _parse_model_candidates(completion.text, str(section.id))
        )

    if not prose:
        result.degraded_reason = (
            "No prose section was long enough to be worth a model pass."
        )
    return result


def write_candidates(
    db: Session,
    *,
    document: SourceDocument,
    candidates: list[Candidate],
    actor: User | None = None,
) -> tuple[int, int]:
    """Write candidates into the graph as machine-extracted facts.

    Returns ``(entities_written, relationships_written)``. Every row lands
    unverified with this document as its provenance, so a reviewer can trace
    each one back to the text it came from.
    """
    _require_extraction_permission(db, document)

    entities_written = 0
    relationships_written = 0
    resolved: dict[tuple[str, str], object] = {}

    def resolve(name: str, entity_type: EntityType):
        key = (entity_type.value, g.normalise_name(name))
        if key in resolved:
            return resolved[key]
        entity, _ = g.upsert_entity(
            db,
            entity_type=entity_type,
            name=name,
            created_method="ai",
            source_id=document.source_id,
            actor=actor,
        )
        resolved[key] = entity
        return entity

    for candidate in candidates:
        if candidate.kind == "entity" and candidate.name and candidate.entity_type:
            before = db.scalar(
                select(GraphEntity.id).where(
                    GraphEntity.entity_type == EntityType(candidate.entity_type),
                    GraphEntity.normalised_name == g.normalise_name(candidate.name),
                )
            )
            resolve(candidate.name, EntityType(candidate.entity_type))
            if before is None:
                entities_written += 1
            continue

        if candidate.kind != "relationship":
            continue
        if not (candidate.subject and candidate.object and candidate.relationship_type):
            continue
        try:
            relationship_type = RelationshipType(candidate.relationship_type)
        except ValueError:
            continue

        subject = resolve(candidate.subject, EntityType.CROP)
        object_type = _object_type_for(relationship_type)
        object_ = resolve(candidate.object, object_type)
        if subject.id == object_.id:
            continue

        qualifiers = {k: v for k, v in (candidate.qualifiers or {}).items() if v}
        _, created = g.add_relationship(
            db,
            subject=subject,
            relationship_type=relationship_type,
            object_=object_,
            qualifiers=qualifiers,
            # The value is stored exactly as the source wrote it. Nothing is
            # converted, so "120 kg/ha" stays "120 kg/ha".
            attributes={"value": candidate.value} if candidate.value else {},
            source_document_id=document.id,
            source_id=document.source_id,
            confidence=candidate.confidence,
            created_method="ai" if candidate.method == "ai" else "rules",
            actor=actor,
        )
        if created:
            relationships_written += 1

    return entities_written, relationships_written


def _object_type_for(relationship_type: RelationshipType) -> EntityType:
    return {
        RelationshipType.REQUIRES_NUTRIENT: EntityType.NUTRIENT,
        RelationshipType.GROWS_IN_SOIL: EntityType.SOIL_TYPE,
        RelationshipType.AFFECTED_BY_PEST: EntityType.PEST,
        RelationshipType.AFFECTED_BY_DISEASE: EntityType.DISEASE,
        RelationshipType.TREATMENT_ADDRESSES: EntityType.PEST,
    }.get(relationship_type, EntityType.OTHER)


__all__ = [
    "Candidate",
    "ExtractionNotPermitted",
    "ExtractionResult",
    "extract_document",
    "extract_with_rules",
    "write_candidates",
]
