"""Research studies, their identity, and their link to claims.

The rule this module enforces is the one the platform's whole credibility
rests on: **a research finding is not an extension recommendation.** A single
field trial showing a yield response is evidence; a package of practices is
guidance. Presenting the former as the latter is how a farmer ends up applying
a rate that was only ever tested on one soil in one season.

So:

* A study's evidence class is recorded and never upgraded automatically.
* Linking a study to a claim creates an evidence record, which goes through
  the existing evidence workflow -- the same review path as any other source.
* A retracted paper is kept, not deleted. Deleting it would leave every claim
  that cited it still looking supported, which is the opposite of what a
  retraction means; instead the citing claims are surfaced for re-review.
"""
from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database.models import (
    EvidenceClass,
    EvidenceRecord,
    EvidenceStance,
    KnowledgeClaim,
    ResearchStudy,
    SourceDocument,
    User,
    VerificationStatus,
)
from app.knowledge.evidence import attach_evidence
from app.research.doi import InvalidDoiError, clean_doi, extract_dois, normalise_doi
from app.services import audit

_SPACES = re.compile(r"\s+")

#: Evidence classes that describe a single piece of primary research rather
#: than settled guidance. A claim supported ONLY by these is reportable as a
#: research finding, never as an extension recommendation.
PRIMARY_RESEARCH_CLASSES: frozenset[EvidenceClass] = frozenset(
    {EvidenceClass.EXPERIMENTAL_RESEARCH, EvidenceClass.PEER_REVIEWED}
)

#: Classes that represent established, institutionally issued guidance.
EXTENSION_CLASSES: frozenset[EvidenceClass] = frozenset(
    {EvidenceClass.GOVERNMENT_EXTENSION, EvidenceClass.UNIVERSITY_EXTENSION}
)

#: Independent studies needed before a finding stops being a single result.
#: Not a statistical threshold -- it is the point at which the dashboard stops
#: describing a claim as resting on one trial.
CORROBORATION_THRESHOLD = 2


class ResearchError(ValueError):
    """The requested research operation is not valid."""


@dataclass
class StudyMatch:
    """A possible duplicate, with the reason it was proposed."""

    study_id: str
    title: str
    reason: str
    basis: str  # doi | title

    def as_dict(self) -> dict:
        return {
            "study_id": self.study_id,
            "title": self.title,
            "reason": self.reason,
            "basis": self.basis,
        }


@dataclass
class ClaimSupport:
    """How a claim's research backing actually stands."""

    claim_id: str
    studies: int
    retracted_studies: int
    primary_research_only: bool
    corroborated: bool
    may_present_as_extension_guidance: bool
    caveats: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "claim_id": self.claim_id,
            "studies": self.studies,
            "retracted_studies": self.retracted_studies,
            "primary_research_only": self.primary_research_only,
            "corroborated": self.corroborated,
            "may_present_as_extension_guidance": self.may_present_as_extension_guidance,
            "caveats": self.caveats,
        }


def _now() -> datetime:
    return datetime.now(UTC)


def title_key(title: str) -> str:
    """A comparable form of a title, for studies with no DOI.

    Grey literature -- extension bulletins, departmental reports -- often has
    no DOI at all, and without this they would duplicate freely.
    """
    if not title:
        return ""
    text = unicodedata.normalize("NFKC", title).strip().lower()
    text = "".join(
        " " if unicodedata.category(ch).startswith(("P", "S")) else ch for ch in text
    )
    return _SPACES.sub(" ", text).strip()[:600]


# --- registration ---------------------------------------------------------


