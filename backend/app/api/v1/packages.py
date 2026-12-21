"""Package distribution API consumed by the GrowGuide Android application.

These endpoints are intentionally read-only and unauthenticated-by-design for
published packages: the APK must never hold an administrative key. Integrity
is established by the SHA-256 checksum and the detached signature in the
manifest, which the app verifies against a public key shipped in the build.

A package is built by app.packages.builder and published by
app.packages.publisher. These endpoints serve only what has actually been
published: an empty list means nothing has been built yet, never a placeholder.
"""
from __future__ import annotations

import tempfile
import uuid
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import (
    PackageBuildRequest,
    PackageExclusionRead,
    PackagePublishResponse,
    PackageRollbackRequest,
    PackageUnpublishRequest,
)
from app.auth.dependencies import client_fingerprint, require_publisher
from app.database.models import (
    KnowledgePackage,
    PackageStatus,
    PackageVersion,
    User,
)
from app.database.session import get_db
from app.packages.builder import PackageSpec
from app.packages.publisher import (
    PackagePublishError,
    build_and_publish,
    read_artefact,
    rollback_version,
    unpublish_version,
)
from app.packages.schema import PACKAGE_SCHEMA_VERSION
from app.services import audit
from app.storage import StorageError

router = APIRouter(prefix="/packages", tags=["packages"])

SCHEMA_VERSION = "1.0.0"


def _version_payload(package: KnowledgePackage, version: PackageVersion) -> dict:
    return {
        # ``package_key`` is the canonical identifier: it matches the database
        # column, the `meta` table inside the SQLite artefact, and the path
        # segment accepted by /manifest and /download. The GrowGuide Android
        # client keys its installed-package records on it.
        "package_key": package.package_key,
        # Retained alias. Older clients read `package_id`; both always carry
        # the same value, so neither can drift from the other.
        "package_id": package.package_key,
        "package_uuid": str(package.id),
        "display_name": package.display_name,
        "version": version.version,
        "schema_version": version.schema_version,
        "language": package.language,
        "region": package.region,
        "category": package.category,
        "created_at": version.built_at.isoformat() if version.built_at else None,
        "published_at": version.published_at.isoformat() if version.published_at else None,
        "record_count": version.record_count,
        "claim_count": version.claim_count,
        "byte_size": version.byte_size,
        "checksum_sha256": version.checksum_sha256,
        "signature": version.signature,
        "signature_algorithm": version.signature_algorithm,
        "signing_key_id": version.signing_key_id,
        "compatibility": version.compatibility,
        "source_manifest": version.source_manifest,
        "licence_manifest": version.licence_manifest,
        "download_url": f"/api/v1/packages/{package.package_key}/download",
        "versions_url": f"/api/v1/packages/{package.package_key}/versions",
    }


@router.get("")
def list_packages(
    db: Session = Depends(get_db),
    language: str | None = Query(default=None, max_length=16),
    region: str | None = Query(default=None, max_length=200),
) -> dict:
    """List packages that have at least one published version."""
    stmt = select(KnowledgePackage).where(KnowledgePackage.is_active.is_(True))
    if language:
        stmt = stmt.where(KnowledgePackage.language == language)
    if region:
        stmt = stmt.where(KnowledgePackage.region == region)

    items = []
    for package in db.scalars(stmt.order_by(KnowledgePackage.package_key)).all():
        current = db.scalar(
            select(PackageVersion).where(
                PackageVersion.package_id == package.id,
                PackageVersion.is_current.is_(True),
                PackageVersion.status == PackageStatus.PUBLISHED,
            )
        )
        if current is not None:
            items.append(_version_payload(package, current))

    return {
        "schema_version": SCHEMA_VERSION,
        "packages": items,
        "count": len(items),
        "note": (
            "Only validated, published versions are listed. An empty list means "
            "no package has been built and published yet, which is the correct "
            "state until a source records redistribution permission and its "
            "documents are approved."
        ),
    }


@router.get("/latest")
def latest_packages(
    db: Session = Depends(get_db),
    language: str | None = Query(default=None, max_length=16),
) -> dict:
    return list_packages(db=db, language=language, region=None)


