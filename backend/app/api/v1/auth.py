"""Authentication and account management."""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import TokenResponse, UserCreate, UserRead
from app.auth.dependencies import client_fingerprint, get_current_user, require_admin
from app.auth.security import (
    WeakPasswordError,
    create_access_token,
    hash_password,
    verify_password,
)
from app.core.config import settings
from app.database.models import User
from app.database.session import get_db
from app.services import audit

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
) -> TokenResponse:
    ip, user_agent = client_fingerprint(request)
    user = db.scalar(select(User).where(User.email == form.username.strip().lower()))

    # Always run a hash comparison so a missing account and a wrong password
    # take comparable time.
    stored = user.hashed_password if user else "$2b$12$" + "x" * 53
    password_ok = verify_password(form.password, stored)

    if user is None or not password_ok or not user.is_active:
        audit.record(
            db,
            action="auth.login_failed",
            summary=f"Failed login for {form.username!r}",
            ip_address=ip,
            user_agent=user_agent,
            outcome="failure",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user.last_login_at = datetime.now(UTC)
    audit.record(
        db,
        action="auth.login",
        actor=audit.user_actor(user),
        entity_type="user",
        entity_id=user.id,
        summary=f"{user.email} signed in",
        ip_address=ip,
        user_agent=user_agent,
    )
    token = create_access_token(user.id, role=user.role.value, email=user.email)
    return TokenResponse(
        access_token=token,
        expires_in_minutes=settings.access_token_expire_minutes,
        user=UserRead.model_validate(user),
    )


@router.get("/me", response_model=UserRead)
def read_me(current_user: User = Depends(get_current_user)) -> UserRead:
    return UserRead.model_validate(current_user)


@router.get("/users", response_model=list[UserRead])
def list_users(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> list[UserRead]:
    users = db.scalars(select(User).order_by(User.created_at)).all()
    return [UserRead.model_validate(u) for u in users]


@router.post("/users", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> UserRead:
    email = payload.email.strip().lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="That email is already registered"
        )
    try:
        hashed = hash_password(payload.password)
    except WeakPasswordError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    user = User(
        email=email,
        full_name=payload.full_name,
        hashed_password=hashed,
        role=payload.role,
        qualification=payload.qualification,
        is_active=True,
    )
    db.add(user)
    db.flush()

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="user.created",
        actor=audit.user_actor(current_user),
        entity_type="user",
        entity_id=user.id,
        summary=f"Created {user.email} with role {user.role.value}",
        payload={"role": user.role.value},
        ip_address=ip,
        user_agent=user_agent,
    )
    return UserRead.model_validate(user)