def register_study(
    db: Session,
    *,
    title: str,
    doi: str | None = None,
    authors: list[str] | None = None,
    institution: str | None = None,
    journal: str | None = None,
    publication_date: date | None = None,
    methodology: str | None = None,
    findings: str | None = None,
    limitations: str | None = None,
    sample_size: str | None = None,
    study_region: str | None = None,
    evidence_class: EvidenceClass = EvidenceClass.EXPERIMENTAL_RESEARCH,
    peer_reviewed: bool | None = None,
    source_document: SourceDocument | None = None,
    source_url: str | None = None,
    metadata_source: str = "manual",
    actor: User | None = None,
) -> tuple[ResearchStudy, bool]:
    """Record a study, or return the existing one. ``(study, created)``.

    Identity is the DOI where there is one, and a normalised title otherwise.
    An existing row is enriched rather than duplicated, but a recorded human
    verification is never downgraded by an automated writer.
    """
    if not title or not title.strip():
        raise ResearchError("A study needs a title.")

    normalised = None
    display_doi = None
    if doi and doi.strip():
        try:
            display_doi = clean_doi(doi)
            normalised = normalise_doi(doi)
        except InvalidDoiError as exc:
            raise ResearchError(str(exc)) from exc

    key = title_key(title)
    existing = None
    if normalised:
        existing = db.scalar(
            select(ResearchStudy).where(ResearchStudy.normalised_doi == normalised)
        )
    if existing is None and key:
        # Only match on title when neither side has a DOI: two papers can
        # share a title, and a DOI is the stronger identity.
        existing = db.scalar(
            select(ResearchStudy).where(
                ResearchStudy.title_key == key,
                ResearchStudy.normalised_doi.is_(None),
            )
        )

    if existing is not None:
        while existing.duplicate_of_id is not None:
            successor = db.get(ResearchStudy, existing.duplicate_of_id)
            if successor is None:
                break
            existing = successor

        changed: list[str] = []
        for attribute, value in (
            ("institution", institution),
            ("journal", journal),
            ("methodology", methodology),
            ("findings", findings),
            ("limitations", limitations),
            ("sample_size", sample_size),
            ("study_region", study_region),
            ("source_url", source_url),
        ):
            if value and not getattr(existing, attribute):
                setattr(existing, attribute, value)
                changed.append(attribute)
        if display_doi and not existing.doi:
            existing.doi = display_doi
            existing.normalised_doi = normalised
            changed.append("doi")
        if publication_date and not existing.publication_date:
            existing.publication_date = publication_date
            changed.append("publication_date")
        if authors and not existing.authors:
            existing.authors = list(authors)
            changed.append("authors")
        if peer_reviewed is not None and existing.peer_reviewed is None:
            existing.peer_reviewed = peer_reviewed
            changed.append("peer_reviewed")
        if source_document is not None and existing.source_document_id is None:
            existing.source_document_id = source_document.id
            changed.append("source_document")

        if changed:
            db.flush()
            audit.record(
                db,
                action="research.study_enriched",
                actor=actor,
                actor_default=audit.system_actor("research"),
                entity_type="research_study",
                entity_id=existing.id,
                summary=f"Enriched from {metadata_source}: {', '.join(changed)}",
            )
        return existing, False

    study = ResearchStudy(
        title=title.strip(),
        title_key=key,
        doi=display_doi,
        normalised_doi=normalised,
        authors=list(authors or []),
        institution=institution,
        journal=journal,
        publication_date=publication_date,
        methodology=methodology,
        findings=findings,
        limitations=limitations,
        sample_size=sample_size,
        study_region=study_region,
        evidence_class=evidence_class,
        peer_reviewed=peer_reviewed,
        source_document_id=source_document.id if source_document else None,
        source_url=source_url,
        metadata_source=metadata_source,
        # Importing a paper is not reviewing it.
        verification_status=VerificationStatus.UNVERIFIED,
    )
    db.add(study)
    db.flush()
    audit.record(
        db,
        action="research.study_registered",
        actor=actor,
        actor_default=audit.system_actor("research"),
        entity_type="research_study",
        entity_id=study.id,
        summary=f"{study.title[:160]} ({metadata_source})",
        payload={"doi": display_doi, "evidence_class": evidence_class.value},
    )
    return study, True


