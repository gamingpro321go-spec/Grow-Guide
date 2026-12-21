"""User submissions sent from the mobile Grow Guide app for admin review."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.database.types import GUID, JSONBType


class UserSubmission(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Field observation, unanswered question, or correction from a mobile user.

    Every submission starts in ``pending`` status and never enters the verified
    knowledge base automatically. An administrator or reviewer inspects it in
    the Foundry dashboard.
    """

    __tablename__ = "user_submissions"

    submission_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    crop_or_subject: Mapped[str | None] = mapped_column(String(160))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    details: Mapped[str] = mapped_column(Text, nullable=False)
    region: Mapped[str | None] = mapped_column(String(160))
    language_code: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    reporter_name: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(
        String(32), default="pending", nullable=False, index=True
    )
    reviewer_notes: Mapped[str | None] = mapped_column(Text)
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    client_app_version: Mapped[str | None] = mapped_column(String(32))
    metadata_json: Mapped[dict] = mapped_column(JSONBType, default=dict)
