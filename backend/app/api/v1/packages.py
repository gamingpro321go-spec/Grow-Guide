"""Package distribution API consumed by the GrowGuide Android application.

These endpoints are intentionally read-only and unauthenticated-by-design for
published packages: the APK must never hold an administrative key. Integrity
is established by the SHA-256 checksum and the detached signature in the
manifest, which the app verifies against a public key shipped in the build.

Milestone status: the contract and the queries are live, but no package
version can exist yet because the builder lands in Milestone 5. Endpoints
therefore return real (currently empty) data rather than fabricated entries.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import KnowledgePackage, PackageStatus, PackageVersion
from app.database.session import get_db

router = APIRouter(prefix="/packages", tags=["packages"])

SCHEMA_VERSION = "1.0.0"


def _version_payload(package: KnowledgePackage, version: PackageVersion) -> dict:
    return {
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
            "Only validated, published versions are listed. Package building "
            "lands in Milestone 5; until then this list is legitimately empty."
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


@router.get("/{identifier}/download")
def download_package(identifier: str, db: Session = Depends(get_db)) -> dict:
    """Download the current published SQLite artefact.

    Returns 404 until a validated version exists. The builder and the signed
    artefact arrive in Milestone 5; this endpoint deliberately does not
    synthesise a file.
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
                "No published artefact is available for this package. Package "
                "generation is implemented in Milestone 5."
            ),
        )
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=(
            "Artefact streaming is implemented in Milestone 5 together with the "
            "storage backend and signature verification."
        ),
    )