def find_possible_duplicates(
    db: Session, *, study: ResearchStudy, limit: int = 10
) -> list[StudyMatch]:
    """Other studies that may be the same paper. Nothing is merged."""
    matches: list[StudyMatch] = []
    seen: set[uuid.UUID] = {study.id}

    if study.normalised_doi:
        for other in db.scalars(
            select(ResearchStudy).where(
                ResearchStudy.normalised_doi == study.normalised_doi,
                ResearchStudy.id != study.id,
            )
        ):
            seen.add(other.id)
            matches.append(
                StudyMatch(
                    study_id=str(other.id),
                    title=other.title,
                    reason="Identical DOI. These are the same paper.",
                    basis="doi",
                )
            )

    if study.title_key:
        for other in db.scalars(
            select(ResearchStudy).where(
                ResearchStudy.title_key == study.title_key,
                ResearchStudy.id != study.id,
            )
        ):
            if other.id in seen:
                continue
            seen.add(other.id)
            differing_doi = (
                study.normalised_doi
                and other.normalised_doi
                and study.normalised_doi != other.normalised_doi
            )
            matches.append(
                StudyMatch(
                    study_id=str(other.id),
                    title=other.title,
                    reason=(
                        "Identical title but a different DOI, so these may be a "
                        "preprint and its published version rather than one "
                        "paper. A reviewer must decide."
                        if differing_doi
                        else "Identical title. Likely the same study."
                    ),
                    basis="title",
                )
            )
    return matches[:limit]


def merge_studies(
    db: Session,
    *,
    keep: ResearchStudy,
    merge: ResearchStudy,
    reviewer: User,
    reason: str | None = None,
) -> ResearchStudy:
    """Fold one study into another, moving its evidence across."""
    if keep.id == merge.id:
        raise ResearchError("A study cannot be merged into itself.")
    if merge.duplicate_of_id is not None:
        raise ResearchError("That study has already been merged.")

    moved = 0
    for record in db.scalars(
        select(EvidenceRecord).where(EvidenceRecord.research_study_id == merge.id)
    ):
        record.research_study_id = keep.id
        moved += 1

    if not keep.doi and merge.doi:
        keep.doi = merge.doi
        keep.normalised_doi = merge.normalised_doi
    merge.duplicate_of_id = keep.id
    db.flush()

    audit.record(
        db,
        action="research.studies_merged",
        actor=reviewer,
        entity_type="research_study",
        entity_id=keep.id,
        summary=reason or f"Merged {merge.title[:120]!r} into {keep.title[:120]!r}",
        payload={"evidence_moved": moved, "merged_id": str(merge.id)},
    )
    return keep


# --- review and retraction ------------------------------------------------


def review_study(
    db: Session,
    *,
    study: ResearchStudy,
    verified: bool,
    reviewer: User,
    expert: bool = False,
    notes: str | None = None,
) -> ResearchStudy:
    study.verification_status = (
        (VerificationStatus.EXPERT_VERIFIED if expert else VerificationStatus.HUMAN_REVIEWED)
        if verified
        else VerificationStatus.DISPUTED
    )
    study.reviewed_by_id = reviewer.id
    study.reviewed_at = _now()
    study.review_notes = notes
    db.flush()
    audit.record(
        db,
        action="research.study_reviewed",
        actor=reviewer,
        entity_type="research_study",
        entity_id=study.id,
        summary=f"{study.title[:120]} -> {study.verification_status.value}",
    )
    return study


def mark_retracted(
    db: Session,
    *,
    study: ResearchStudy,
    reviewer: User,
    notes: str,
    retracted: bool = True,
) -> list[KnowledgeClaim]:
    """Flag a study as retracted and return the claims that cite it.

    The study row is kept. Deleting it would leave every citing claim still
    looking supported, which is the opposite of what a retraction means. The
    affected claims are returned so they can be re-reviewed rather than
    silently left standing.
    """
    if retracted and not (notes or "").strip():
        raise ResearchError(
            "A retraction needs a note recording where the retraction was "
            "published."
        )

    study.is_retracted = retracted
    study.retraction_notes = notes.strip() if notes else None
    if retracted:
        study.verification_status = VerificationStatus.DISPUTED
    db.flush()

    affected = list(
        db.scalars(
            select(KnowledgeClaim).where(
                KnowledgeClaim.id.in_(
                    select(EvidenceRecord.claim_id).where(
                        EvidenceRecord.research_study_id == study.id,
                        EvidenceRecord.is_active.is_(True),
                    )
                )
            )
        )
    )

    audit.record(
        db,
        action="research.study_retracted" if retracted else "research.retraction_cleared",
        actor=reviewer,
        entity_type="research_study",
        entity_id=study.id,
        summary=(
            f"{study.title[:120]}: {notes[:160] if notes else ''} "
            f"({len(affected)} claim(s) affected)"
        ),
        payload={"affected_claim_ids": [str(c.id) for c in affected]},
    )
    return affected


