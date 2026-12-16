"""Audit logging.

Every state-changing administrative action writes one append-only row. The
audit trail is required by the permission model: we must always be able to
show who registered a source, who recorded a permission, and who approved or
published knowledge.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.database.models import AuditLog, User


def record(
    db: Session,
    *,
    action: str,
    actor: User | None = None,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    summary: str | None = None,
    payload: dict[str, Any] | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    outcome: str = "success",
) -> AuditLog:
    """Append an audit row. The caller owns the transaction."""
    entry = AuditLog(
        created_at=datetime.now(UTC),
        actor_id=actor.id if actor else None,
        actor_email=actor.email if actor else None,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        summary=summary,
        payload=payload or {},
        ip_address=ip_address,
        user_agent=(user_agent or "")[:400] or None,
        outcome=outcome,
    )
    db.add(entry)
    db.flush()
    return entry
