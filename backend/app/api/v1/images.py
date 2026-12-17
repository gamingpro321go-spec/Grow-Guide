"""Image intelligence API.

Registration records metadata only. Analysis of an uploaded binary is gated on
an image-level grant, which a site-wide text permission never implies.
Duplicate groups are proposed for review and never merged automatically.
"""
from __future__ import annotations

import uuid

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.api.schemas import (
    ImageAssetRead,
    ImageDuplicateGroupRead,
    ImageDuplicateListResponse,
    ImageDuplicateRequest,
    ImageListResponse,
    ImageRegisterRequest,
    ImageRetentionResponse,
    ImageReviewRequest,
    ImageStatisticsResponse,
)
from app.auth.dependencies import (
    client_fingerprint,
    require_any_user,
    require_reviewer,
)
from app.database.models import (
    ImageAsset,
    KnowledgeSource,
    SourceDocument,
    User,
    VerificationStatus,
)
from app.database.session import get_db
from app.images import hashing
from app.images import service as images
from app.services import audit

router = APIRouter(prefix="/images", tags=["images"])

#: Upper bound on an uploaded image. Large enough for a field photograph,
#: small enough that a malformed upload cannot exhaust memory.
MAX_UPLOAD_BYTES = 20 * 1024 * 1024


def _load_image(db: Session, image_id: uuid.UUID) -> ImageAsset:
    asset = db.get(ImageAsset, image_id)
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )
    return asset


def _load_source(db: Session, source_id: uuid.UUID) -> KnowledgeSource:
    source = db.get(KnowledgeSource, source_id)
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Source not found"
        )
    return source


@router.get("/statistics", response_model=ImageStatisticsResponse)
def get_statistics(
    db: Session = Depends(get_db), _: User = Depends(require_any_user)
) -> ImageStatisticsResponse:
    """Counts measured from the database, never estimated."""
    return ImageStatisticsResponse(**images.image_statistics(db))


