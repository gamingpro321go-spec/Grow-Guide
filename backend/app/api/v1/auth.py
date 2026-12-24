"""Authentication and account management."""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import TokenResponse, UserCreate, UserRead
from app.auth import totp as totp_service
from app.auth.dependencies import client_fingerprint, get_current_user, require_admin
from app.auth.security import (
    WeakPasswordError,
    create_access_token,
    hash_password,
    verify_password,
)
from app.core.config import settings
from app.database.models import User, UserRole
from app.database.session import get_db
from app.services import audit

router = APIRouter(prefix="/auth", tags=["auth"])


class SignupRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    full_name: str | None = Field(default=None, max_length=200)
    password: str = Field(min_length=8, max_length=200)


class ApproveUserRequest(BaseModel):
    role: UserRole = UserRole.VIEWER


class TotpCodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=12)


class SignupTotpVerifyRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    code: str = Field(min_length=6, max_length=12)


class TotpResetPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    totp_code: str = Field(min_length=6, max_length=12)
    new_password: str = Field(min_length=8, max_length=200)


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

    if user is None or not password_ok:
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

    if not user.is_active:
        if totp_service.is_pending_approval(user.email):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your account is pending administrator approval. Please wait for an admin to approve your access.",
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is currently disabled. Contact an administrator.",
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


# --- Public Sign-Up (requires admin approval) -------------------------------


@router.post("/signup", status_code=status.HTTP_201_CREATED)
def signup(
    payload: SignupRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    """Create a new account that waits for administrator approval before login."""
    email = payload.email.strip().lower()
    if "@" not in email:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Please enter a valid email address.",
        )
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That email is already registered.",
        )
    try:
        hashed = hash_password(payload.password)
    except WeakPasswordError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    user = User(
        email=email,
        full_name=(payload.full_name or "").strip() or None,
        hashed_password=hashed,
        role=UserRole.VIEWER,
        is_active=False,
    )
    db.add(user)
    db.flush()
    totp_service.mark_pending_approval(email)
    secret = totp_service.generate_totp_secret()
    totp_service.set_user_totp(str(user.id), secret, enabled=False)
    otpauth_uri = totp_service.provisioning_uri(secret, user.email)

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="auth.signup_requested",
        entity_type="user",
        entity_id=user.id,
        summary=f"New account requested by {user.email} (awaiting admin approval + TOTP setup)",
        ip_address=ip,
        user_agent=user_agent,
    )
    db.commit()
    return {
        "status": "pending_approval",
        "email": user.email,
        "totp_secret": secret,
        "otpauth_uri": otpauth_uri,
        "message": "Account created! Add the TOTP secret below to your authenticator app, then wait for administrator approval.",
    }


@router.post("/signup/verify-totp")
def signup_verify_totp(
    payload: SignupTotpVerifyRequest,
    db: Session = Depends(get_db),
) -> dict:
    """Confirm the 6-digit TOTP code right after initial signup."""
    email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No account found for that email.",
        )
    entry = totp_service.get_user_totp(str(user.id))
    if not entry or not entry.get("secret"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No TOTP secret found for this account.",
        )
    if not totp_service.verify_totp(entry["secret"], payload.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid 6-digit code. Check your authenticator app and try again.",
        )
    totp_service.set_user_totp(str(user.id), entry["secret"], enabled=True)
    return {
        "verified": True,
        "message": "TOTP authenticator verified! Your account is now waiting for administrator approval to sign in.",
    }


@router.get("/pending-approvals", response_model=list[UserRead])
def list_pending_approvals(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> list[UserRead]:
    """List accounts that signed up and are waiting for admin approval."""
    pending_emails = set(totp_service.list_pending_emails())
    if not pending_emails:
        return []
    users = db.scalars(
        select(User)
        .where(User.is_active.is_(False))
        .order_by(User.created_at.desc())
    ).all()
    return [UserRead.model_validate(u) for u in users if u.email.lower() in pending_emails]


@router.post("/users/{user_id}/approve", response_model=UserRead)
def approve_user(
    user_id: str,
    payload: ApproveUserRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> UserRead:
    import uuid as _uuid

    user = db.get(User, _uuid.UUID(user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    user.is_active = True
    user.role = payload.role
    totp_service.clear_pending_approval(user.email)

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="user.approved",
        actor=audit.user_actor(current_user),
        entity_type="user",
        entity_id=user.id,
        summary=f"Approved {user.email} with role {user.role.value}",
        payload={"role": user.role.value},
        ip_address=ip,
        user_agent=user_agent,
    )
    db.commit()
    return UserRead.model_validate(user)


@router.post("/users/{user_id}/reject")
def reject_user(
    user_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> dict:
    import uuid as _uuid

    user = db.get(User, _uuid.UUID(user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    email = user.email
    totp_service.clear_pending_approval(email)
    db.delete(user)

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="user.rejected",
        actor=audit.user_actor(current_user),
        summary=f"Rejected and removed pending signup {email}",
        ip_address=ip,
        user_agent=user_agent,
    )
    db.commit()
    return {"status": "rejected", "email": email}


# --- TOTP Setup & Forgot Password Reset -------------------------------------


@router.get("/totp/status")
def totp_status(current_user: User = Depends(get_current_user)) -> dict:
    entry = totp_service.get_user_totp(str(current_user.id))
    return {"enabled": bool(entry and entry.get("enabled"))}


@router.post("/totp/setup")
def totp_setup(current_user: User = Depends(get_current_user)) -> dict:
    secret = totp_service.generate_totp_secret()
    totp_service.set_user_totp(str(current_user.id), secret, enabled=False)
    uri = totp_service.provisioning_uri(secret, current_user.email)
    return {
        "secret": secret,
        "otpauth_uri": uri,
        "issuer": "GrowGuide Foundry",
        "email": current_user.email,
    }


@router.post("/totp/enable")
def totp_enable(
    payload: TotpCodeRequest,
    current_user: User = Depends(get_current_user),
) -> dict:
    entry = totp_service.get_user_totp(str(current_user.id))
    if not entry or not entry.get("secret"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Call /auth/totp/setup first to generate a secret.",
        )
    if not totp_service.verify_totp(entry["secret"], payload.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid 6-digit authenticator code. Check your app clock and try again.",
        )
    totp_service.set_user_totp(str(current_user.id), entry["secret"], enabled=True)
    return {"enabled": True, "message": "TOTP authenticator enabled for password resets."}


@router.post("/forgot-password/totp")
def reset_password_with_totp(
    payload: TotpResetPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    """Reset a forgotten password using a 6-digit TOTP authenticator code (no email/SMS OTP)."""
    email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No account found for that email.",
        )
    entry = totp_service.get_user_totp(str(user.id))
    if not entry or not entry.get("enabled") or not entry.get("secret"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="TOTP is not enabled on this account yet. Ask an administrator to reset your password or enable TOTP in Settings.",
        )
    if not totp_service.verify_totp(entry["secret"], payload.totp_code):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid 6-digit TOTP code.",
        )
    try:
        user.hashed_password = hash_password(payload.new_password)
    except WeakPasswordError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="auth.password_reset_totp",
        actor=audit.user_actor(user),
        entity_type="user",
        entity_id=user.id,
        summary=f"Password reset via TOTP for {user.email}",
        ip_address=ip,
        user_agent=user_agent,
    )
    db.commit()
    return {"status": "ok", "message": "Password updated successfully. You can now sign in."}
