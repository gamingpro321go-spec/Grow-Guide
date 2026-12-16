"""Storage and infrastructure endpoints.

Uploads and downloads are BACKEND-ONLY: the browser never receives the
Supabase secret key and never talks to Supabase directly. A client either
streams an object through this authenticated API, or receives a short-lived
signed URL minted server-side for a single object.

Every write of source-derived material passes through
:class:`app.storage.service.StorageService`, which re-evaluates the owning
source's permission ledger first. There is no endpoint that stores a document
for a source lacking the required grant.
"""
from __future__ import annotations

import uuid

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.auth.dependencies import client_fingerprint, require_admin, require_any_user
from app.core.config import settings
from app.database.models import KnowledgeSource, User
from app.database.session import get_db
from app.services import audit
from app.services.health import configuration_report, database_health, storage_health
from app.storage import (
    Bucket,
    ContentTypeNotAllowedError,
    ObjectNotFoundError,
    ObjectTooLargeError,
    StorageError,
    StoragePermissionError,
    UnsafeObjectKeyError,
    bucket_reference,
    get_storage,
    source_object_key,
    validate_key,
)

router = APIRouter(tags=["storage"])


def _bucket_or_404(name: str) -> Bucket:
    try:
        return Bucket(name)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"Unknown bucket {name!r}. Configured buckets: "
                f"{sorted(b.value for b in Bucket)}"
            ),
        ) from exc


def _source_or_404(db: Session, source_id: uuid.UUID) -> KnowledgeSource:
    source = db.get(KnowledgeSource, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    return source


# --- Health and configuration --------------------------------------------


@router.get("/health/database", response_model=dict)
def database_health_endpoint(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> dict:
    """Prove the database connection with a real round-trip."""
    return database_health(db).as_dict()


@router.get("/health/storage", response_model=dict)
def storage_health_endpoint(_: User = Depends(require_any_user)) -> dict:
    """Prove storage connectivity and verify all four buckets."""
    return storage_health().as_dict()


@router.get("/health/detailed", response_model=dict)
def detailed_health(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> dict:
    """Combined database, storage and configuration status.

    Authenticated: it reports host names, bucket names and which credentials
    are configured, which is more than an unauthenticated probe should reveal.
    """
    checks = [database_health(db), storage_health()]
    config = configuration_report()
    return {
        "ok": all(check.ok for check in checks) and config["ok"],
        "environment": settings.environment,
        "checks": [check.as_dict() for check in checks],
        "configuration": config,
    }


@router.get("/config/check", response_model=dict)
def configuration_check(_: User = Depends(require_any_user)) -> dict:
    """Which environment variables are set. Never returns a secret value."""
    return configuration_report()


@router.get("/storage/buckets", response_model=dict)
def list_buckets(_: User = Depends(require_any_user)) -> dict:
    """The configured buckets, their policies and their live state."""
    health = storage_health()
    return {
        "backend": health.info.get("backend", settings.storage_backend),
        "ok": health.ok,
        "detail": health.detail,
        "buckets": bucket_reference(),
        "live": health.info.get("buckets", {}),
    }


# --- Objects --------------------------------------------------------------


@router.post(
    "/storage/sources/{source_id}/objects",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
)
async def upload_source_object(
    source_id: uuid.UUID,
    request: Request,
    bucket: str = Form(..., description="Target bucket name."),
    kind: str = Form(..., max_length=40, description="Logical grouping, e.g. 'documents'."),
    file: UploadFile = File(...),
    upsert: bool = Form(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> dict:
    """Store a file belonging to a source, if the permission ledger allows it.

    The permission check runs before any byte is written. A source that holds
    only ``discovery_allowed`` cannot have a document stored: the request is
    refused with 403 and the refusal is audited.
    """
    source = _source_or_404(db, source_id)
    target = _bucket_or_404(bucket)

    data = await file.read()
    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="The uploaded file is empty"
        )

    try:
        key = source_object_key(source, kind=kind, name=file.filename or "object")
    except UnsafeObjectKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    ip, user_agent = client_fingerprint(request)
    try:
        write = get_storage().put_source_object(
            db,
            bucket=target,
            source=source,
            key=key,
            data=data,
            content_type=file.content_type or "application/octet-stream",
            actor=audit.user_actor(current_user),
            upsert=upsert,
        )
    except StoragePermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
            headers={"X-Permission-Status": exc.decision.status.value},
        ) from exc
    except FileExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ContentTypeNotAllowedError as exc:
        # The caller sent a type this bucket does not accept: a client error,
        # not an upstream failure.
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(exc)
        ) from exc
    except ObjectTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(exc)
        ) from exc
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc

    _ = (ip, user_agent)  # already captured on the audit row by the service
    stored = write.object
    return {
        "bucket": stored.bucket,
        "key": stored.key,
        "size": stored.size,
        "content_type": stored.content_type,
        "checksum_sha256": stored.checksum_sha256,
        "capability_required": write.capability.value if write.capability else None,
    }


@router.get("/storage/objects/{bucket}/{key:path}")
def download_object(
    bucket: str,
    key: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> Response:
    """Stream an object through the API.

    The bytes pass through the authenticated backend; the client never holds a
    storage credential and the bucket stays private.
    """
    target = _bucket_or_404(bucket)
    try:
        validate_key(key)
        data = get_storage().get(target, key)
    except UnsafeObjectKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except ObjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    _ = db
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{key.rsplit("/", 1)[-1]}"',
            # Private material must not be cached by a proxy.
            "Cache-Control": "no-store, private",
        },
    )


@router.post("/storage/objects/{bucket}/{key:path}/signed-url", response_model=dict)
def create_signed_url(
    bucket: str,
    key: str,
    expires_in_seconds: int = Query(default=None, ge=10, le=3600),
    _: User = Depends(require_admin),
) -> dict:
    """Mint a short-lived download URL for ONE object.

    This is how a private bucket serves a client without being made public:
    the token covers a single object and expires. The storage credential is
    not part of the URL.
    """
    target = _bucket_or_404(bucket)
    ttl = expires_in_seconds or settings.supabase_signed_url_expiry_seconds
    try:
        validate_key(key)
        signed = get_storage().signed_url(target, key, expires_in_seconds=ttl)
    except UnsafeObjectKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except ObjectNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return {
        "url": signed.url,
        "bucket": signed.bucket,
        "key": signed.key,
        "expires_in_seconds": signed.expires_in_seconds,
        "note": "Single-object, time-limited. The bucket itself remains private.",
    }


@router.get("/storage/sources/{source_id}/objects", response_model=dict)
def list_source_objects(
    source_id: uuid.UUID,
    bucket: str = Query(...),
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> dict:
    """List the objects stored for one source in one bucket."""
    source = _source_or_404(db, source_id)
    target = _bucket_or_404(bucket)
    try:
        objects = get_storage().list_for_source(target, source.id, limit=limit)
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return {
        "bucket": target.value,
        "source_id": str(source.id),
        "items": [
            {
                "key": item.key,
                "size": item.size,
                "content_type": item.content_type,
                "last_modified": item.last_modified,
            }
            for item in objects
        ],
        "total": len(objects),
    }
