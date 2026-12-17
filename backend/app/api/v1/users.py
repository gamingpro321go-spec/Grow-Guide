"""User and role administration.

Three rules this router exists to enforce, in order of how badly they would
hurt if broken:

1. **A password is never returned, echoed or logged.** Not in a response, not
   in an audit payload, not in an error message. The only thing recorded is
   that a reset happened and who did it.
2. **The last active administrator cannot be removed.** Deactivating them,
   demoting them or demoting yourself out of administration is refused, because
   recovering from it needs direct database access.
3. **Every role and activation change carries a stated reason**, because they
   are access-control decisions and "who widened this, and why" is the first
   question anyone asks afterwards.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    CapabilityDescriptionRead,
    RoleCapabilityRead,
    RoleMatrixResponse,
    UserListResponse,
    UserPasswordResetRequest,
    UserRead,
    UserUpdateRequest,
)
from app.auth.dependencies import client_fingerprint, require_admin, require_any_user
from app.auth.roles import (
    CAPABILITY_DESCRIPTIONS,
    Capability,
    capabilities_for,
    role_has,
    roles_with,
)
from app.auth.security import WeakPasswordError, hash_password
from app.database.models import User, UserRole
from app.database.session import get_db
from app.services import audit

router = APIRouter(prefix="/users", tags=["users"])

ROLE_LABELS: dict[UserRole, str] = {
    UserRole.ADMIN: "Administrator",
    UserRole.DATA_COLLECTOR: "Data collector",
    UserRole.PERMISSION_OFFICER: "Permission officer",
    UserRole.REVIEWER: "Reviewer",
    UserRole.SUBJECT_MATTER_REVIEWER: "Subject-matter reviewer",
    UserRole.PUBLISHER: "Publisher",
    UserRole.VIEWER: "Viewer",
}

ROLE_DESCRIPTIONS: dict[UserRole, str] = {
    UserRole.ADMIN: (
        "Manages accounts, roles and system configuration. Notably does NOT "
        "hold high-risk review: an administrator is not a veterinary or "
        "agro-chemical authority."
    ),
    UserRole.DATA_COLLECTOR: (
        "Registers sources and runs collection. Cannot grant permission to use "
        "a source, approve knowledge or publish."
    ),
    UserRole.PERMISSION_OFFICER: (
        "Records source permissions and their legal basis. Held apart from "
        "collection so whoever wants the data is not the one deciding it may "
        "be taken."
    ),
    UserRole.REVIEWER: "Works the review queue and approves ordinary knowledge.",
    UserRole.SUBJECT_MATTER_REVIEWER: (
        "Additionally approves veterinary and agro-chemical recommendations, "
        "where a wrong dose causes real harm. Requires a recorded "
        "qualification."
    ),
    UserRole.PUBLISHER: (
        "Releases approved knowledge as a package. Cannot approve the "
        "knowledge it releases."
    ),
    UserRole.VIEWER: "Read-only.",
}


def _load_user(db: Session, user_id: uuid.UUID) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    return user


def _active_admins(db: Session, *, excluding: uuid.UUID | None = None) -> int:
    conditions = [User.role == UserRole.ADMIN, User.is_active.is_(True)]
    if excluding is not None:
        conditions.append(User.id != excluding)
    return db.scalar(select(func.count()).select_from(User).where(*conditions)) or 0


def _user_read(user: User) -> UserRead:
    read = UserRead.model_validate(user)
    read.capabilities = sorted(c.value for c in capabilities_for(user.role))
    return read


def _guard_last_admin(db: Session, user: User, *, action: str) -> None:
    """Refuse anything that would leave no active administrator.

    Recovering from an empty admin set needs direct database access, so this
    is blocked rather than warned about.
    """
    if user.role is not UserRole.ADMIN or not user.is_active:
        return
    if _active_admins(db, excluding=user.id) == 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Refusing to {action}: this is the only active administrator, "
                "and removing it would leave the platform with no one able to "
                "manage accounts. Promote another administrator first."
            ),
        )


# --- the role table -------------------------------------------------------


@router.get("/roles", response_model=RoleMatrixResponse)
def get_role_matrix(
    db: Session = Depends(get_db), _: User = Depends(require_any_user)
) -> RoleMatrixResponse:
    """The access-control table, generated from ``app.auth.roles``.

    Served rather than duplicated in the dashboard, so a screen cannot offer a
    button the API will refuse.
    """
    counts = {
        row[0]: row[1]
        for row in db.execute(
            select(User.role, func.count())
            .where(User.is_active.is_(True))
            .group_by(User.role)
        ).all()
    }
    return RoleMatrixResponse(
        roles=[
            RoleCapabilityRead(
                role=role.value,
                label=ROLE_LABELS[role],
                description=ROLE_DESCRIPTIONS[role],
                capabilities=sorted(c.value for c in capabilities_for(role)),
                missing=sorted(
                    c.value for c in Capability if c not in capabilities_for(role)
                ),
                users=counts.get(role, 0),
            )
            for role in UserRole
        ],
        capabilities=[
            CapabilityDescriptionRead(
                capability=capability.value,
                description=CAPABILITY_DESCRIPTIONS[capability],
                roles=sorted(r.value for r in roles_with(capability)),
            )
            for capability in Capability
        ],
        notes=[
            "Roles separate different kinds of act, not seniority. No role "
            "implies another, so a collector never acquires the ability to "
            "grant itself permission to collect.",
            "Administrators do not hold high-risk review. Veterinary and "
            "agro-chemical approvals require a subject-matter reviewer with a "
            "recorded qualification, and an administrator cannot grant that to "
            "themselves by changing their own role without it being audited.",
            "Approving knowledge and publishing it are separate capabilities, "
            "so releasing a package is a distinct, attributable act.",
        ],
    )


# --- the signed-in account ------------------------------------------------
#
# Declared BEFORE /{user_id}. FastAPI matches in declaration order, and
# "me" is not a UUID, so these would otherwise be swallowed by the
# parameterised route and fail validation with a 422.


@router.get("/me/capabilities", response_model=list[str])
def get_my_capabilities(current_user: User = Depends(require_any_user)) -> list[str]:
    """What the signed-in account may do. Used to hide unusable controls."""
    return sorted(c.value for c in capabilities_for(current_user.role))


@router.get("/me/can/{capability}", response_model=dict)
def can_i(
    capability: str,
    current_user: User = Depends(require_any_user),
) -> dict:
    """Whether the signed-in account holds one capability."""
    try:
        parsed = Capability(capability)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"{capability!r} is not a capability. Known: "
                f"{sorted(c.value for c in Capability)}."
            ),
        ) from exc
    allowed = role_has(current_user.role, parsed)
    return {
        "capability": parsed.value,
        "allowed": allowed,
        "role": current_user.role.value,
        "roles_that_hold_it": sorted(r.value for r in roles_with(parsed)),
    }


# --- accounts -------------------------------------------------------------


@router.get("", response_model=UserListResponse)
def list_users(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
    role: UserRole | None = Query(default=None),
    is_active: bool | None = Query(default=None),
) -> UserListResponse:
    conditions = []
    if role is not None:
        conditions.append(User.role == role)
    if is_active is not None:
        conditions.append(User.is_active.is_(is_active))

    users = db.scalars(
        select(User).where(*conditions).order_by(User.created_at)
    ).all()
    total = db.scalar(select(func.count()).select_from(User).where(*conditions)) or 0
    return UserListResponse(
        items=[_user_read(u) for u in users],
        total=total,
        active_admins=_active_admins(db),
    )


@router.get("/{user_id}", response_model=UserRead)
def get_user(
    user_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> UserRead:
    return _user_read(_load_user(db, user_id))


@router.patch("/{user_id}", response_model=UserRead)
def update_user(
    user_id: uuid.UUID,
    payload: UserUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> UserRead:
    """Change a user's name, role, qualification or activation.

    Passwords are not touched here. A role or activation change needs a stated
    reason, and nothing may leave the platform without an active administrator.
    """
    user = _load_user(db, user_id)
    changes: dict[str, dict] = {}

    if payload.role is not None and payload.role is not user.role:
        if user.role is UserRole.ADMIN:
            _guard_last_admin(db, user, action="change this user's role")
        if (
            payload.role is UserRole.SUBJECT_MATTER_REVIEWER
            and not (payload.qualification or user.qualification)
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "A subject-matter reviewer approves veterinary and "
                    "agro-chemical recommendations, so a professional "
                    "qualification must be recorded first."
                ),
            )
        changes["role"] = {"from": user.role.value, "to": payload.role.value}
        user.role = payload.role

    if payload.is_active is not None and payload.is_active is not user.is_active:
        if payload.is_active is False:
            _guard_last_admin(db, user, action="deactivate this user")
        changes["is_active"] = {"from": user.is_active, "to": payload.is_active}
        user.is_active = payload.is_active

    if payload.full_name is not None and payload.full_name != user.full_name:
        changes["full_name"] = {"from": user.full_name, "to": payload.full_name}
        user.full_name = payload.full_name

    if payload.qualification is not None and payload.qualification != user.qualification:
        # The value itself is recorded: a registration number is the evidence
        # for a high-risk approval, not a secret.
        changes["qualification"] = {
            "from": user.qualification,
            "to": payload.qualification,
        }
        user.qualification = payload.qualification

    if not changes:
        return _user_read(user)

    db.flush()
    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="user.updated",
        actor=current_user,
        entity_type="user",
        entity_id=user.id,
        summary=f"{user.email}: {', '.join(changes)} — {payload.reason}",
        payload={"changes": changes, "reason": payload.reason},
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    db.refresh(user)
    return _user_read(user)


@router.post("/{user_id}/password", response_model=dict)
def reset_password(
    user_id: uuid.UUID,
    payload: UserPasswordResetRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> dict:
    """Set a new password for an account.

    The response confirms that a reset happened and nothing more. The password
    itself appears in no response, no audit payload and no log line.
    """
    user = _load_user(db, user_id)
    try:
        user.hashed_password = hash_password(payload.new_password)
    except WeakPasswordError as exc:
        # The exception message describes the policy, never the password.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    db.flush()
    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="user.password_reset",
        actor=current_user,
        entity_type="user",
        entity_id=user.id,
        summary=f"Password reset for {user.email} — {payload.reason}",
        # Deliberately carries no credential material of any kind.
        payload={"reason": payload.reason},
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    return {
        "user_id": str(user.id),
        "email": user.email,
        "reset": True,
        "notice": (
            "The new password was hashed and stored. It is not returned here, "
            "recorded in the audit payload, or written to any log."
        ),
    }


@router.get("/{user_id}/capabilities", response_model=list[str])
def get_user_capabilities(
    user_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> list[str]:
    """What this account may actually do, derived from its role."""
    user = _load_user(db, user_id)
    return sorted(c.value for c in capabilities_for(user.role))
