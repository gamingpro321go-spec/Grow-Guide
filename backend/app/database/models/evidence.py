"""Claim evidence, evidence events and claim revisions.

``KnowledgeClaim`` already carries the provenance of the ONE source it was
extracted from. That is not the same thing as evidence: a real agricultural
claim is often supported — or contradicted — by several documents, and the
platform has to be able to say which ones, who attached them, who verified
them, and what happened when one was removed.

Three tables do that:

* :class:`EvidenceRecord` — one piece of support for one claim, pinned to a
  document and, where known, the exact section and page it came from.
* :class:`EvidenceEvent` — an append-only log of every attach, detach, verify
  and reject. Detaching evidence must never erase the fact that it was once
  relied upon.
* :class:`ClaimRevision` — a snapshot of a claim each time its substance
  changes, so a published recommendation can always be traced back to the
  wording that was actually reviewed.

Nothing here lets a model's confidence stand in for verification. An
``EvidenceRecord`` created by AI starts at ``MACHINE_EXTRACTED`` and only a
person can move it to ``HUMAN_REVIEWED`` or ``EXPERT_VERIFIED``.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.database.models.enums import (
    EvidenceClass,
    EvidenceStance,
    EvidenceStrength,
    VerificationStatus,
)
from app.database.types import GUID, JSONBType


class EvidenceRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One piece of evidence supporting or contradicting a claim."""

    __tablename__ = "evidence_records"
    __table_args__ = (
        # The same document section may only back a claim once; re-attaching
        # the identical reference is a mistake, not new evidence.
        UniqueConstraint(
            "claim_id",
            "document_id",
            "section_id",
            name="uq_evidence_claim_document_section",
        ),
        Index("ix_evidence_records_claim_stance", "claim_id", "stance"),
        Index("ix_evidence_records_review", "verification_status", "is_active"),
    )

    claim_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("knowledge_claims.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )

    # --- where the evidence comes from ---------------------------------
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("knowledge_sources.id", ondelete="SET NULL"), index=True
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("source_documents.id", ondelete="SET NULL"), index=True
    )
    section_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("document_sections.id", ondelete="SET NULL")
    )
    research_study_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("research_studies.id", ondelete="SET NULL"), index=True
    )
    source_url: Mapped[str | None] = mapped_column(String(2048))
    page_number: Mapped[int | None] = mapped_column(Integer)
    section_reference: Mapped[str | None] = mapped_column(String(300))
    #: The verbatim passage relied upon. Without it a reviewer cannot check
    #: the claim against the source without re-reading the whole document.
    quoted_excerpt: Mapped[str | None] = mapped_column(Text)
    citation: Mapped[str | None] = mapped_column(Text)
    publication_date: Mapped[date | None] = mapped_column(Date)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)

    # --- what kind of evidence it is ------------------------------------
    evidence_class: Mapped[EvidenceClass] = mapped_column(
        Enum(EvidenceClass, native_enum=False, length=40),
        default=EvidenceClass.UNSOURCED,
        nullable=False,
        index=True,
    )
    #: Does this evidence support the claim, contradict it, or qualify it?
    stance: Mapped[EvidenceStance] = mapped_column(
        Enum(EvidenceStance, native_enum=False, length=20),
        default=EvidenceStance.SUPPORTS,
        nullable=False,
    )
    #: Transparent strength grade, set by a reviewer from stated factors --
    #: never derived from a model's confidence score.
    strength: Mapped[EvidenceStrength] = mapped_column(
        Enum(EvidenceStrength, native_enum=False, length=20),
        default=EvidenceStrength.UNGRADED,
        nullable=False,
    )
    #: The factors behind the strength grade, so the grade can be argued with.
    quality_factors: Mapped[dict] = mapped_column(JSONBType, default=dict)

    # --- who produced it, and how far it has been checked ----------------
    extraction_method: Mapped[str] = mapped_column(
        String(30), default="manual", nullable=False
    )  # manual | rules | ai
    model_provider: Mapped[str | None] = mapped_column(String(40))
    model_name: Mapped[str | None] = mapped_column(String(160))
    #: A model's own confidence. Recorded for diagnostics; it is explicitly
    #: NOT verification and never gates publication.
    model_confidence: Mapped[float | None] = mapped_column(Float)
    verification_status: Mapped[VerificationStatus] = mapped_column(
        Enum(VerificationStatus, native_enum=False, length=40),
        default=VerificationStatus.UNVERIFIED,
        nullable=False,
    )
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_notes: Mapped[str | None] = mapped_column(Text)

    #: Detaching sets this false rather than deleting the row, so the history
    #: of what was once relied upon survives.
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    detached_reason: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)

    events: Mapped[list[EvidenceEvent]] = relationship(
        back_populates="evidence",
        cascade="all, delete-orphan",
        order_by="EvidenceEvent.created_at",
    )


class EvidenceEvent(Base, UUIDPrimaryKeyMixin):
    """Append-only history of one evidence record. Never updated or deleted."""

    __tablename__ = "evidence_events"

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    evidence_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("evidence_records.id", ondelete="CASCADE"), index=True, nullable=False
    )
    #: attached | detached | verified | rejected | regraded | reattached
    action: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    actor_label: Mapped[str | None] = mapped_column(String(320))
    from_status: Mapped[str | None] = mapped_column(String(40))
    to_status: Mapped[str | None] = mapped_column(String(40))
    notes: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONBType, default=dict)

    evidence: Mapped[EvidenceRecord] = relationship(back_populates="events")


class ClaimRevision(Base, UUIDPrimaryKeyMixin):
    """A snapshot of a claim's substance at one point in time.

    Written whenever the statement, values, units or applicability change, so
    an approved recommendation can always be matched to the exact wording a
    reviewer signed off.
    """

    __tablename__ = "claim_revisions"
    __table_args__ = (
        UniqueConstraint("claim_id", "revision", name="uq_claim_revision"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    claim_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("knowledge_claims.id", ondelete="CASCADE"), index=True, nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Full field snapshot, so a revision stays readable even if the live
    #: claim is later restructured.
    snapshot: Mapped[dict] = mapped_column(JSONBType, default=dict)
    #: Which fields changed relative to the previous revision.
    changed_fields: Mapped[list] = mapped_column(JSONBType, default=list)
    change_reason: Mapped[str | None] = mapped_column(Text)
    verification_status: Mapped[str | None] = mapped_column(String(40))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    actor_label: Mapped[str | None] = mapped_column(String(320))