@router.get("/retention/{source_id}", response_model=ImageRetentionResponse)
def get_retention(
    source_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> ImageRetentionResponse:
    """Whether this source's image binaries may be downloaded and kept.

    Separate from the text permission on purpose: the copyright in a
    photograph is usually held by someone other than the site publishing it.
    """
    source = _load_source(db, source_id)
    may_retain, reason = images.may_retain_binary(db, source)
    return ImageRetentionResponse(
        source_id=source.id,
        may_retain=may_retain,
        reason=reason,
        image_grant_recorded=bool((source.extra or {}).get("image_level_permission")),
    )


@router.get("", response_model=ImageListResponse)
def list_images(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    search: str | None = Query(default=None, max_length=300),
    source_id: uuid.UUID | None = Query(default=None),
    verification_status: VerificationStatus | None = Query(default=None),
    analysed: bool | None = Query(
        default=None, description="Only images whose binary has (not) been analysed."
    ),
    retained: bool | None = Query(default=None),
    include_duplicates: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ImageListResponse:
    assets, total = images.search_images(
        db,
        query=search,
        source_id=source_id,
        verification_status=verification_status,
        analysed=analysed,
        retained=retained,
        include_duplicates=include_duplicates,
        limit=limit,
        offset=offset,
    )
    return ImageListResponse(
        items=[ImageAssetRead.model_validate(a) for a in assets],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=ImageAssetRead, status_code=status.HTTP_201_CREATED)
def register_image(
    payload: ImageRegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> ImageAssetRead:
    """Record that an image exists. Nothing is downloaded."""
    source = _load_source(db, payload.source_id)
    document = None
    if payload.document_id is not None:
        document = db.get(SourceDocument, payload.document_id)
        if document is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Document not found"
            )

    try:
        asset, created = images.register_image(
            db,
            source=source,
            image_url=payload.image_url,
            document=document,
            source_page_url=payload.source_page_url,
            caption=payload.caption,
            alt_text=payload.alt_text,
            attribution=payload.attribution,
            licence=payload.licence,
            actor=current_user,
        )
    except images.ImageError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="image.registration_requested" if created else "image.metadata_enriched",
        actor=current_user,
        entity_type="image_asset",
        entity_id=asset.id,
        summary=asset.image_url,
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    db.refresh(asset)
    return ImageAssetRead.model_validate(asset)


# Declared BEFORE /{image_id}: FastAPI matches in declaration order, so a
# literal path registered after a UUID parameter would be swallowed by it
# and fail parameter validation instead of routing here.
@router.get("/duplicates/candidates", response_model=ImageDuplicateListResponse)
def list_duplicate_candidates(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    source_id: uuid.UUID | None = Query(default=None),
    threshold: int = Query(
        default=hashing.NEAR_DUPLICATE_DISTANCE,
        ge=0,
        le=32,
        description="Maximum differing bits for a near-duplicate proposal.",
    ),
    limit: int = Query(default=100, ge=1, le=500),
) -> ImageDuplicateListResponse:
    """Propose duplicate groups. Nothing is merged automatically.

    Featureless images -- blank placeholders and solid-colour spacers -- are
    excluded from perceptual matching, because two blank images being
    bit-identical says nothing about whether they are the same picture.
    """
    groups = images.find_duplicates(
        db, source_id=source_id, threshold=threshold, limit=limit
    )
    return ImageDuplicateListResponse(
        items=[ImageDuplicateGroupRead(**g.as_dict()) for g in groups],
        total=len(groups),
        threshold=threshold,
    )


@router.get("/{image_id}", response_model=ImageAssetRead)
def get_image(
    image_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> ImageAssetRead:
    return ImageAssetRead.model_validate(_load_image(db, image_id))


@router.post("/{image_id}/analyse", response_model=ImageAssetRead)
async def analyse_image(
    image_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    store_binary: bool = Query(
        default=True,
        description="Retain the binary. Requires an image-level grant.",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> ImageAssetRead:
    """Fingerprint an image from an uploaded binary.

    Measuring bytes already in hand is permitted; keeping them is not, unless
    an image-level grant is recorded. Pass ``store_binary=false`` to record the
    fingerprint without retaining the file.
    """
    asset = _load_image(db, image_id)
    source = _load_source(db, asset.source_id)

    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=(
                f"The image is {len(data)} bytes, above the "
                f"{MAX_UPLOAD_BYTES} byte limit."
            ),
        )
    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="The upload was empty."
        )

    try:
        images.analyse_bytes(
            db,
            asset=asset,
            data=data,
            source=source,
            store_binary=store_binary,
            actor=current_user,
        )
    except images.ImagePermissionError as exc:
        db.commit()  # keep the blocked-retention audit row
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="image.analysis_requested",
        actor=current_user,
        entity_type="image_asset",
        entity_id=asset.id,
        summary=(
            asset.analysis_error
            or f"{asset.width}x{asset.height} {asset.image_format}"
        ),
        payload={"binary_retained": bool(asset.is_downloaded)},
        ip_address=ip,
        user_agent=agent,
        outcome="failure" if asset.analysis_error else "success",
    )
    db.commit()
    db.refresh(asset)
    return ImageAssetRead.model_validate(asset)


@router.post("/{image_id}/review", response_model=ImageAssetRead)
def review_image(
    image_id: uuid.UUID,
    payload: ImageReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> ImageAssetRead:
    """Record what a person decided about an image.

    The only route to a verified status; the platform bundles no classifier,
    so nothing can reach it automatically.
    """
    asset = _load_image(db, image_id)
    images.review_image(
        db,
        asset=asset,
        verified=payload.verified,
        reviewer=current_user,
        expert=payload.expert,
        subject_label=payload.subject_label,
        notes=payload.notes,
    )
    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="image.review_recorded",
        actor=current_user,
        entity_type="image_asset",
        entity_id=asset.id,
        summary=f"-> {asset.verification_status.value}",
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    db.refresh(asset)
    return ImageAssetRead.model_validate(asset)


@router.post("/{image_id}/duplicate-of", response_model=ImageAssetRead)
def mark_duplicate(
    image_id: uuid.UUID,
    payload: ImageDuplicateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> ImageAssetRead:
    """Record that this image duplicates another. The row is kept."""
    asset = _load_image(db, image_id)
    original = _load_image(db, payload.original_image_id)
    try:
        images.mark_duplicate(
            db,
            asset=asset,
            original=original,
            reviewer=current_user,
            notes=payload.notes,
        )
    except images.ImageError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="image.duplicate_recorded",
        actor=current_user,
        entity_type="image_asset",
        entity_id=asset.id,
        summary=f"Duplicate of {original.id}",
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    db.refresh(asset)
    return ImageAssetRead.model_validate(asset)
