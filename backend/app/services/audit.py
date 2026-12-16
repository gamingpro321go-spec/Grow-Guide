"""Audit logging.

Every state-changing administrative action writes one append-only row. The
audit trail is required by the permission model: we must always be able to
show who registered a source, who recorded a permission, and who approved or
published knowledge.

Actor attribution
-----------------
Every row records an :class:`Actor`, and every row therefore says what kind of
principal acted:

* :func:`user_actor` -- a signed-in human (API request, or a CLI invocation
  that named an existing account with ``--actor-email``);
* :func:`cli_actor` -- an operator at the command line who did not name an
  account;
* :func:`system_actor` -- automated work with no human trigger.

A ``cli`` or ``system`` row keeps ``actor_id`` NULL deliberately. An identity
is never fabricated for an automated action; instead ``actor_label`` names the
command or component that ran, which is the honest answer to "who did this?".
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.database.models import AuditLog, User

#: Permitted ``actor_type`` values.
ACTOR_TYPES = ("user", "cli", "system")


class AppendOnlyViolation(RuntimeError):
    """Raised when something tries to modify or delete an audit row."""


@dataclass(frozen=True)
class Actor:
    """Who (or what) performed an audited action."""

    actor_type: str
    user: User | None = None
    label: str | None = None

    def __post_init__(self) -> None:
        if self.actor_type not in ACTOR_TYPES:
            raise ValueError(
                f"actor_type must be one of {ACTOR_TYPES}, got {self.actor_type!r}"
            )
        if self.actor_type == "user" and self.user is None:
            raise ValueError("a 'user' actor requires the User who acted")
        if self.actor_type != "user" and self.user is not None:
            raise ValueError(
                "only a 'user' actor may carry a User; automated actions must "
                "not borrow a human identity"
            )


def user_actor(user: User) -> Actor:
    """A signed-in human."""
    return Actor(actor_type="user", user=user)


def cli_actor(command: str) -> Actor:
    """An operator running the management CLI without naming an account."""
    return Actor(actor_type="cli", label=f"cli:{command}"[:120])


def system_actor(component: str) -> Actor:
    """Automated work: a worker, scheduler or background task."""
    return Actor(actor_type="system", label=f"system:{component}"[:120])


def resolve_actor(
    actor: Actor | User | None, *, default: Actor
) -> Actor:
    """Normalise the many shapes callers pass into one :class:`Actor`.

    Accepts an :class:`Actor`, a bare :class:`~app.database.models.User` (the
    shape every pre-existing call site uses) or ``None``, which falls back to
    ``default`` so an automated action is labelled rather than anonymous.
    """
    if isinstance(actor, Actor):
        return actor
    if isinstance(actor, User):
        return user_actor(actor)
    return default


def record(
    db: Session,
    *,
    action: str,
    actor: Actor | User | None = None,
    actor_default: Actor | None = None,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    summary: str | None = None,
    payload: dict[str, Any] | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    outcome: str = "success",
) -> AuditLog:
    """Append an audit row. The caller owns the transaction.

    Args:
        actor: The principal that acted. A :class:`User` is accepted directly.
        actor_default: Used when ``actor`` is ``None``; defaults to a generic
            ``system:unattributed`` actor so no row is ever left without a
            stated actor kind.
    """
    resolved = resolve_actor(
        actor, default=actor_default or system_actor("unattributed")
    )
    entry = AuditLog(
        created_at=datetime.now(UTC),
        actor_id=resolved.user.id if resolved.user else None,
        actor_email=resolved.user.email if resolved.user else None,
        actor_type=resolved.actor_type,
        actor_label=resolved.label,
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


def actor_display(entry: AuditLog) -> str:
    """How an audit row's actor should read in a UI or CLI listing."""
    if entry.actor_email:
        return entry.actor_email
    if entry.actor_label:
        return entry.actor_label
    return entry.actor_type or "system"


@event.listens_for(Session, "before_flush")
def enforce_append_only(session: Session, _flush_context, _instances) -> None:
    """Refuse any UPDATE or DELETE of an audit row.

    The append-only guarantee is part of the permission model: a trail that
    can be edited cannot evidence who authorised a collection. Rows are
    therefore immutable from the moment they are flushed, and removal is only
    possible by dropping the table.
    """
    for obj in session.dirty:
        if isinstance(obj, AuditLog) and session.is_modified(obj):
            raise AppendOnlyViolation(
                f"audit_logs is append-only; refusing to update row {obj.id}"
            )
    for obj in session.deleted:
        if isinstance(obj, AuditLog):
            raise AppendOnlyViolation(
                f"audit_logs is append-only; refusing to delete row {obj.id}"
            )