# --- linking to claims ----------------------------------------------------


def _citation(study: ResearchStudy) -> str:
    """A human-readable citation, built from whatever the study records."""
    parts = [study.title]
    if study.authors:
        shown = ", ".join(str(a) for a in study.authors[:3])
        if len(study.authors) > 3:
            shown += " et al."
        parts.insert(0, shown)
    if study.journal:
        parts.append(study.journal)
    if study.publication_date:
        parts.append(str(study.publication_date.year))
    if study.doi:
        parts.append(f"doi:{study.doi}")
    return ". ".join(p for p in parts if p)


def cite_study(
    db: Session,
    *,
    claim: KnowledgeClaim,
    study: ResearchStudy,
    stance: str = "supports",
    excerpt: str | None = None,
    actor: User | None = None,
) -> EvidenceRecord:
    """Attach a study to a claim as evidence.

    Routed through the evidence module rather than writing a row directly, so
    a citation goes through exactly the same review workflow as any other
    piece of evidence.
    """
    if study.is_retracted:
        raise ResearchError(
            "That study is retracted and cannot be cited as supporting "
            "evidence. Record the retraction on the claim instead."
        )
    if study.duplicate_of_id is not None:
        raise ResearchError(
            "That study has been merged into another. Cite the surviving "
            "record so the citation resolves."
        )

    return attach_evidence(
        db,
        claim=claim,
        research_study_id=study.id,
        stance=EvidenceStance(stance),
        evidence_class=study.evidence_class,
        quoted_excerpt=excerpt,
        citation=_citation(study),
        source_url=(
            study.source_url
            or (f"https://doi.org/{study.doi}" if study.doi else None)
        ),
        actor=actor,
    )


def claim_support(db: Session, *, claim: KnowledgeClaim) -> ClaimSupport:
    """How this claim's research backing actually stands.

    The ``may_present_as_extension_guidance`` flag is the important one: a
    claim resting only on primary research is a finding, not guidance, however
    good the research is.
    """
    records = list(
        db.scalars(
            select(EvidenceRecord).where(
                EvidenceRecord.claim_id == claim.id,
                EvidenceRecord.is_active.is_(True),
            )
        )
    )
    studies = [
        db.get(ResearchStudy, r.research_study_id)
        for r in records
        if r.research_study_id is not None
    ]
    studies = [s for s in studies if s is not None]

    retracted = [s for s in studies if s.is_retracted]
    classes = {r.evidence_class for r in records if r.evidence_class is not None}
    has_extension = bool(classes & EXTENSION_CLASSES)
    has_primary = bool(classes & PRIMARY_RESEARCH_CLASSES)

    distinct_studies = {s.id for s in studies if not s.is_retracted}
    corroborated = len(distinct_studies) >= CORROBORATION_THRESHOLD

    caveats: list[str] = []
    if retracted:
        caveats.append(
            f"{len(retracted)} cited study/studies have been retracted. This "
            "claim must be re-reviewed before it is relied on."
        )
    if has_primary and not has_extension:
        caveats.append(
            "Supported only by primary research. This is a finding, not an "
            "extension recommendation, and must not be presented as settled "
            "guidance."
        )
    if studies and not corroborated and not has_extension:
        caveats.append(
            "Rests on a single study. A result that has not been replicated "
            "may not hold in another soil, season or region."
        )
    if not records:
        caveats.append("No active evidence is attached to this claim at all.")

    return ClaimSupport(
        claim_id=str(claim.id),
        studies=len(studies),
        retracted_studies=len(retracted),
        primary_research_only=bool(has_primary and not has_extension),
        corroborated=corroborated,
        may_present_as_extension_guidance=bool(
            has_extension and not retracted
        ),
        caveats=caveats,
    )


# --- discovery from documents --------------------------------------------


