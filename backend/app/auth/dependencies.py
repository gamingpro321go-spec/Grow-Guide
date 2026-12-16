"""Authentication and role-based access control dependencies."""
from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.security import decode_access_token
from app.core.config import settings
from app.database.models import User, UserRole
from app.database.session import get_db

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.api_v1_prefix}/auth/login", auto_error=False
)

CREDENTIALS_EXCEPTION = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not authenticated",
    headers={"WWW-Authenticate": "Bearer"},
)


def get_current_user(
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    if not token:
        raise CREDENTIALS_EXCEPTION
    try:
        payload = decode_access_token(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token: {type(exc).__name__}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    try:
        user_id = uuid.UUID(str(payload.get("sub")))
    except (TypeError, ValueError) as exc:
        raise CREDENTIALS_EXCEPTION from exc

    user = db.scalar(select(User).where(User.id == user_id))
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User is inactive or no longer exists",
        )
    return user


def require_roles(*roles: UserRole) -> Callable[[User], User]:
    """Dependency factory enforcing that the caller holds one of ``roles``."""
    allowed: frozenset[UserRole] = frozenset(roles)

    def _dependency(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Role {current_user.role.value!r} may not perform this action. "
                    f"Required: {sorted(r.value for r in allowed)}."
                ),
            )
        return current_user

    return _dependency


# Administrators manage sources, permissions, AI configuration and publishing.
require_admin = require_roles(UserRole.ADMIN)
# Reviewers may work the review queue; admins may too.
require_reviewer = require_roles(
    UserRole.ADMIN, UserRole.REVIEWER, UserRole.SUBJECT_MATTER_REVIEWER
)
# High-risk veterinary / agro-chemical approvals.
require_subject_matter_expert = require_roles(UserRole.SUBJECT_MATTER_REVIEWER)
# Any authenticated account.
require_any_user = require_roles(*UserRole)


def client_fingerprint(request: Request) -> tuple[str | None, str | None]:
    """Best-effort (ip, user-agent) for the audit log."""
    forwarded = request.headers.get("x-forwarded-for")
    ip = forwarded.split(",")[0].strip() if forwarded else (
        request.client.host if request.client else None
    )
    return ip, request.headers.get("user-agent")


def roles_display(roles: Iterable[UserRole]) -> str:
    return ", ".join(sorted(r.value for r in roles))
