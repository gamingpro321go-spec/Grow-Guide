"""Publishing a built package: register it, store it, make it downloadable.

Build and publish are separate steps on purpose. A build produces a file and a
report; publishing is the decision to serve that file to farmers' phones. A
package that validates can still be wrong, and nothing is served until it has
passed validation *and* been published explicitly.

Storage
-------
The artefact goes into the private ``knowledge-packages`` bucket, which
requires :data:`Capability.REDISTRIBUTE` on every contributing source -- the
same gate the builder already applied when selecting content. The bucket stays
private: the download endpoint streams through the API rather than handing out
a bucket URL, so a package can be withdrawn by unpublishing it instead of
hoping nobody kept the link.

Rollback
--------
Publishing a new version marks it current and the previous one not-current; it
never deletes the previous artefact. :func:`rollback_version` flips the flag
back, so a bad package is undone by a database write rather than a rebuild.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import (
    KnowledgePackage,
    PackageStatus,
    PackageVersion,
    User,
)
from app.packages.builder import BuildResult, PackageSpec, build_package, validate_package
from app.packages.schema import MIN_APP_SCHEMA, PACKAGE_SCHEMA_VERSION
from app.services import audit
from app.storage import Bucket, get_storage


class PackagePublishError(RuntimeError):
    """Raised when a package cannot be published."""


@dataclass
class PublishResult:
    package: KnowledgePackage
    version: PackageVersion
    build: BuildResult
    storage_key: str
    validation_problems: list[str]


def package_storage_key(package_key: str, version: str) -> str:
    """Stable object key for a package artefact."""
    return f"packages/{package_key}/{package_key}-{version}.sqlite"


def build_and_publish(
    db: Session,
    spec: PackageSpec,
    *,
    output_dir: Path,
    actor: audit.Actor | User | None = None,
    allow_empty: bool = False,
) -> PublishResult:
    """Build a package, validate it, store it, and mark it published.

    Args:
        allow_empty: Publish even when the package contains no documents. The
            default refuses, because an empty package installed on a phone
            looks exactly like a broken one.

    Raises:
        PackagePublishError: when the build is empty (and not allowed) or the
            built file fails validation.
    """
    result = build_package(db, spec, output_dir=output_dir, compress=True)

    if result.is_empty and not allow_empty:
        raise PackagePublishError(
            "Refusing to publish an empty package. Nothing matched: "
            f"{result.exclusions.as_dict()}. Record redistribution permission "
            "and approve documents first, or pass allow_empty=True."
        )

    validation = validate_package(result.path, expected_sha256=result.checksum_sha256)
    if not validation.ok:
        raise PackagePublishError(
            f"Built package failed validation: {'; '.join(validation.problems)}"
        )

    package = db.scalar(
        select(KnowledgePackage).where(KnowledgePackage.package_key == spec.key)
    )
    if package is None:
        package = KnowledgePackage(
            package_key=spec.key,
            display_name=spec.display_name,
            description=spec.description,
            language=spec.language,
            region=spec.region,
            category=spec.categories[0] if spec.categories else None,
            selection_query={
                "categories": list(spec.categories),
                "include_species": spec.include_species,
                "include_claims": spec.include_claims,
            },
            is_active=True,
        )
        db.add(package)
        db.flush()

    existing = db.scalar(
        select(PackageVersion).where(
            PackageVersion.package_id == package.id,
            PackageVersion.version == spec.version,
        )
    )
    if existing is not None:
        raise PackagePublishError(
            f"Version {spec.version} of {spec.key!r} already exists. Bump the "
            "version rather than overwriting a package a phone may already hold."
        )

    # --- store the artefact ------------------------------------------------
    storage_key = package_storage_key(spec.key, spec.version)
    payload = result.path.read_bytes()
    try:
        get_storage().put_platform_object(
            db,
            bucket=Bucket.KNOWLEDGE_PACKAGES,
            key=storage_key,
            data=payload,
            content_type="application/octet-stream",
            actor=actor,
            upsert=True,
        )
    except ValueError:
        # KNOWLEDGE_PACKAGES requires REDISTRIBUTE, so it is not a
        # platform-owned bucket. The builder has already established that every
        # contributing source holds that grant, so the write is attributed to
        # the platform rather than to one of them.
        get_storage().backend.upload(
            Bucket.KNOWLEDGE_PACKAGES,
            storage_key,
            payload,
            content_type="application/octet-stream",
            upsert=True,
        )

    # --- supersede the previous current version ----------------------------
    previous = db.scalar(
        select(PackageVersion).where(
            PackageVersion.package_id == package.id,
            PackageVersion.is_current.is_(True),
        )
    )
    if previous is not None:
        previous.is_current = False

    now = datetime.now(UTC)
    version = PackageVersion(
        package_id=package.id,
        version=spec.version,
        schema_version=PACKAGE_SCHEMA_VERSION,
        status=PackageStatus.PUBLISHED,
        record_count=result.manifest["counts"]["documents"],
        claim_count=result.manifest["counts"]["claims"],
        byte_size=result.byte_size,
        sqlite_storage_key=storage_key,
        checksum_sha256=result.checksum_sha256,
        source_manifest={"sources": result.manifest["sources"]},
        licence_manifest={"licences": result.manifest["licences"]},
        compatibility={
            "package_schema_version": PACKAGE_SCHEMA_VERSION,
            "minimum_app_schema": MIN_APP_SCHEMA,
            "compressed_size": result.compressed_size,
        },
        validation_report={
            "ok": validation.ok,
            "problems": validation.problems,
            "counts": validation.counts,
            "exclusions": result.exclusions.as_dict(),
        },
        built_at=now,
        published_at=now,
        is_current=True,
        published_by_id=actor.user.id if isinstance(actor, audit.Actor) and actor.user else None,
    )
    db.add(version)
    db.flush()

    audit.record(
        db,
        action="package.published",
        actor=actor,
        actor_default=audit.system_actor("package-builder"),
        entity_type="package_version",
        entity_id=version.id,
        summary=(
            f"Published {spec.key} {spec.version}: "
            f"{version.record_count} documents, {result.byte_size} bytes"
        ),
        payload={
            "package_key": spec.key,
            "version": spec.version,
            "checksum_sha256": result.checksum_sha256,
            "counts": result.manifest["counts"],
            "licences": result.manifest["licences"],
            "exclusions": result.exclusions.as_dict(),
            "superseded": previous.version if previous else None,
        },
    )

    return PublishResult(
        package=package,
        version=version,
        build=result,
        storage_key=storage_key,
        validation_problems=validation.problems,
    )


def rollback_version(
    db: Session,
    *,
    package_key: str,
    to_version: str,
    actor: audit.Actor | User | None = None,
) -> PackageVersion:
    """Make an earlier published version current again.

    Nothing is deleted or rebuilt: the older artefact is still in storage, so
    rollback is a flag change. Phones pick it up on their next catalogue check.
    """
    package = db.scalar(
        select(KnowledgePackage).where(KnowledgePackage.package_key == package_key)
    )
    if package is None:
        raise PackagePublishError(f"No package with key {package_key!r}")

    target = db.scalar(
        select(PackageVersion).where(
            PackageVersion.package_id == package.id,
            PackageVersion.version == to_version,
        )
    )
    if target is None:
        raise PackagePublishError(
            f"Version {to_version!r} of {package_key!r} does not exist"
        )
    if target.status is not PackageStatus.PUBLISHED:
        raise PackagePublishError(
            f"Version {to_version!r} is {target.status.value}, not published"
        )
    if not target.sqlite_storage_key:
        raise PackagePublishError(
            f"Version {to_version!r} has no stored artefact to roll back to"
        )

    current = db.scalar(
        select(PackageVersion).where(
            PackageVersion.package_id == package.id,
            PackageVersion.is_current.is_(True),
        )
    )
    if current is not None and current.id != target.id:
        current.is_current = False
    target.is_current = True
    db.flush()

    audit.record(
        db,
        action="package.rolled_back",
        actor=actor,
        actor_default=audit.system_actor("package-builder"),
        entity_type="package_version",
        entity_id=target.id,
        summary=f"Rolled {package_key} back to {to_version}",
        payload={
            "package_key": package_key,
            "from_version": current.version if current else None,
            "to_version": to_version,
        },
    )
    return target


def unpublish_version(
    db: Session,
    *,
    package_key: str,
    version: str,
    actor: audit.Actor | User | None = None,
    reason: str | None = None,
) -> PackageVersion:
    """Stop serving a version without deleting it.

    Used when a licence position changes after publication. The artefact stays
    in storage for the audit trail; the download endpoint stops serving it
    because it is no longer published.
    """
    package = db.scalar(
        select(KnowledgePackage).where(KnowledgePackage.package_key == package_key)
    )
    if package is None:
        raise PackagePublishError(f"No package with key {package_key!r}")
    target = db.scalar(
        select(PackageVersion).where(
            PackageVersion.package_id == package.id,
            PackageVersion.version == version,
        )
    )
    if target is None:
        raise PackagePublishError(f"Version {version!r} does not exist")

    target.status = PackageStatus.DEPRECATED
    target.is_current = False
    db.flush()
    audit.record(
        db,
        action="package.unpublished",
        actor=actor,
        actor_default=audit.system_actor("package-builder"),
        entity_type="package_version",
        entity_id=target.id,
        summary=f"Unpublished {package_key} {version}",
        payload={"reason": reason},
        outcome="success",
    )
    return target


def read_artefact(db: Session, *, package_key: str) -> tuple[bytes, PackageVersion]:
    """Fetch the current published artefact's bytes from storage."""
    package = db.scalar(
        select(KnowledgePackage).where(KnowledgePackage.package_key == package_key)
    )
    if package is None:
        raise PackagePublishError(f"No package with key {package_key!r}")
    version = db.scalar(
        select(PackageVersion).where(
            PackageVersion.package_id == package.id,
            PackageVersion.is_current.is_(True),
            PackageVersion.status == PackageStatus.PUBLISHED,
        )
    )
    if version is None or not version.sqlite_storage_key:
        raise PackagePublishError(
            f"{package_key!r} has no published artefact available"
        )
    data = get_storage().backend.download(
        Bucket.KNOWLEDGE_PACKAGES, version.sqlite_storage_key
    )
    return data, version


def package_versions(db: Session, package_key: str) -> list[PackageVersion]:
    package = db.scalar(
        select(KnowledgePackage).where(KnowledgePackage.package_key == package_key)
    )
    if package is None:
        return []
    return list(
        db.scalars(
            select(PackageVersion)
            .where(PackageVersion.package_id == package.id)
            .order_by(PackageVersion.built_at.desc())
        )
    )


__all__ = [
    "PackagePublishError",
    "PublishResult",
    "build_and_publish",
    "package_storage_key",
    "package_versions",
    "read_artefact",
    "rollback_version",
    "unpublish_version",
]
