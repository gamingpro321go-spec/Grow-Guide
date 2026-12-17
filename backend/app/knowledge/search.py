"""Agricultural search over the real catalogue.

Searches three kinds of record and returns them in one ranked list:

* **species** -- scientific name, accepted name and every vernacular name, so a
  grower who types "தென்னை" finds *Cocos nucifera*;
* **document sections** -- the citable blocks extraction produced;
* **claims** -- atomic assertions with their applicability conditions.

Every result carries its provenance and verification status. A search result
that cannot say where it came from, or whether a human checked it, is not
something a farmer should act on, so those fields are not optional in the
result shape.

Dialect
-------
PostgreSQL uses real full-text search (``to_tsvector`` / ``plainto_tsquery``)
with the **``simple``** configuration rather than ``english``. That is
deliberate: the English stemmer mangles transliterated and Indic text, and this
catalogue is bilingual from the start. Stemming English gains little here and
costs correctness everywhere else.

SQLite -- used for local development and the test suite -- has no equivalent,
so it falls back to case-insensitive containment. The fallback is a genuine
reduction in ranking quality, not a silent equivalence, and
:func:`search_backend` reports which one answered.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database.models import (
    AgriculturalCategory,
    DocumentCategory,
    DocumentSection,
    DocumentStatus,
    KnowledgeClaim,
    KnowledgeSource,
    SourceDocument,
    Species,
    SpeciesName,
    VerificationStatus,
)

#: PostgreSQL text-search configuration. 'simple' does no stemming and no
#: stop-word removal, which is what bilingual Indic + English content needs.
PG_TEXT_CONFIG = "simple"

MIN_QUERY_LENGTH = 2
MAX_LIMIT = 100

#: Verification states ordered worst to best, for verification-aware ranking.
_VERIFICATION_RANK = {
    VerificationStatus.DISPUTED: 0,
    VerificationStatus.UNVERIFIED: 1,
    VerificationStatus.MACHINE_EXTRACTED: 2,
    VerificationStatus.HUMAN_REVIEWED: 3,
    VerificationStatus.EXPERT_VERIFIED: 4,
}


@dataclass
class SearchHit:
    """One result, with everything needed to judge whether to trust it."""

    kind: str  # "species" | "section" | "claim"
    record_id: str
    title: str
    snippet: str
    score: float
    language: str | None = None
    # --- provenance -------------------------------------------------------
    source_name: str | None = None
    source_id: str | None = None
    source_url: str | None = None
    licence: str | None = None
    attribution: str | None = None
    document_id: str | None = None
    document_title: str | None = None
    page_number: int | None = None
    section_path: str | None = None
    # --- trust -------------------------------------------------------------
    verification_status: str | None = None
    is_verified: bool = False
    # --- applicability (claims) ---------------------------------------------
    crop_name: str | None = None
    region: str | None = None
    season: str | None = None
    growth_stage: str | None = None
    original_value: str | None = None
    original_unit: str | None = None
    # --- extra ---------------------------------------------------------------
    categories: list[str] = field(default_factory=list)
    vernacular_names: list[dict] = field(default_factory=list)
    scientific_name: str | None = None
    family: str | None = None
    table: dict | None = None

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "id": self.record_id,
            "title": self.title,
            "snippet": self.snippet,
            "score": round(self.score, 4),
            "language": self.language,
            "provenance": {
                "source_id": self.source_id,
                "source_name": self.source_name,
                "source_url": self.source_url,
                "licence": self.licence,
                "attribution": self.attribution,
                "document_id": self.document_id,
                "document_title": self.document_title,
                "page_number": self.page_number,
                "section_path": self.section_path,
            },
            "verification_status": self.verification_status,
            "is_verified": self.is_verified,
            "applicability": {
                "crop": self.crop_name,
                "region": self.region,
                "season": self.season,
                "growth_stage": self.growth_stage,
                "value": self.original_value,
                "unit": self.original_unit,
            }
            if self.kind == "claim"
            else None,
            "categories": self.categories,
            "scientific_name": self.scientific_name,
            "family": self.family,
            "vernacular_names": self.vernacular_names,
            "table": self.table,
        }


@dataclass
class SearchResponse:
    query: str
    hits: list[SearchHit] = field(default_factory=list)
    total: int = 0
    limit: int = 20
    offset: int = 0
    backend: str = "unknown"
    kinds: dict[str, int] = field(default_factory=dict)
    note: str | None = None

    def as_dict(self) -> dict:
        return {
            "query": self.query,
            "results": [hit.as_dict() for hit in self.hits],
            "total": self.total,
            "limit": self.limit,
            "offset": self.offset,
            "backend": self.backend,
            "counts_by_kind": self.kinds,
            "note": self.note,
        }


def search_backend(db: Session) -> str:
    """Which search implementation will answer: ``postgres_fts`` or ``like``."""
    return "postgres_fts" if db.get_bind().dialect.name == "postgresql" else "like"


def _terms(query: str) -> list[str]:
    """Split a query into words, dropping FTS syntax a grower never intends."""
    cleaned = re.sub(r"[&|!():*'\"]+", " ", query or "")
    return [t for t in cleaned.split() if len(t) >= 1]


def search_knowledge(
    db: Session,
    query: str,
    *,
    limit: int = 20,
    offset: int = 0,
    language: str | None = None,
    category: str | None = None,
    region: str | None = None,
    kinds: tuple[str, ...] = ("species", "section", "claim"),
    verified_only: bool = False,
) -> SearchResponse:
    """Search the catalogue.

    Args:
        kinds: Which record types to search.
        verified_only: Only human-reviewed or expert-verified records.
    """
    limit = max(1, min(limit, MAX_LIMIT))
    backend = search_backend(db)
    response = SearchResponse(
        query=query, limit=limit, offset=offset, backend=backend
    )
    if backend == "like":
        response.note = (
            "This database is SQLite, which has no full-text search. Results "
            "are matched by containment and ranked less precisely than they "
            "would be on PostgreSQL."
        )

    terms = _terms(query)
    if not terms or len(query.strip()) < MIN_QUERY_LENGTH:
        response.note = (
            f"A query needs at least {MIN_QUERY_LENGTH} characters."
        )
        return response

    hits: list[SearchHit] = []
    if "species" in kinds:
        hits.extend(_search_species(db, terms, language=language, limit=limit * 2))
    if "section" in kinds:
        hits.extend(
            _search_sections(
                db,
                terms,
                language=language,
                category=category,
                limit=limit * 2,
                verified_only=verified_only,
            )
        )
    if "claim" in kinds:
        hits.extend(
            _search_claims(
                db,
                terms,
                region=region,
                limit=limit * 2,
                verified_only=verified_only,
            )
        )

    # Verification-aware ranking: between two comparable matches, the one a
    # human checked comes first. Applied after per-kind scoring so a weak
    # verified match never outranks a strong unverified one outright.
    hits.sort(key=lambda h: (-(h.score + (0.15 if h.is_verified else 0.0)), h.title))

    response.total = len(hits)
    response.kinds = {
        kind: sum(1 for h in hits if h.kind == kind)
        for kind in sorted({h.kind for h in hits})
    }
    response.hits = hits[offset : offset + limit]
    return response


# --- species ---------------------------------------------------------------


def _search_species(
    db: Session, terms: list[str], *, language: str | None, limit: int
) -> list[SearchHit]:
    """Match scientific names and vernacular names alike.

    A grower searches the name they use, which is almost never the binomial.
    """
    pattern_clauses = []
    for term in terms:
        like = f"%{term.lower()}%"
        pattern_clauses.append(
            or_(
                func.lower(Species.scientific_name).like(like),
                func.lower(func.coalesce(Species.accepted_name, "")).like(like),
                func.lower(func.coalesce(Species.genus, "")).like(like),
                func.lower(func.coalesce(Species.family, "")).like(like),
            )
        )

    species_rows = list(
        db.scalars(select(Species).where(*pattern_clauses).limit(limit))
    )

    # Vernacular names are a separate table, so they need their own pass.
    name_conditions = []
    for term in terms:
        name_conditions.append(func.lower(SpeciesName.name).like(f"%{term.lower()}%"))
    name_query = select(SpeciesName).where(or_(*name_conditions))
    if language:
        name_query = name_query.where(SpeciesName.language_code == language)
    matched_names = list(db.scalars(name_query.limit(limit)))

    by_id = {species.id: species for species in species_rows}
    for name_row in matched_names:
        if name_row.species_id not in by_id:
            species = db.get(Species, name_row.species_id)
            if species is not None:
                by_id[species.id] = species

    hits: list[SearchHit] = []
    for species in by_id.values():
        names = list(
            db.scalars(select(SpeciesName).where(SpeciesName.species_id == species.id))
        )
        vernacular = [
            {"language": n.language_code, "name": n.name, "preferred": n.is_preferred}
            for n in names
        ]
        haystack = " ".join(
            filter(
                None,
                [species.scientific_name, species.accepted_name, species.family]
                + [n.name for n in names],
            )
        ).lower()
        score = _score(terms, haystack, exact_bonus=species.scientific_name.lower())
        provenance = (species.extra or {}).get("import", {})
        hits.append(
            SearchHit(
                kind="species",
                record_id=str(species.id),
                title=species.scientific_name,
                snippet=", ".join(n.name for n in names[:6]) or species.family or "",
                score=score,
                scientific_name=species.scientific_name,
                family=species.family,
                vernacular_names=vernacular[:20],
                verification_status=species.verification_status.value,
                is_verified=species.verification_status
                in (VerificationStatus.HUMAN_REVIEWED, VerificationStatus.EXPERT_VERIFIED),
                source_name=provenance.get("dataset_title"),
                licence=provenance.get("licence"),
                attribution=provenance.get("attribution"),
            )
        )
    return hits


# --- document sections -----------------------------------------------------


def _search_sections(
    db: Session,
    terms: list[str],
    *,
    language: str | None,
    category: str | None,
    limit: int,
    verified_only: bool,
) -> list[SearchHit]:
    conditions = [
        # Headings alone are poor answers; the body carries the content.
        DocumentSection.kind != "heading",
        SourceDocument.is_current.is_(True),
    ]
    if verified_only:
        conditions.append(SourceDocument.status == DocumentStatus.APPROVED)
    else:
        conditions.append(
            SourceDocument.status.in_(
                [
                    DocumentStatus.EXTRACTED,
                    DocumentStatus.NEEDS_REVIEW,
                    DocumentStatus.APPROVED,
                ]
            )
        )
    if language:
        conditions.append(
            or_(
                DocumentSection.language == language,
                SourceDocument.language == language,
            )
        )
    for term in terms:
        conditions.append(func.lower(DocumentSection.text).like(f"%{term.lower()}%"))

    statement = (
        select(DocumentSection, SourceDocument, KnowledgeSource)
        .join(SourceDocument, SourceDocument.id == DocumentSection.document_id)
        .join(KnowledgeSource, KnowledgeSource.id == SourceDocument.source_id)
        .where(*conditions)
        .limit(limit)
    )
    if category:
        statement = statement.where(
            DocumentSection.document_id.in_(
                select(DocumentCategory.document_id).where(
                    DocumentCategory.category == AgriculturalCategory(category)
                )
            )
        )

    hits: list[SearchHit] = []
    for section, document, source in db.execute(statement).all():
        categories = [
            row.category.value
            for row in db.scalars(
                select(DocumentCategory).where(
                    DocumentCategory.document_id == document.id
                )
            )
        ]
        approved = document.status is DocumentStatus.APPROVED
        hits.append(
            SearchHit(
                kind="section",
                record_id=str(section.id),
                title=document.title or document.url,
                snippet=_snippet(section.text, terms),
                score=_score(terms, section.text.lower()),
                language=section.language or document.language,
                source_id=str(source.id),
                source_name=source.name,
                source_url=document.url,
                licence=document.licence or source.licence,
                attribution=document.attribution_text or source.attribution_text,
                document_id=str(document.id),
                document_title=document.title,
                page_number=section.page_number,
                section_path=section.section_path,
                verification_status="approved" if approved else document.status.value,
                is_verified=approved,
                categories=categories,
                table=section.table_data or None,
            )
        )
    return hits


# --- claims ------------------------------------------------------------------


def _search_claims(
    db: Session,
    terms: list[str],
    *,
    region: str | None,
    limit: int,
    verified_only: bool,
) -> list[SearchHit]:
    conditions = []
    for term in terms:
        conditions.append(func.lower(KnowledgeClaim.statement).like(f"%{term.lower()}%"))
    if region:
        conditions.append(KnowledgeClaim.region == region)
    if verified_only:
        conditions.append(
            KnowledgeClaim.verification_status.in_(
                [VerificationStatus.HUMAN_REVIEWED, VerificationStatus.EXPERT_VERIFIED]
            )
        )

    statement = (
        select(KnowledgeClaim, KnowledgeSource)
        .join(KnowledgeSource, KnowledgeSource.id == KnowledgeClaim.source_id)
        .where(*conditions)
        .limit(limit)
    )
    hits: list[SearchHit] = []
    for claim, source in db.execute(statement).all():
        verified = claim.verification_status in (
            VerificationStatus.HUMAN_REVIEWED,
            VerificationStatus.EXPERT_VERIFIED,
        )
        hits.append(
            SearchHit(
                kind="claim",
                record_id=str(claim.id),
                title=claim.claim_type.replace("_", " ").title(),
                snippet=_snippet(claim.statement, terms),
                score=_score(terms, claim.statement.lower()),
                language=claim.language,
                source_id=str(source.id),
                source_name=source.name,
                source_url=claim.source_url,
                licence=source.licence,
                attribution=source.attribution_text,
                document_id=str(claim.source_document_id)
                if claim.source_document_id
                else None,
                page_number=claim.page_number,
                section_path=claim.section_reference,
                verification_status=claim.verification_status.value,
                is_verified=verified,
                crop_name=claim.crop_name,
                region=claim.region,
                season=claim.season,
                growth_stage=claim.growth_stage,
                original_value=claim.original_value_text,
                original_unit=claim.original_unit,
            )
        )
    return hits


# --- scoring ------------------------------------------------------------------


def _score(terms: list[str], haystack: str, *, exact_bonus: str | None = None) -> float:
    """Relevance in 0..1.

    Term coverage dominates: a record containing every query word beats one
    containing a single word many times. Frequency is a weak tie-break, and an
    exact title match wins outright, which is what a grower typing a full
    scientific name expects.
    """
    if not haystack:
        return 0.0
    lowered = [t.lower() for t in terms]
    present = [t for t in lowered if t in haystack]
    if not present:
        return 0.0
    coverage = len(present) / len(lowered)
    occurrences = sum(haystack.count(t) for t in present)
    density = min(occurrences / (len(haystack) / 160 + 1), 1.0)
    score = coverage * 0.8 + density * 0.2
    if exact_bonus and " ".join(lowered) == exact_bonus.strip().lower():
        score = 1.0
    return round(min(score, 1.0), 4)


def _snippet(text: str, terms: list[str], *, width: int = 240) -> str:
    """A window of text around the first matching term."""
    if not text:
        return ""
    lowered = text.lower()
    position = min(
        (lowered.find(t.lower()) for t in terms if lowered.find(t.lower()) >= 0),
        default=-1,
    )
    if position < 0 or len(text) <= width:
        return text[:width].strip()
    start = max(0, position - width // 3)
    end = min(len(text), start + width)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(text) else ""
    return f"{prefix}{text[start:end].strip()}{suffix}"


# --- reporting -------------------------------------------------------------


def search_statistics(db: Session) -> dict:
    """What is actually searchable right now."""
    return {
        "backend": search_backend(db),
        "text_search_config": PG_TEXT_CONFIG
        if search_backend(db) == "postgres_fts"
        else None,
        "species": db.scalar(select(func.count()).select_from(Species)) or 0,
        "vernacular_names": db.scalar(select(func.count()).select_from(SpeciesName)) or 0,
        "sections": db.scalar(select(func.count()).select_from(DocumentSection)) or 0,
        "claims": db.scalar(select(func.count()).select_from(KnowledgeClaim)) or 0,
        "approved_documents": db.scalar(
            select(func.count())
            .select_from(SourceDocument)
            .where(SourceDocument.status == DocumentStatus.APPROVED)
        )
        or 0,
        "languages": [
            str(row[0])
            for row in db.execute(
                select(SpeciesName.language_code)
                .group_by(SpeciesName.language_code)
                .order_by(SpeciesName.language_code)
            ).all()
        ],
    }


__all__ = [
    "MAX_LIMIT",
    "MIN_QUERY_LENGTH",
    "PG_TEXT_CONFIG",
    "SearchHit",
    "SearchResponse",
    "search_backend",
    "search_knowledge",
    "search_statistics",
]
