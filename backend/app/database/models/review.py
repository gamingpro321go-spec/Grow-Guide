"""Deduplication candidates, conflict records and the human review queue."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.database.models.enums import DuplicateMethod, ReviewState, RiskLevel
from app.database.types import GUID, JSONBType


class DuplicateCandidate(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A suspected duplicate pair. Never merged automatically."""

    __tablename__ = "duplicate_candidates"

    entity_type: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    left_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    right_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    method: Mapped[DuplicateMethod] = mapped_column(
        Enum(DuplicateMethod, native_enum=False, length=40), nullable=False
    )
    similarity: Mapped[float | None] = mapped_column(Float)
    details: Mapped[dict] = mapped_column(JSONBType, default=dict)
    resolution: Mapped[str | None] = mapped_column(String(40))  # merged | distinct | pending
    resolved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)


class ConflictRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Two claims that genuinely contradict under the SAME conditions.

    Claims whose applicability conditions differ are not conflicts and are
    both retained; only genuine contradictions reach this table, and they are
    always routed to human review.
    """

    __tablename__ = "conflict_records"

    left_claim_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("knowledge_claims.id", ondelete="CASCADE"), index=True, nullable=False
    )
    right_claim_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("knowledge_claims.id", ondelete="CASCADE"), index=True, nullable=False
    )
    conflict_type: Mapped[str] = mapped_column(String(60), nullable=False)
    # Which applicability dimensions matched and which differed.
    comparison: Mapped[dict] = mapped_column(JSONBType, default=dict)
    severity: Mapped[RiskLevel] = mapped_column(
        Enum(RiskLevel, native_enum=False, length=20), default=RiskLevel.MODERATE, nullable=False
    )
    resolution: Mapped[str | None] = mapped_column(String(60))
    resolution_notes: Mapped[str | None] = mapped_column(Text)
    resolved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReviewQueueItem(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "review_queue"

    record_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("knowledge_records.id", ondelete="CASCADE"), index=True
    )
    claim_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("knowledge_claims.id", ondelete="CASCADE"), index=True
    )
    duplicate_candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("duplicate_candidates.id", ondelete="CASCADE")
    )
    conflict_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("conflict_records.id", ondelete="CASCADE")
    )
    state: Mapped[ReviewState] = mapped_column(
        Enum(ReviewState, native_enum=False, length=40),
        default=ReviewState.PENDING,
        nullable=False,
        index=True,
    )
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    # Veterinary and agro-chemical items must be approved by a user holding
    # the subject_matter_reviewer role.
    requires_subject_matter_expert: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    assigned_to_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(300))
    notes: Mapped[str | None] = mapped_column(Text)
    decision_trail: Mapped[list] = mapped_column(JSONBType, default=list)