def _resolve_package(db: Session, identifier: str) -> KnowledgePackage:
    package = db.scalar(
        select(KnowledgePackage).where(KnowledgePackage.package_key == identifier)
    )
    if package is None:
        try:
            package = db.get(KnowledgePackage, uuid.UUID(identifier))
        except (ValueError, TypeError):
            package = None
    if package is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Package not found")
    return package


@router.get("/{identifier}/manifest")
def get_manifest(identifier: str, db: Session = Depends(get_db)) -> dict:
    """Signed manifest for the current published version."""
    package = _resolve_package(db, identifier)
    version = db.scalar(
        select(PackageVersion).where(
            PackageVersion.package_id == package.id,
            PackageVersion.is_current.is_(True),
            PackageVersion.status == PackageStatus.PUBLISHED,
        )
    )
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This package has no published version yet",
        )
    return _version_payload(package, version)


@router.get("/{identifier}/versions")
def list_versions(identifier: str, db: Session = Depends(get_db)) -> dict:
    """Every version of a package, newest first.

    Lets the Android app see what it could roll back to, and lets an operator
    confirm an earlier artefact is still available before rolling back.
    """
    package = _resolve_package(db, identifier)
    versions = db.scalars(
        select(PackageVersion)
        .where(PackageVersion.package_id == package.id)
        .order_by(PackageVersion.built_at.desc())
    ).all()
    return {
        "package_id": package.package_key,
        "display_name": package.display_name,
        "versions": [
            {
                "version": v.version,
                "schema_version": v.schema_version,
                "status": v.status.value,
                "is_current": v.is_current,
                "record_count": v.record_count,
                "byte_size": v.byte_size,
                "checksum_sha256": v.checksum_sha256,
                "built_at": v.built_at.isoformat() if v.built_at else None,
                "published_at": v.published_at.isoformat() if v.published_at else None,
            }
            for v in versions
        ],
        "count": len(versions),
    }


@router.get("/{identifier}/download")
def download_package(identifier: str, db: Session = Depends(get_db)) -> Response:
    """Stream the current published SQLite artefact.

    Unauthenticated by design: a published package contains only
    redistributable, human-approved content, and the APK must never hold an
    administrative credential. The bucket itself stays private -- the bytes are
    streamed through this endpoint rather than via a bucket URL, so
    unpublishing a version actually stops serving it.

    The checksum is returned in a header as well as in the manifest, so a
    client can verify the download without a second request.
    """
    package = _resolve_package(db, identifier)
    version = db.scalar(
        select(PackageVersion).where(
            PackageVersion.package_id == package.id,
            PackageVersion.is_current.is_(True),
            PackageVersion.status == PackageStatus.PUBLISHED,
        )
    )
    if version is None or not version.sqlite_storage_key:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "No published artefact is available for this package. Build and "
                "publish one with 'python -m app.cli build-package'."
            ),
        )

    try:
        payload, _version = read_artefact(db, package_key=package.package_key)
    except PackagePublishError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except StorageError as exc:
        # The database says it exists but storage cannot produce it. That is an
        # operational fault, not a missing package, and the distinction matters
        # when diagnosing a failing rollout.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"The package artefact could not be read from storage: {exc}",
        ) from exc

    filename = f"{package.package_key}-{version.version}.sqlite"
    return Response(
        content=payload,
        media_type="application/vnd.sqlite3",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Package-Version": version.version,
            "X-Package-Schema-Version": version.schema_version,
            "X-Checksum-SHA256": version.checksum_sha256 or "",
            "Content-Length": str(len(payload)),
            # A published version is immutable, so it may be cached hard; a new
            # version is a new URL because the filename carries the version.
            "Cache-Control": "public, max-age=86400, immutable",
        },
    )


# --- publishing -----------------------------------------------------------
#
# Writes, gated on the PUBLISH capability. This is the surface Module Five's
# `publisher` role was defined for: approving knowledge and releasing it are
# different acts, so a reviewer cannot publish and a publisher cannot approve.
#
# None of the logic lives here. Building, validating, storing, rolling back and
# unpublishing are all in app/packages/, which already refuses to include
# content lacking redistribution permission and refuses an empty package --
# an empty package installed on a phone looks exactly like a broken one.


