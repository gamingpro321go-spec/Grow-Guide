"""Admin endpoints for reviewing mobile user submissions."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import require_capability
from app.auth.roles import Capability
from app.database.models import User, UserSubmission
from app.database.session import get_db
from app.services import audit

router = APIRouter(prefix="/submissions", tags=["submissions"])

VALID_STATUSES = ("pending", "reviewed", "accepted", "rejected")


class SubmissionReviewRequest(BaseModel):
    status: Literal["pending", "reviewed", "accepted", "rejected"]
    reviewer_notes: str | None = Field(default=None, max_length=2000)


def _serialise(row: UserSubmission) -> dict:
    return {
        "id": str(row.id),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "submission_type": row.submission_type,
        "crop_or_subject": row.crop_or_subject,
        "title": row.title,
        "details": row.details,
        "region": row.region,
        "language_code": row.language_code,
        "reporter_name": row.reporter_name,
        "status": row.status,
        "reviewer_notes": row.reviewer_notes,
        "reviewed_by_id": str(row.reviewed_by_id) if row.reviewed_by_id else None,
        "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
        "client_app_version": row.client_app_version,
        "metadata": row.metadata_json or {},
    }


@router.get("")
def list_submissions(
    status_filter: str | None = Query(default=None, alias="status"),
    submission_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(require_capability(Capability.VIEW)),
) -> dict:
    stmt = select(UserSubmission).order_by(UserSubmission.created_at.desc())
    if status_filter:
        if status_filter not in VALID_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unknown status {status_filter!r}.",
            )
        stmt = stmt.where(UserSubmission.status == status_filter)
    if submission_type:
        stmt = stmt.where(UserSubmission.submission_type == submission_type)

    rows = db.scalars(stmt.limit(limit)).all()
    counts_rows = db.execute(
        select(UserSubmission.status, func.count()).group_by(UserSubmission.status)
    ).all()
    counts = {str(s): int(c) for s, c in counts_rows}
    return {
        "items": [_serialise(r) for r in rows],
        "total": sum(counts.values()),
        "by_status": counts,
    }


@router.patch("/{submission_id}")
def review_submission(
    submission_id: uuid.UUID,
    payload: SubmissionReviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_capability(Capability.REVIEW)),
) -> dict:
    row = db.get(UserSubmission, submission_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Submission not found.",
        )

    previous_status = row.status
    row.status = payload.status
    if payload.reviewer_notes is not None:
        row.reviewer_notes = payload.reviewer_notes.strip() or None
    row.reviewed_by_id = current_user.id
    row.reviewed_at = datetime.now(UTC)

    audit.record(
        db,
        action="submission.reviewed",
        actor=audit.user_actor(current_user),
        entity_type="user_submission",
        entity_id=row.id,
        summary=f"Submission {row.title!r}: {previous_status} -> {row.status}",
    )
    db.commit()
    db.refresh(row)
    return _serialise(row)
