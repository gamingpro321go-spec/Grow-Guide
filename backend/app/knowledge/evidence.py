"""Claim and evidence management.

The rule this module exists to enforce: a published agricultural fact must be
traceable to a source document and, where available, the exact section of it.
Everything else here follows from that.

Two behaviours are deliberate and are covered by tests:

* **Detaching evidence does not erase it.** ``is_active`` goes false and an
  event is written. A reviewer must always be able to see what a claim once
  rested on, and why it stopped resting on it.
* **Model confidence is not verification.** AI-created evidence starts at
  ``MACHINE_EXTRACTED`` and only a person can move it to ``HUMAN_REVIEWED`` or
  ``EXPERT_VERIFIED``. :func:`claim_readiness` refuses to call a claim
  publishable on model output alone.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.roles import Capability as RoleCapability
from app.auth.roles import role_has
from app.database.models import (
    ClaimRevision,
    ConflictRecord,
    EvidenceClass,
    EvidenceEvent,
    EvidenceRecord,
    EvidenceStance,
    EvidenceStrength,
    KnowledgeClaim,
    ReviewQueueItem,
    ReviewState,
    RiskLevel,
    SourceDocument,
    User,
    VerificationStatus,
)
from app.services import audit

#: Claim fields whose change is substantive enough to warrant a revision.
REVISIONED_FIELDS: tuple[str, ...] = (
    "statement",
    "claim_type",
    "crop_name",
    "variety_name",
    "region",
    "season",
    "soil_type",
    "climate",
    "growth_stage",
    "value_numeric",
    "value_min",
    "value_max",
    "original_value_text",
    "original_unit",
    "normalised_unit",
    "evidence_class",
    "risk_level",
)

#: Verification states a person must have reached for publication.
HUMAN_VERIFIED: frozenset[VerificationStatus] = frozenset(
    {VerificationStatus.HUMAN_REVIEWED, VerificationStatus.EXPERT_VERIFIED}
)

#: Evidence classes that carry independent weight for publication.
AUTHORITATIVE_CLASSES: frozenset[EvidenceClass] = frozenset(
    {
        EvidenceClass.PEER_REVIEWED,
        EvidenceClass.GOVERNMENT_EXTENSION,
        EvidenceClass.UNIVERSITY_EXTENSION,
    }
)


class EvidenceError(ValueError):
    """Raised when an evidence operation is not permitted by the workflow."""


@dataclass
class ClaimReadiness:
    """Whether a claim may be published, and precisely why or why not."""

    claim_id: str
    publishable: bool
    verification_status: str
    supporting_active: int = 0
    contradicting_active: int = 0
    human_verified_evidence: int = 0
    authoritative_evidence: int = 0
    open_conflicts: int = 0
    blockers: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "claim_id": self.claim_id,
            "publishable": self.publishable,
            "verification_status": self.verification_status,
            "supporting_active": self.supporting_active,
            "contradicting_active": self.contradicting_active,
            "human_verified_evidence": self.human_verified_evidence,
            "authoritative_evidence": self.authoritative_evidence,
            "open_conflicts": self.open_conflicts,
            "blockers": self.blockers,
            "notes": self.notes,
        }


def _now() -> datetime:
    return datetime.now(UTC)


def _actor_label(actor: User | None) -> str | None:
    return actor.email if actor is not None else None


def _record_event(
    db: Session,
    *,
    evidence: EvidenceRecord,
    action: str,
    actor: User | None,
    from_status: str | None = None,
    to_status: str | None = None,
    notes: str | None = None,
    payload: dict | None = None,
) -> EvidenceEvent:
    event = EvidenceEvent(
        created_at=_now(),
        evidence_id=evidence.id,
        action=action,
        actor_id=actor.id if actor else None,
        actor_label=_actor_label(actor),
        from_status=from_status,
        to_status=to_status,
        notes=notes,
        payload=payload or {},
    )
    db.add(event)
    db.flush()
    return event


def attach_evidence(
    db: Session,
    *,
    claim: KnowledgeClaim,
    document: SourceDocument | None = None,
    section_id: uuid.UUID | None = None,
    research_study_id: uuid.UUID | None = None,
    source_url: str | None = None,
    page_number: int | None = None,
    section_reference: str | None = None,
    quoted_excerpt: str | None = None,
    citation: str | None = None,
    evidence_class: EvidenceClass = EvidenceClass.UNSOURCED,
    stance: EvidenceStance = EvidenceStance.SUPPORTS,
    strength: EvidenceStrength = EvidenceStrength.UNGRADED,
    quality_factors: dict | None = None,
    extraction_method: str = "manual",
    model_provider: str | None = None,
    model_name: str | None = None,
    model_confidence: float | None = None,
    actor: User | None = None,
) -> EvidenceRecord:
    """Attach evidence to a claim.

    Requires something to point at: a document, a research study, or at minimum
    a source URL. Evidence with no locatable origin is not evidence, so it is
    refused rather than stored as a bare assertion.

    Re-attaching a previously detached reference revives that row and logs the
    revival, instead of creating a second record for the same passage.
    """
    if document is None and research_study_id is None and not source_url:
        raise EvidenceError(
            "Evidence needs a locatable origin: supply a document, a research "
            "study, or a source URL."
        )

    # AI output is a candidate, never a verified fact.
    initial_status = (
        VerificationStatus.MACHINE_EXTRACTED
        if extraction_method in {"ai", "rules"}
        else VerificationStatus.UNVERIFIED
    )

    # The identity of a piece of evidence is its ORIGIN, which may be a
    # document section or a research study. Keying only on
    # (claim, document, section) collapsed every study citation on a claim
    # into one row, because a study citation leaves both document_id and
    # section_id NULL -- so citing a second paper in support of the same claim
    # was refused as a duplicate of the first.
    existing = db.scalar(
        select(EvidenceRecord).where(
            EvidenceRecord.claim_id == claim.id,
            EvidenceRecord.document_id == (document.id if document else None),
            EvidenceRecord.section_id == section_id,
            EvidenceRecord.research_study_id == research_study_id,
        )
    )
    if existing is not None:
        if existing.is_active:
            raise EvidenceError(
                "That source is already attached to this claim. Update the "
                "existing evidence record instead of duplicating it."
            )
        existing.is_active = True
        existing.detached_reason = None
        _record_event(
            db,
            evidence=existing,
            action="reattached",
            actor=actor,
            notes="Previously detached evidence was reattached.",
        )
        db.flush()
        return existing

    evidence = EvidenceRecord(
        claim_id=claim.id,
        source_id=document.source_id if document else claim.source_id,
        document_id=document.id if document else None,
        section_id=section_id,
        research_study_id=research_study_id,
        source_url=source_url or (document.url if document else None),
        page_number=page_number,
        section_reference=section_reference,
        quoted_excerpt=quoted_excerpt,
        citation=citation,
        publication_date=document.publication_date if document else None,
        language=(document.language if document and document.language else claim.language),
        evidence_class=evidence_class,
        stance=stance,
        strength=strength,
        quality_factors=quality_factors or {},
        extraction_method=extraction_method,
        model_provider=model_provider,
        model_name=model_name,
        model_confidence=model_confidence,
        verification_status=initial_status,
        is_active=True,
    )
    db.add(evidence)
    db.flush()

    _record_event(
        db,
        evidence=evidence,
        action="attached",
        actor=actor,
        to_status=initial_status.value,
        notes=f"Attached as {stance.value} evidence ({evidence_class.value}).",
        payload={
            "document_id": str(document.id) if document else None,
            "extraction_method": extraction_method,
            "model_confidence": model_confidence,
        },
    )
    audit.record(
        db,
        action="evidence.attached",
        actor=actor,
        actor_default=audit.system_actor("evidence"),
        entity_type="evidence_record",
        entity_id=evidence.id,
        summary=(
            f"Attached {stance.value} evidence to claim {claim.id} "
            f"({evidence_class.value}, {extraction_method})"
        ),
        payload={"claim_id": str(claim.id), "stance": stance.value},
    )
    return evidence


def detach_evidence(
    db: Session,
    *,
    evidence: EvidenceRecord,
    reason: str,
    actor: User | None = None,
) -> EvidenceRecord:
    """Detach evidence from a claim without destroying the record.

    A reason is mandatory: "this no longer supports the claim" is a judgement
    that a later reviewer has to be able to evaluate.
    """
    if not reason or not reason.strip():
        raise EvidenceError("Detaching evidence requires a reason.")
    if not evidence.is_active:
        raise EvidenceError("That evidence is already detached.")

    evidence.is_active = False
    evidence.detached_reason = reason.strip()
    _record_event(
        db,
        evidence=evidence,
        action="detached",
        actor=actor,
        from_status=evidence.verification_status.value,
        notes=reason.strip(),
    )
    audit.record(
        db,
        action="evidence.detached",
        actor=actor,
        actor_default=audit.system_actor("evidence"),
        entity_type="evidence_record",
        entity_id=evidence.id,
        summary=f"Detached evidence from claim {evidence.claim_id}: {reason.strip()[:160]}",
        payload={"claim_id": str(evidence.claim_id)},
    )
    db.flush()
    return evidence


def review_evidence(
    db: Session,
    *,
    evidence: EvidenceRecord,
    verified: bool,
    reviewer: User,
    expert: bool = False,
    strength: EvidenceStrength | None = None,
    quality_factors: dict | None = None,
    notes: str | None = None,
) -> EvidenceRecord:
    """Record a human decision on a piece of evidence.

    This is the only path to ``HUMAN_REVIEWED`` or ``EXPERT_VERIFIED``; no
    automated process can set them.
    """
    previous = evidence.verification_status.value
    if verified:
        evidence.verification_status = (
            VerificationStatus.EXPERT_VERIFIED if expert else VerificationStatus.HUMAN_REVIEWED
        )
    else:
        evidence.verification_status = VerificationStatus.DISPUTED

    if strength is not None:
        evidence.strength = strength
    if quality_factors is not None:
        evidence.quality_factors = quality_factors
    evidence.reviewed_by_id = reviewer.id
    evidence.reviewed_at = _now()
    evidence.review_notes = notes

    _record_event(
        db,
        evidence=evidence,
        action="verified" if verified else "rejected",
        actor=reviewer,
        from_status=previous,
        to_status=evidence.verification_status.value,
        notes=notes,
        payload={"strength": evidence.strength.value, "expert": expert},
    )
    audit.record(
        db,
        action="evidence.verified" if verified else "evidence.rejected",
        actor=audit.user_actor(reviewer),
        entity_type="evidence_record",
        entity_id=evidence.id,
        summary=(
            f"{'Verified' if verified else 'Disputed'} evidence for claim "
            f"{evidence.claim_id} ({previous} -> {evidence.verification_status.value})"
        ),
        payload={"claim_id": str(evidence.claim_id), "expert": expert},
    )
    db.flush()
    return evidence


def record_claim_revision(
    db: Session,
    *,
    claim: KnowledgeClaim,
    changed_fields: list[str],
    change_reason: str | None = None,
    actor: User | None = None,
) -> ClaimRevision:
    """Snapshot a claim. Called whenever its substance changes."""
    snapshot = {
        field_name: _jsonable(getattr(claim, field_name, None))
        for field_name in REVISIONED_FIELDS
    }
    snapshot["source_url"] = claim.source_url
    snapshot["page_number"] = claim.page_number
    snapshot["section_reference"] = claim.section_reference

    revision = ClaimRevision(
        created_at=_now(),
        claim_id=claim.id,
        revision=claim.revision,
        snapshot=snapshot,
        changed_fields=changed_fields,
        change_reason=change_reason,
        verification_status=claim.verification_status.value,
        actor_id=actor.id if actor else None,
        actor_label=_actor_label(actor),
    )
    db.add(revision)
    db.flush()
    return revision


def _jsonable(value):
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if hasattr(value, "value"):
        return value.value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def update_claim(
    db: Session,
    *,
    claim: KnowledgeClaim,
    changes: dict,
    change_reason: str | None = None,
    actor: User | None = None,
) -> tuple[KnowledgeClaim, ClaimRevision | None]:
    """Apply changes to a claim, snapshotting the previous substance first.

    Editing a claim's substance resets any human verification: the wording a
    reviewer approved is no longer the wording on file, so the approval does
    not carry over.
    """
    substantive = [
        key
        for key, value in changes.items()
        if key in REVISIONED_FIELDS and _jsonable(getattr(claim, key, None)) != _jsonable(value)
    ]

    revision: ClaimRevision | None = None
    if substantive:
        # Snapshot the OUTGOING state before mutating.
        revision = record_claim_revision(
            db,
            claim=claim,
            changed_fields=substantive,
            change_reason=change_reason,
            actor=actor,
        )

    for key, value in changes.items():
        setattr(claim, key, value)

    if substantive:
        claim.revision = (claim.revision or 1) + 1
        if claim.verification_status in HUMAN_VERIFIED:
            claim.verification_status = VerificationStatus.UNVERIFIED
            claim.review_notes = (
                "Verification reset: the claim's substance changed after review."
            )
    db.flush()

    audit.record(
        db,
        action="claim.updated",
        actor=actor,
        actor_default=audit.system_actor("evidence"),
        entity_type="knowledge_claim",
        entity_id=claim.id,
        summary=(
            f"Updated claim {claim.id}"
            + (f" (revision {claim.revision}; {', '.join(substantive)})" if substantive else "")
        ),
        payload={"changed_fields": substantive, "reason": change_reason},
    )
    return claim, revision


def evidence_for_claim(
    db: Session, claim_id: uuid.UUID, *, include_detached: bool = False
) -> list[EvidenceRecord]:
    conditions = [EvidenceRecord.claim_id == claim_id]
    if not include_detached:
        conditions.append(EvidenceRecord.is_active.is_(True))
    return list(
        db.scalars(
            select(EvidenceRecord)
            .where(*conditions)
            .order_by(EvidenceRecord.stance, EvidenceRecord.created_at)
        )
    )


def claim_readiness(db: Session, claim: KnowledgeClaim) -> ClaimReadiness:
    """Decide whether a claim may be published, and say exactly why not.

    Publication requires ALL of:
      * at least one active supporting evidence record;
      * at least one piece of evidence a person has verified;
      * the claim itself human-reviewed or expert-verified;
      * no unresolved contradiction.

    Model confidence contributes nothing to this decision.
    """
    readiness = ClaimReadiness(
        claim_id=str(claim.id),
        publishable=False,
        verification_status=claim.verification_status.value,
    )

    records = evidence_for_claim(db, claim.id)
    supporting = [e for e in records if e.stance is EvidenceStance.SUPPORTS]
    contradicting = [e for e in records if e.stance is EvidenceStance.CONTRADICTS]
    readiness.supporting_active = len(supporting)
    readiness.contradicting_active = len(contradicting)
    readiness.human_verified_evidence = sum(
        1 for e in records if e.verification_status in HUMAN_VERIFIED
    )
    readiness.authoritative_evidence = sum(
        1 for e in supporting if e.evidence_class in AUTHORITATIVE_CLASSES
    )
    readiness.open_conflicts = (
        db.scalar(
            select(func.count())
            .select_from(ConflictRecord)
            .where(
                (ConflictRecord.left_claim_id == claim.id)
                | (ConflictRecord.right_claim_id == claim.id),
                ConflictRecord.resolved_at.is_(None),
            )
        )
        or 0
    )

    if not supporting:
        readiness.blockers.append(
            "No active supporting evidence. A claim with nothing behind it is "
            "not publishable."
        )
    if readiness.human_verified_evidence == 0:
        readiness.blockers.append(
            "No evidence has been verified by a person. A model's confidence "
            "score is not verification."
        )
    if claim.verification_status not in HUMAN_VERIFIED:
        readiness.blockers.append(
            f"The claim itself is {claim.verification_status.value}; it must be "
            "human-reviewed or expert-verified."
        )
    if readiness.open_conflicts:
        readiness.blockers.append(
            f"{readiness.open_conflicts} unresolved contradiction(s) involve this "
            "claim. Conflicting recommendations are never auto-resolved."
        )

    if contradicting:
        readiness.notes.append(
            f"{len(contradicting)} source(s) contradict this claim. Both sides are "
            "retained; resolve the disagreement explicitly rather than deleting one."
        )
    if supporting and readiness.authoritative_evidence == 0:
        readiness.notes.append(
            "No peer-reviewed, government or university-extension evidence is "
            "attached. The support is weaker than it looks."
        )
    if claim.risk_level.value == "high":
        readiness.notes.append(
            "High-risk claim: veterinary and agro-chemical recommendations need a "
            "qualified subject-matter reviewer."
        )

    readiness.publishable = not readiness.blockers
    return readiness


def evidence_statistics(db: Session) -> dict:
    """Real counters for the evidence-review dashboard."""
    by_status = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): row[1]
        for row in db.execute(
            select(EvidenceRecord.verification_status, func.count())
            .where(EvidenceRecord.is_active.is_(True))
            .group_by(EvidenceRecord.verification_status)
        ).all()
    }
    by_stance = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): row[1]
        for row in db.execute(
            select(EvidenceRecord.stance, func.count())
            .where(EvidenceRecord.is_active.is_(True))
            .group_by(EvidenceRecord.stance)
        ).all()
    }
    by_class = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): row[1]
        for row in db.execute(
            select(EvidenceRecord.evidence_class, func.count())
            .where(EvidenceRecord.is_active.is_(True))
            .group_by(EvidenceRecord.evidence_class)
        ).all()
    }
    by_method = {
        str(row[0]): row[1]
        for row in db.execute(
            select(EvidenceRecord.extraction_method, func.count())
            .where(EvidenceRecord.is_active.is_(True))
            .group_by(EvidenceRecord.extraction_method)
        ).all()
    }
    return {
        "claims_total": db.scalar(select(func.count()).select_from(KnowledgeClaim)) or 0,
        "evidence_active": db.scalar(
            select(func.count())
            .select_from(EvidenceRecord)
            .where(EvidenceRecord.is_active.is_(True))
        )
        or 0,
        "evidence_detached": db.scalar(
            select(func.count())
            .select_from(EvidenceRecord)
            .where(EvidenceRecord.is_active.is_(False))
        )
        or 0,
        "by_verification_status": by_status,
        "by_stance": by_stance,
        "by_evidence_class": by_class,
        "by_extraction_method": by_method,
        "awaiting_review": sum(
            by_status.get(s, 0)
            for s in ("unverified", "machine_extracted")
        ),
        "open_conflicts": db.scalar(
            select(func.count())
            .select_from(ConflictRecord)
            .where(ConflictRecord.resolved_at.is_(None))
        )
        or 0,
        "claims_without_evidence": db.scalar(
            select(func.count())
            .select_from(KnowledgeClaim)
            .where(
                KnowledgeClaim.id.notin_(
                    select(EvidenceRecord.claim_id).where(
                        EvidenceRecord.is_active.is_(True)
                    )
                )
            )
        )
        or 0,
    }


class HighRiskReviewRefused(PermissionError):
    """A high-risk claim was reviewed by someone without the expert capability."""


def review_claim(
    db: Session,
    *,
    claim: KnowledgeClaim,
    decision: str,
    reviewer: User,
    notes: str | None = None,
) -> KnowledgeClaim:
    """Record a human decision on a claim.

    ``decision`` is one of ``approve``, ``reject`` or ``needs_correction``.

    The gate that matters: a claim marked HIGH risk -- pesticide, chemical,
    dose, veterinary -- can only be approved by a reviewer holding
    REVIEW_HIGH_RISK. The administrator role deliberately does not hold it.
    Account ownership is not agronomic qualification, and the one place that
    distinction has to be enforced is here, at the moment a statement becomes
    publishable.

    Rejection and correction requests are open to any reviewer: refusing
    something is never the dangerous direction.
    """
    if decision not in {"approve", "reject", "needs_correction"}:
        raise ValueError(
            f"Unknown decision {decision!r}. "
            "Use 'approve', 'reject' or 'needs_correction'."
        )

    expert = role_has(reviewer.role, RoleCapability.REVIEW_HIGH_RISK)
    if decision == "approve" and claim.risk_level is RiskLevel.HIGH and not expert:
        raise HighRiskReviewRefused(
            "This claim is marked high risk, so it needs a subject-matter "
            f"reviewer. Your role ({reviewer.role.value}) cannot approve it. "
            "You can still reject it or request a correction."
        )

    previous = claim.verification_status.value
    if decision == "approve":
        # An expert signing off is a stronger statement than an ordinary
        # review, and the retrieval layer treats both as publishable.
        claim.verification_status = (
            VerificationStatus.EXPERT_VERIFIED if expert
            else VerificationStatus.HUMAN_REVIEWED
        )
    elif decision == "reject":
        claim.verification_status = VerificationStatus.DISPUTED
        claim.is_unsupported = True
    else:
        # needs_correction: back to unverified so it leaves the publishable
        # set until someone fixes it.
        claim.verification_status = VerificationStatus.UNVERIFIED

    claim.reviewed_by_id = reviewer.id
    claim.reviewed_at = _now().date() if hasattr(_now(), "date") else _now()
    claim.review_notes = notes

    item = db.scalar(
        select(ReviewQueueItem).where(ReviewQueueItem.claim_id == claim.id)
    )
    if item is not None:
        item.state = {
            "approve": ReviewState.APPROVED,
            "reject": ReviewState.REJECTED,
            "needs_correction": ReviewState.NEEDS_CORRECTION,
        }[decision]
        item.reviewed_by_id = reviewer.id
        item.reviewed_at = _now()
        item.notes = notes
        # Append-only: the trail keeps every decision, so a later reversal
        # cannot erase who said what.
        trail = list(item.decision_trail or [])
        trail.append({
            "decision": decision,
            "from_status": previous,
            "to_status": claim.verification_status.value,
            "reviewer_id": str(reviewer.id),
            "expert": expert,
            "at": _now().isoformat(),
            "notes": notes,
        })
        item.decision_trail = trail

    audit.record(
        db,
        action="claim.reviewed",
        actor=audit.user_actor(reviewer),
        entity_type="knowledge_claim",
        entity_id=claim.id,
        summary=(
            f"{decision} ({previous} -> {claim.verification_status.value})"
            f"{' by subject-matter reviewer' if expert else ''}"
        ),
        payload={
            "decision": decision,
            "from_status": previous,
            "to_status": claim.verification_status.value,
            "risk_level": claim.risk_level.value,
            "expert": expert,
            "notes": notes,
        },
    )
    db.flush()
    return claim