def _publish_response(result) -> PackagePublishResponse:
    build = result.build
    return PackagePublishResponse(
        package_key=result.package.package_key,
        version=result.version.version,
        status=result.version.status.value,
        checksum_sha256=result.version.checksum_sha256 or build.checksum_sha256,
        byte_size=result.version.byte_size or build.byte_size,
        record_count=result.version.record_count,
        schema_version=PACKAGE_SCHEMA_VERSION,
        storage_key=result.storage_key,
        document_count=build.record_count,
        is_empty=build.is_empty,
        exclusions=PackageExclusionRead(**build.exclusions.as_dict()),
        validated=not result.validation_problems,
        notice=(
            "Only documents from sources with recorded redistribution "
            "permission are included. Anything excluded is reported above "
            "rather than silently dropped."
        ),
    )


@router.post(
    "/publish",
    response_model=PackagePublishResponse,
    status_code=status.HTTP_201_CREATED,
)
def publish_package(
    payload: PackageBuildRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_publisher),
) -> PackagePublishResponse:
    """Build, validate, store and publish a knowledge package."""
    spec = PackageSpec(
        key=payload.key,
        display_name=payload.display_name,
        version=payload.version,
        language=payload.language,
        region=payload.region,
        description=payload.description,
        categories=tuple(payload.categories),
        source_ids=tuple(payload.source_ids),
        include_species=payload.include_species,
        include_claims=payload.include_claims,
    )

    with tempfile.TemporaryDirectory(prefix="foundry-package-") as workdir:
        try:
            result = build_and_publish(
                db,
                spec,
                output_dir=Path(workdir),
                actor=current_user,
                allow_empty=payload.allow_empty,
            )
        except PackagePublishError as exc:
            # 409, not 400: the request is well formed, the platform's state
            # does not yet justify a release.
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc

        ip, agent = client_fingerprint(request)
        audit.record(
            db,
            action="package.published",
            actor=current_user,
            entity_type="knowledge_package",
            entity_id=result.package.id,
            summary=(
                f"Published {result.package.package_key} "
                f"{result.version.version} "
                f"({result.version.record_count} document(s))"
            ),
            payload={"exclusions": result.build.exclusions.as_dict()},
            ip_address=ip,
            user_agent=agent,
        )
        db.commit()
        db.refresh(result.version)
        return _publish_response(result)


@router.post("/{identifier}/rollback", response_model=dict)
def rollback_package(
    identifier: str,
    payload: PackageRollbackRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_publisher),
) -> dict:
    """Make an earlier published version current again.

    Nothing is rebuilt or deleted: the older artefact is still in storage, so
    this is a flag change. Phones pick it up on their next catalogue check.
    """
    try:
        version = rollback_version(
            db,
            package_key=identifier,
            to_version=payload.target_version,
            actor=current_user,
        )
    except PackagePublishError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="package.rolled_back",
        actor=current_user,
        entity_type="knowledge_package",
        entity_id=version.package_id,
        summary=f"{identifier} rolled back to {version.version}: {payload.reason}",
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    return {
        "package_key": identifier,
        "current_version": version.version,
        "status": version.status.value,
        "notice": (
            "The artefact was not rebuilt. Installed copies update on their "
            "next catalogue check."
        ),
    }


@router.post("/{identifier}/unpublish", response_model=dict)
def unpublish_package(
    identifier: str,
    payload: PackageUnpublishRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_publisher),
) -> dict:
    """Stop serving a version without deleting it.

    Used when a licence position changes after publication. The artefact stays
    in storage for the audit trail; downloads stop because it is no longer
    published.
    """
    try:
        version = unpublish_version(
            db,
            package_key=identifier,
            version=payload.version,
            actor=current_user,
            reason=payload.reason,
        )
    except PackagePublishError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="package.unpublished",
        actor=current_user,
        entity_type="knowledge_package",
        entity_id=version.package_id,
        summary=f"{identifier} {payload.version} withdrawn: {payload.reason}",
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    return {
        "package_key": identifier,
        "version": version.version,
        "status": version.status.value,
        "notice": (
            "The artefact is retained in storage for the audit trail and is no "
            "longer served for download."
        ),
    }
