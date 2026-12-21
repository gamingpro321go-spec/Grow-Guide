"""Image intelligence: registration, analysis, deduplication and review.

Two permission boundaries are enforced here, and they are deliberately
separate:

* **Recording that an image exists** needs only discovery. A URL, a caption
  and an alt text are metadata about a page, not a copy of the picture.
* **Retaining the binary** needs an image-level grant. A site-wide text
  permission never implies it, because the copyright in a photograph is
  usually held by someone other than the site publishing it.

The platform bundles no image classifier, so nothing here claims to identify a
disease or a pest from a photograph. It records what an image *is* -- size,
format, fingerprint -- proposes near-duplicates, and leaves every judgement
about content to a reviewer. Claiming "92% confident this is blast" from an
unverified model would be exactly the kind of output this platform exists to
avoid.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.collectors.permissions import Capability
from app.database.models import (
    ImageAsset,
    KnowledgeSource,
    SourceDocument,
    User,
    VerificationStatus,
)
from app.images import hashing
from app.services import audit
from app.services.sources import check_capability
from app.storage import get_storage
from app.storage.buckets import Bucket


class ImagePermissionError(PermissionError):
    """Retaining this binary is not permitted."""


class ImageError(ValueError):
    """The requested image operation is not valid."""


@dataclass
class DuplicateGroup:
    """A set of images a person should look at together."""

    kind: str  # exact | near
    reason: str
    image_ids: list[str] = field(default_factory=list)
    distance: int | None = None

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "reason": self.reason,
            "image_ids": self.image_ids,
            "distance": self.distance,
        }


def _now() -> datetime:
    return datetime.now(UTC)


def may_retain_binary(db: Session, source: KnowledgeSource) -> tuple[bool, str]:
    """Whether this source's image binaries may be downloaded and kept.

    Delegates to ``check_capability``, which is the same gate the storage
    layer applies. An earlier version of this function evaluated the
    permission status directly against its own flag, which made it *weaker*
    than storage: it ignored the recorded legal basis and the grant's expiry,
    so it would report retention as permitted and then be refused at the
    point of writing. One decision needs one implementation.
    """
    decision = check_capability(db, source, Capability.DOWNLOAD_IMAGES)
    return decision.allowed, decision.reason


# --- registration ---------------------------------------------------------


def register_image(
    db: Session,
    *,
    source: KnowledgeSource,
    image_url: str,
    document: SourceDocument | None = None,
    source_page_url: str | None = None,
    caption: str | None = None,
    alt_text: str | None = None,
    attribution: str | None = None,
    licence: str | None = None,
    actor: User | None = None,
) -> tuple[ImageAsset, bool]:
    """Record that an image exists, without fetching it.

    Returns ``(asset, created)``. Re-registering the same URL for the same
    source enriches the existing row instead of duplicating it -- the same
    picture is usually referenced from several pages.
    """
    if not image_url or not image_url.strip():
        raise ImageError("An image needs a URL.")

    existing = db.scalar(
        select(ImageAsset).where(
            ImageAsset.source_id == source.id,
            ImageAsset.image_url == image_url.strip(),
        )
    )
    if existing is not None:
        for attribute, value in (
            ("caption", caption),
            ("alt_text", alt_text),
            ("attribution", attribution),
            ("licence", licence),
            ("source_page_url", source_page_url),
        ):
            if value and not getattr(existing, attribute):
                setattr(existing, attribute, value)
        if document is not None and existing.document_id is None:
            existing.document_id = document.id
        db.flush()
        return existing, False

    asset = ImageAsset(
        source_id=source.id,
        document_id=document.id if document else None,
        image_url=image_url.strip(),
        source_page_url=source_page_url,
        caption=caption,
        alt_text=alt_text,
        attribution=attribution,
        licence=licence,
        # Discovering an image says nothing about reuse rights.
        reuse_permission="unknown",
        is_downloaded=False,
        verification_status=VerificationStatus.UNVERIFIED,
    )
    db.add(asset)
    db.flush()
    audit.record(
        db,
        action="image.registered",
        actor=actor,
        actor_default=audit.system_actor("images"),
        entity_type="image_asset",
        entity_id=asset.id,
        summary=f"Recorded image metadata for {asset.image_url}",
        payload={"binary_retained": False},
    )
    return asset, True


# --- analysis -------------------------------------------------------------


def analyse_bytes(
    db: Session,
    *,
    asset: ImageAsset,
    data: bytes,
    source: KnowledgeSource,
    store_binary: bool = True,
    actor: User | None = None,
) -> ImageAsset:
    """Fingerprint an image, and store the binary only if permitted.

    The permission check runs before anything is written, and a refusal is
    recorded. Analysis of bytes already in hand is itself permitted -- the
    fingerprint is a measurement, not a copy -- but retention is not.
    """
    allowed, reason = may_retain_binary(db, source)
    if store_binary and not allowed:
        audit.record(
            db,
            action="image.retention_blocked",
            actor=actor,
            actor_default=audit.system_actor("images"),
            entity_type="image_asset",
            entity_id=asset.id,
            summary=f"Refused to retain the binary for {asset.image_url}: {reason}",
            outcome="blocked",
        )
        raise ImagePermissionError(
            f"The binary for this image may not be retained. {reason} An "
            "image-level grant is required and is never implied by a "
            "site-wide text permission."
        )

    try:
        fp = hashing.fingerprint(data)
    except hashing.ImageDecodeError as exc:
        asset.analysis_error = str(exc)
        asset.analysed_at = _now()
        db.flush()
        audit.record(
            db,
            action="image.analysis_failed",
            actor=actor,
            actor_default=audit.system_actor("images"),
            entity_type="image_asset",
            entity_id=asset.id,
            summary=f"{asset.image_url}: {exc}",
            outcome="failure",
        )
        return asset

    asset.content_sha256 = fp.sha256
    asset.difference_hash = fp.difference_hash
    asset.average_hash = fp.average_hash
    asset.width = fp.width
    asset.height = fp.height
    asset.image_format = fp.image_format
    asset.colour_mode = fp.mode
    asset.size_bytes = fp.size_bytes
    asset.has_exif = fp.has_exif
    asset.is_featureless = fp.is_degenerate
    asset.analysed_at = _now()
    asset.analysis_error = None

    if store_binary:
        storage = get_storage()
        extension = (fp.image_format or "bin").lower()
        key = f"sources/{source.id}/images/{fp.sha256}.{extension}"
        storage.put_source_object(
            db,
            bucket=Bucket.AGRICULTURAL_IMAGES,
            source=source,
            key=key,
            data=data,
            content_type=f"image/{extension}",
            actor=actor,
            upsert=True,
        )
        asset.storage_key = key
        asset.is_downloaded = True

    db.flush()
    audit.record(
        db,
        action="image.analysed",
        actor=actor,
        actor_default=audit.system_actor("images"),
        entity_type="image_asset",
        entity_id=asset.id,
        summary=(
            f"{fp.width}x{fp.height} {fp.image_format}, "
            f"{fp.size_bytes} bytes"
        ),
        payload={
            "binary_retained": bool(store_binary),
            "featureless": fp.is_degenerate,
            "has_exif": fp.has_exif,
        },
    )
    return asset


# --- deduplication --------------------------------------------------------


def find_duplicates(
    db: Session,
    *,
    source_id: uuid.UUID | None = None,
    threshold: int = hashing.NEAR_DUPLICATE_DISTANCE,
    limit: int = 100,
) -> list[DuplicateGroup]:
    """Propose duplicate groups. Nothing is merged.

    Exact matches come from the content hash. Near matches come from the
    difference hash, excluding featureless images -- two blank placeholders
    being bit-identical is not evidence that they are the same photograph.
    """
    conditions = [ImageAsset.content_sha256.is_not(None)]
    if source_id is not None:
        conditions.append(ImageAsset.source_id == source_id)

    assets = db.scalars(select(ImageAsset).where(*conditions)).all()
    groups: list[DuplicateGroup] = []

    by_sha: dict[str, list[ImageAsset]] = {}
    for asset in assets:
        by_sha.setdefault(asset.content_sha256, []).append(asset)

    exact_ids: set[uuid.UUID] = set()
    for members in by_sha.values():
        if len(members) < 2:
            continue
        exact_ids.update(m.id for m in members)
        groups.append(
            DuplicateGroup(
                kind="exact",
                reason=(
                    "Byte-identical files. The same image is stored more than "
                    "once, possibly from different pages."
                ),
                image_ids=[str(m.id) for m in members],
                distance=0,
            )
        )
        if len(groups) >= limit:
            return groups

    comparable = [
        a
        for a in assets
        if a.difference_hash
        and not a.is_featureless
        and a.id not in exact_ids
        and a.duplicate_of_id is None
    ]
    seen: set[tuple] = set()
    for i, left in enumerate(comparable):
        for right in comparable[i + 1 :]:
            pair = tuple(sorted((str(left.id), str(right.id))))
            if pair in seen:
                continue
            try:
                distance = hashing.hamming_distance(
                    left.difference_hash, right.difference_hash
                )
            except ValueError:
                # Hashes of different sizes cannot be compared; skipping is
                # correct, treating them as distance 0 would not be.
                continue
            if distance > threshold:
                continue
            seen.add(pair)
            groups.append(
                DuplicateGroup(
                    kind="near",
                    reason=(
                        f"The perceptual hashes differ by {distance} bit(s), so "
                        "this is probably the same photograph re-encoded or "
                        "resized. A reviewer must confirm."
                    ),
                    image_ids=list(pair),
                    distance=distance,
                )
            )
            if len(groups) >= limit:
                return groups
    return groups


def mark_duplicate(
    db: Session,
    *,
    asset: ImageAsset,
    original: ImageAsset,
    reviewer: User,
    notes: str | None = None,
) -> ImageAsset:
    """Record a reviewer's decision that one image duplicates another.

    The row is kept with a pointer to the original, so a reference held
    elsewhere still resolves.
    """
    if asset.id == original.id:
        raise ImageError("An image cannot be a duplicate of itself.")
    if original.duplicate_of_id == asset.id:
        raise ImageError(
            "Those two images would point at each other. Mark one as the "
            "original first."
        )
    asset.duplicate_of_id = original.id
    asset.reviewed_by_id = reviewer.id
    asset.reviewed_at = _now()
    if notes:
        asset.review_notes = notes
    db.flush()
    audit.record(
        db,
        action="image.marked_duplicate",
        actor=reviewer,
        entity_type="image_asset",
        entity_id=asset.id,
        summary=f"Recorded as a duplicate of {original.id}",
    )
    return asset


# --- review ---------------------------------------------------------------


def review_image(
    db: Session,
    *,
    asset: ImageAsset,
    verified: bool,
    reviewer: User,
    expert: bool = False,
    subject_label: str | None = None,
    notes: str | None = None,
) -> ImageAsset:
    """Record what a person decided about an image.

    The only route to a verified status. No classifier output can reach it,
    because there is no classifier.
    """
    asset.verification_status = (
        (VerificationStatus.EXPERT_VERIFIED if expert else VerificationStatus.HUMAN_REVIEWED)
        if verified
        else VerificationStatus.DISPUTED
    )
    asset.reviewed_by_id = reviewer.id
    asset.reviewed_at = _now()
    if subject_label is not None:
        asset.subject_label = subject_label.strip() or None
    if notes is not None:
        asset.review_notes = notes
    db.flush()
    audit.record(
        db,
        action="image.reviewed",
        actor=reviewer,
        entity_type="image_asset",
        entity_id=asset.id,
        summary=f"{asset.image_url} -> {asset.verification_status.value}",
    )
    return asset


# --- search and statistics ------------------------------------------------


def search_images(
    db: Session,
    *,
    query: str | None = None,
    source_id: uuid.UUID | None = None,
    verification_status: VerificationStatus | None = None,
    analysed: bool | None = None,
    retained: bool | None = None,
    include_duplicates: bool = True,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[ImageAsset], int]:
    """Search images by caption, alt text, subject label or URL."""
    conditions = []
    if source_id is not None:
        conditions.append(ImageAsset.source_id == source_id)
    if verification_status is not None:
        conditions.append(ImageAsset.verification_status == verification_status)
    if analysed is True:
        conditions.append(ImageAsset.analysed_at.is_not(None))
    elif analysed is False:
        conditions.append(ImageAsset.analysed_at.is_(None))
    if retained is not None:
        conditions.append(ImageAsset.is_downloaded.is_(retained))
    if not include_duplicates:
        conditions.append(ImageAsset.duplicate_of_id.is_(None))
    if query and query.strip():
        pattern = f"%{query.strip().lower()}%"
        conditions.append(
            or_(
                func.lower(func.coalesce(ImageAsset.caption, "")).like(pattern),
                func.lower(func.coalesce(ImageAsset.alt_text, "")).like(pattern),
                func.lower(func.coalesce(ImageAsset.subject_label, "")).like(pattern),
                func.lower(ImageAsset.image_url).like(pattern),
            )
        )

    total = db.scalar(select(func.count()).select_from(ImageAsset).where(*conditions)) or 0
    rows = db.scalars(
        select(ImageAsset)
        .where(*conditions)
        .order_by(ImageAsset.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return list(rows), total


def image_statistics(db: Session) -> dict:
    """Real counts. The dashboard shows these rather than estimates."""
    total = db.scalar(select(func.count()).select_from(ImageAsset)) or 0
    by_verification = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): row[1]
        for row in db.execute(
            select(ImageAsset.verification_status, func.count()).group_by(
                ImageAsset.verification_status
            )
        ).all()
    }
    by_format = {
        (row[0] or "unknown"): row[1]
        for row in db.execute(
            select(ImageAsset.image_format, func.count())
            .where(ImageAsset.image_format.is_not(None))
            .group_by(ImageAsset.image_format)
        ).all()
    }

    def count(*conditions) -> int:
        return db.scalar(
            select(func.count()).select_from(ImageAsset).where(*conditions)
        ) or 0

    return {
        "total": total,
        "analysed": count(ImageAsset.analysed_at.is_not(None)),
        "metadata_only": count(ImageAsset.analysed_at.is_(None)),
        "binaries_retained": count(ImageAsset.is_downloaded.is_(True)),
        "analysis_failures": count(ImageAsset.analysis_error.is_not(None)),
        "featureless": count(ImageAsset.is_featureless.is_(True)),
        "with_exif": count(ImageAsset.has_exif.is_(True)),
        "confirmed_duplicates": count(ImageAsset.duplicate_of_id.is_not(None)),
        "awaiting_review": count(
            ImageAsset.verification_status == VerificationStatus.UNVERIFIED
        ),
        "by_verification_status": by_verification,
        "by_format": dict(sorted(by_format.items(), key=lambda kv: -kv[1])),
    }
