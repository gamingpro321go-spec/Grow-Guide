"""Retrieval over stored document sections and claims.

Deliberately lexical. A semantic index would need either a paid vector
database or a PostgreSQL extension that is not available on the free tier, and
BM25-style scoring over sections answers agricultural lookups well because the
vocabulary is concrete: crop names, nutrients, pests and units.

Nothing here reaches the network, and nothing here needs a language model, so
retrieval keeps working when the model host does not. That is what lets the
answer layer degrade to quoting sources rather than guessing.

Permission matters as much as relevance: a section whose source has not
recorded ``extract_content`` is never returned, so a restricted source cannot
leak into an answer by the back door.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.collectors.permissions import Capability, granted_capabilities
from app.database.models import (
    DocumentSection,
    KnowledgeClaim,
    KnowledgeSource,
    SourceDocument,
)

#: Words too common in agricultural prose to discriminate between passages.
STOPWORDS: frozenset[str] = frozenset(
    """
    a an and are as at be been but by can for from had has have if in into is it
    its may must not of on or should that the their then there these this to
    use used using was were what when where which who will with would you your
    """.split()
)

_WORD = re.compile(r"[\w஀-௿]+", flags=re.UNICODE)

#: A passage is kept only if it scores at least this fraction of the best
#: passage in the same result set.
#:
#: An absolute floor was tried first and was wrong: the length normalisation
#: in the scorer means a 40-word paragraph matching three query terms scores
#: an order of magnitude lower than a 15-word one matching four, so any fixed
#: cutoff silently drops good long passages. A relative floor is scale-free.
RELATIVE_FLOOR = 0.25

#: Distinct query terms a passage must match to be returned at all. This is
#: what stops a single incidental word -- "water" in an unrelated document --
#: from being presented as evidence just because nothing better matched.
MIN_MATCHED_TERMS = 2


def tokenise(text: str) -> list[str]:
    """Lowercased content words. Tamil ranges are kept alongside Latin."""
    return [
        token
        for token in (m.group(0).lower() for m in _WORD.finditer(text or ""))
        if len(token) > 1 and token not in STOPWORDS
    ]


@dataclass
class Passage:
    """A retrieved span of real stored text, with everything needed to cite it."""

    section_id: str
    document_id: str
    document_title: str | None
    source_id: str
    source_name: str | None
    url: str | None
    section_path: str | None
    page_number: int | None
    kind: str
    text: str
    score: float
    matched_terms: list[str] = field(default_factory=list)

    def citation(self) -> str:
        parts = [self.document_title or self.url or "Untitled document"]
        if self.section_path:
            parts.append(self.section_path)
        if self.page_number:
            parts.append(f"page {self.page_number}")
        return " · ".join(parts)

    def as_dict(self) -> dict:
        return {
            "section_id": self.section_id,
            "document_id": self.document_id,
            "document_title": self.document_title,
            "source_id": self.source_id,
            "source_name": self.source_name,
            "url": self.url,
            "section_path": self.section_path,
            "page_number": self.page_number,
            "kind": self.kind,
            "text": self.text,
            "score": round(self.score, 4),
            "matched_terms": self.matched_terms,
            "citation": self.citation(),
        }


def permitted_source_ids(db: Session) -> set:
    """Sources that can contribute content to retrieval/answers.

    In open knowledge mode, every non-restricted/rejected source is included.
    """
    from app.core.config import settings
    from app.database.models.enums import PermissionStatus

    allowed = set()
    for source in db.scalars(select(KnowledgeSource)):
        if source.permission_status in (PermissionStatus.RESTRICTED, PermissionStatus.REJECTED):
            continue
        if settings.open_extraction_mode or Capability.EXTRACT_CONTENT in granted_capabilities(
            source.permission_status
        ):
            allowed.add(source.id)
    return allowed


def redistributable_source_ids(db: Session) -> set:
    """Sources whose material may be served to the farmer app.

    In open knowledge mode, every non-restricted/rejected source is included.
    """
    from app.core.config import settings
    from app.database.models.enums import PermissionStatus

    allowed = set()
    for source in db.scalars(select(KnowledgeSource)):
        if source.permission_status in (PermissionStatus.RESTRICTED, PermissionStatus.REJECTED):
            continue
        if settings.open_extraction_mode or Capability.REDISTRIBUTE in granted_capabilities(
            source.permission_status
        ):
            allowed.add(source.id)
    return allowed


def search_sections(
    db: Session,
    *,
    query: str,
    limit: int = 8,
    document_id=None,
    source_id=None,
    enforce_permissions: bool = True,
    redistributable_only: bool = False,
) -> list[Passage]:
    """Rank stored sections against a question.

    Scoring is TF-IDF with a length penalty, computed over the candidate set
    returned by a cheap SQL prefilter. The prefilter keeps this portable --
    no dialect-specific full-text syntax -- and the ranking happens in Python
    where the behaviour is testable.
    """
    terms = tokenise(query)
    if not terms:
        return []

    conditions = []
    if document_id is not None:
        conditions.append(DocumentSection.document_id == document_id)
    if enforce_permissions:
        allowed = (
            redistributable_source_ids(db)
            if redistributable_only
            else permitted_source_ids(db)
        )
        if not allowed:
            return []
        allowed_docs = select(SourceDocument.id).where(
            SourceDocument.source_id.in_(allowed)
        )
        conditions.append(DocumentSection.document_id.in_(allowed_docs))
    if source_id is not None:
        conditions.append(
            DocumentSection.document_id.in_(
                select(SourceDocument.id).where(SourceDocument.source_id == source_id)
            )
        )

    # Cheap prefilter: any section mentioning any query term. LIKE is available
    # on both PostgreSQL and SQLite, unlike the full-text operators.
    term_filter = or_(
        *[func.lower(DocumentSection.text).like(f"%{term}%") for term in set(terms)]
    )
    candidates = db.scalars(
        select(DocumentSection).where(*conditions, term_filter).limit(600)
    ).all()
    if not candidates:
        return []

    total_docs = len(candidates)
    document_frequency: Counter[str] = Counter()
    tokenised: dict = {}
    for section in candidates:
        tokens = tokenise(section.text)
        tokenised[section.id] = Counter(tokens)
        for term in set(tokens) & set(terms):
            document_frequency[term] += 1

    scored: list[Passage] = []
    for section in candidates:
        counts = tokenised[section.id]
        length = max(sum(counts.values()), 1)
        score = 0.0
        matched: list[str] = []
        for term in set(terms):
            tf = counts.get(term, 0)
            if tf == 0:
                continue
            matched.append(term)
            idf = math.log(1 + total_docs / (1 + document_frequency[term]))
            score += (tf / length) * idf
        if score <= 0:
            continue

        document = db.get(SourceDocument, section.document_id)
        source = db.get(KnowledgeSource, document.source_id) if document else None
        scored.append(
            Passage(
                section_id=str(section.id),
                document_id=str(section.document_id),
                document_title=document.title if document else None,
                source_id=str(document.source_id) if document else "",
                source_name=source.name if source else None,
                url=document.url if document else None,
                section_path=section.section_path,
                page_number=section.page_number,
                kind=section.kind,
                text=section.text,
                score=score,
                matched_terms=sorted(matched),
            )
        )

    if not scored:
        return []

    required = min(MIN_MATCHED_TERMS, len(set(terms)))
    scored = [p for p in scored if len(p.matched_terms) >= required]
    if not scored:
        return []

    scored.sort(key=lambda p: (-p.score, p.section_path or "", p.section_id))
    cutoff = scored[0].score * RELATIVE_FLOOR
    return [p for p in scored if p.score >= cutoff][:limit]


def search_claims(
    db: Session, *, query: str, limit: int = 5, verified_only: bool = False
) -> list[KnowledgeClaim]:
    """Claims whose statement matches the question.

    A claim already carries its source URL and verification state, so it is a
    stronger citation than raw section text when one exists.
    """
    terms = tokenise(query)
    if not terms:
        return []
    conditions = [
        or_(*[func.lower(KnowledgeClaim.statement).like(f"%{t}%") for t in set(terms)])
    ]
    if verified_only:
        from app.database.models import VerificationStatus

        conditions.append(
            KnowledgeClaim.verification_status.in_(
                [VerificationStatus.HUMAN_REVIEWED, VerificationStatus.EXPERT_VERIFIED]
            )
        )
    rows = db.scalars(select(KnowledgeClaim).where(*conditions).limit(200)).all()

    def rank(claim: KnowledgeClaim) -> float:
        counts = Counter(tokenise(claim.statement))
        return sum(counts.get(t, 0) for t in set(terms)) / max(
            sum(counts.values()), 1
        )

    return sorted(rows, key=lambda c: -rank(c))[:limit]