def dois_in_document(db: Session, *, document: SourceDocument) -> list[str]:
    """Every DOI cited anywhere in a document's extracted text."""
    from app.database.models import DocumentSection

    found: list[str] = []
    seen: set[str] = set()
    for section in db.scalars(
        select(DocumentSection)
        .where(DocumentSection.document_id == document.id)
        .order_by(DocumentSection.ordinal)
    ):
        for value in extract_dois(section.text or ""):
            key = value.lower()
            if key not in seen:
                seen.add(key)
                found.append(value)
    return found


# --- search and statistics ------------------------------------------------


def search_studies(
    db: Session,
    *,
    query: str | None = None,
    evidence_class: EvidenceClass | None = None,
    verification_status: VerificationStatus | None = None,
    retracted: bool | None = None,
    has_doi: bool | None = None,
    include_merged: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[ResearchStudy], int]:
    conditions = []
    if evidence_class is not None:
        conditions.append(ResearchStudy.evidence_class == evidence_class)
    if verification_status is not None:
        conditions.append(ResearchStudy.verification_status == verification_status)
    if retracted is not None:
        conditions.append(ResearchStudy.is_retracted.is_(retracted))
    if has_doi is True:
        conditions.append(ResearchStudy.normalised_doi.is_not(None))
    elif has_doi is False:
        conditions.append(ResearchStudy.normalised_doi.is_(None))
    if not include_merged:
        conditions.append(ResearchStudy.duplicate_of_id.is_(None))
    if query and query.strip():
        pattern = f"%{query.strip().lower()}%"
        conditions.append(
            or_(
                func.lower(ResearchStudy.title).like(pattern),
                func.lower(func.coalesce(ResearchStudy.institution, "")).like(pattern),
                func.lower(func.coalesce(ResearchStudy.journal, "")).like(pattern),
                func.lower(func.coalesce(ResearchStudy.doi, "")).like(pattern),
                func.lower(func.coalesce(ResearchStudy.findings, "")).like(pattern),
            )
        )

    total = db.scalar(select(func.count()).select_from(ResearchStudy).where(*conditions)) or 0
    rows = db.scalars(
        select(ResearchStudy)
        .where(*conditions)
        .order_by(ResearchStudy.publication_date.desc().nullslast(), ResearchStudy.title)
        .limit(limit)
        .offset(offset)
    ).all()
    return list(rows), total


def research_statistics(db: Session) -> dict:
    def count(*conditions) -> int:
        return db.scalar(
            select(func.count()).select_from(ResearchStudy).where(*conditions)
        ) or 0

    by_class = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): row[1]
        for row in db.execute(
            select(ResearchStudy.evidence_class, func.count())
            .where(ResearchStudy.duplicate_of_id.is_(None))
            .group_by(ResearchStudy.evidence_class)
        ).all()
    }
    cited = (
        db.scalar(
            select(func.count(func.distinct(EvidenceRecord.research_study_id))).where(
                EvidenceRecord.research_study_id.is_not(None),
                EvidenceRecord.is_active.is_(True),
            )
        )
        or 0
    )
    return {
        "total": count(ResearchStudy.duplicate_of_id.is_(None)),
        "with_doi": count(
            ResearchStudy.normalised_doi.is_not(None),
            ResearchStudy.duplicate_of_id.is_(None),
        ),
        "without_doi": count(
            ResearchStudy.normalised_doi.is_(None),
            ResearchStudy.duplicate_of_id.is_(None),
        ),
        "retracted": count(ResearchStudy.is_retracted.is_(True)),
        "merged": count(ResearchStudy.duplicate_of_id.is_not(None)),
        "peer_reviewed": count(ResearchStudy.peer_reviewed.is_(True)),
        "awaiting_review": count(
            ResearchStudy.verification_status == VerificationStatus.UNVERIFIED,
            ResearchStudy.duplicate_of_id.is_(None),
        ),
        "cited_by_claims": cited,
        "uncited": count(
            ResearchStudy.duplicate_of_id.is_(None),
            ResearchStudy.id.notin_(
                select(EvidenceRecord.research_study_id).where(
                    EvidenceRecord.research_study_id.is_not(None)
                )
            ),
        ),
        "by_evidence_class": dict(sorted(by_class.items(), key=lambda kv: -kv[1])),
    }
