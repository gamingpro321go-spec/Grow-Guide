"""Image registration, analysis, deduplication and review.

The permission boundary is the centre of this file: recording that an image
exists is discovery, retaining the binary is not, and a site-wide text
permission never implies image rights.
"""
from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models import (
    ImageAsset,
    KnowledgeSource,
    PermissionStatus,
    User,
    VerificationStatus,
)
from app.images import service as images
from app.services.sources import record_permission
from tests.images.test_hashing import encode, structured


def _register(db: Session, source: KnowledgeSource, url: str, **kw) -> ImageAsset:
    asset, _ = images.register_image(db, source=source, image_url=url, **kw)
    return asset


# --- registration ---------------------------------------------------------


def test_registering_an_image_stores_metadata_without_fetching_it(
    db: Session, tnau_source: KnowledgeSource
):
    """Discovery-only sources may still have their image metadata recorded."""
    asset, created = images.register_image(
        db,
        source=tnau_source,
        image_url="https://agritech.tnau.ac.in/images/paddy-leaf.jpg",
        caption="Paddy leaf",
        alt_text="A paddy leaf showing lesions",
    )

    assert created is True
    assert asset.is_downloaded is False
    assert asset.storage_key is None
    assert asset.reuse_permission == "unknown"
    assert asset.verification_status is VerificationStatus.UNVERIFIED
    # Nothing was fingerprinted, because nothing was fetched.
    assert asset.content_sha256 is None
    assert asset.analysed_at is None


def test_registering_the_same_url_twice_enriches_rather_than_duplicates(
    db: Session, tnau_source: KnowledgeSource
):
    """The same picture is usually referenced from several pages."""
    first, _ = images.register_image(
        db, source=tnau_source, image_url="https://example.invalid/a.jpg"
    )
    second, created = images.register_image(
        db,
        source=tnau_source,
        image_url="https://example.invalid/a.jpg",
        caption="Added later",
    )

    assert created is False
    assert first.id == second.id
    assert second.caption == "Added later"
    assert db.scalar(select(func.count()).select_from(ImageAsset)) == 1


def test_an_image_without_a_url_is_refused(db: Session, tnau_source: KnowledgeSource):
    with pytest.raises(images.ImageError):
        images.register_image(db, source=tnau_source, image_url="   ")


# --- retention permission -------------------------------------------------


def test_a_text_permission_does_not_grant_image_retention(
    db: Session, permitted_source: KnowledgeSource
):
    """The rule most likely to be got wrong, so it is pinned directly.

    extraction_allowed covers the page text. The copyright in a photograph is
    usually held by someone else entirely.
    """
    assert permitted_source.permission_status is PermissionStatus.EXTRACTION_ALLOWED
    may_retain, reason = images.may_retain_binary(db, permitted_source)

    assert may_retain is False
    assert reason


def test_even_redistribution_permission_does_not_grant_image_retention(
    db: Session, permitted_source: KnowledgeSource
):
    permitted_source.permission_status = PermissionStatus.REDISTRIBUTION_ALLOWED
    db.commit()

    may_retain, _ = images.may_retain_binary(db, permitted_source)
    assert may_retain is False


def test_an_image_flag_alone_does_not_permit_retention(
    db: Session, permitted_source: KnowledgeSource, admin_user: User
):
    """A flag on the source row is not a recorded grant.

    This is why the service delegates to check_capability rather than
    evaluating the status itself: the legal basis has to exist.
    """
    permitted_source.extra = {"image_level_permission": True}
    db.commit()

    may_retain, reason = images.may_retain_binary(db, permitted_source)
    assert may_retain is False
    assert "legal basis" in reason


def test_retention_needs_an_image_grant_with_a_recorded_basis(
    db: Session, permitted_source: KnowledgeSource, admin_user: User
):
    record_permission(
        db,
        source=permitted_source,
        status="extraction_allowed",
        recorded_by=admin_user,
        basis="Written permission from the department, reference AG/2026/114.",
        image_level_permission=True,
    )
    db.commit()

    may_retain, _ = images.may_retain_binary(db, permitted_source)
    assert may_retain is True


def test_analysing_with_retention_is_refused_without_an_image_grant(
    db: Session, permitted_source: KnowledgeSource
):
    asset = _register(db, permitted_source, "https://permitted.example.org/a.png")

    with pytest.raises(images.ImagePermissionError) as exc:
        images.analyse_bytes(
            db,
            asset=asset,
            data=encode(structured(0.0)),
            source=permitted_source,
            store_binary=True,
        )

    assert "image-level grant" in str(exc.value)
    assert asset.is_downloaded is False
    assert asset.storage_key is None


def test_fingerprinting_without_retention_is_permitted(
    db: Session, permitted_source: KnowledgeSource
):
    """Measuring bytes already in hand is not the same as keeping them."""
    asset = _register(db, permitted_source, "https://permitted.example.org/a.png")

    images.analyse_bytes(
        db,
        asset=asset,
        data=encode(structured(0.0)),
        source=permitted_source,
        store_binary=False,
    )

    assert asset.content_sha256 is not None
    assert asset.width == 400
    assert asset.height == 300
    assert asset.image_format == "PNG"
    # Measured, but not kept.
    assert asset.is_downloaded is False
    assert asset.storage_key is None


# --- analysis -------------------------------------------------------------


def test_analysis_records_the_full_fingerprint(
    db: Session, permitted_source: KnowledgeSource
):
    asset = _register(db, permitted_source, "https://permitted.example.org/a.png")
    images.analyse_bytes(
        db,
        asset=asset,
        data=encode(structured(0.0)),
        source=permitted_source,
        store_binary=False,
    )

    assert len(asset.content_sha256) == 64
    assert len(asset.difference_hash) == 16
    assert len(asset.average_hash) == 16
    assert asset.colour_mode == "RGB"
    assert asset.size_bytes > 0
    assert asset.is_featureless is False
    assert asset.analysed_at is not None
    assert asset.analysis_error is None


def test_a_corrupt_image_records_the_failure_rather_than_a_null_hash(
    db: Session, permitted_source: KnowledgeSource
):
    asset = _register(db, permitted_source, "https://permitted.example.org/broken.png")
    images.analyse_bytes(
        db,
        asset=asset,
        data=b"not an image at all",
        source=permitted_source,
        store_binary=False,
    )

    assert asset.analysis_error
    assert asset.content_sha256 is None
    assert asset.difference_hash is None
    # analysed_at is set, so this is "tried and failed", not "never tried".
    assert asset.analysed_at is not None


def test_a_flat_image_is_recorded_as_featureless(
    db: Session, permitted_source: KnowledgeSource
):
    from PIL import Image

    asset = _register(db, permitted_source, "https://permitted.example.org/blank.png")
    images.analyse_bytes(
        db,
        asset=asset,
        data=encode(Image.new("RGB", (300, 200), (200, 200, 200))),
        source=permitted_source,
        store_binary=False,
    )

    assert asset.is_featureless is True


def test_exif_presence_is_surfaced(db: Session, permitted_source: KnowledgeSource):
    """Field photographs often carry GPS, which is a retention decision."""
    asset = _register(db, permitted_source, "https://permitted.example.org/plain.png")
    images.analyse_bytes(
        db,
        asset=asset,
        data=encode(structured(0.0)),
        source=permitted_source,
        store_binary=False,
    )
    assert asset.has_exif is False


# --- deduplication --------------------------------------------------------


def _analysed(db, source, url, data):
    asset = _register(db, source, url)
    images.analyse_bytes(
        db, asset=asset, data=data, source=source, store_binary=False
    )
    return asset


def test_byte_identical_images_are_proposed_as_an_exact_group(
    db: Session, permitted_source: KnowledgeSource
):
    data = encode(structured(0.0))
    first = _analysed(db, permitted_source, "https://permitted.example.org/1.png", data)
    second = _analysed(db, permitted_source, "https://permitted.example.org/2.png", data)
    db.commit()

    groups = images.find_duplicates(db)
    assert len(groups) == 1
    assert groups[0].kind == "exact"
    assert groups[0].distance == 0
    assert set(groups[0].image_ids) == {str(first.id), str(second.id)}


def test_the_same_photograph_recompressed_is_proposed_as_a_near_group(
    db: Session, permitted_source: KnowledgeSource
):
    original = structured(0.0)
    _analysed(
        db, permitted_source, "https://permitted.example.org/full.png", encode(original)
    )
    _analysed(
        db,
        permitted_source,
        "https://permitted.example.org/small.jpg",
        encode(original.resize((260, 195)), "JPEG", quality=70),
    )
    db.commit()

    groups = images.find_duplicates(db)
    assert [g.kind for g in groups] == ["near"]
    assert groups[0].distance <= 4
    assert "reviewer must confirm" in groups[0].reason


def test_different_photographs_are_not_proposed(
    db: Session, permitted_source: KnowledgeSource
):
    _analysed(
        db, permitted_source, "https://permitted.example.org/a.png", encode(structured(0.0))
    )
    _analysed(
        db, permitted_source, "https://permitted.example.org/b.png", encode(structured(1.7))
    )
    db.commit()

    assert images.find_duplicates(db) == []


def test_featureless_images_are_excluded_from_perceptual_matching(
    db: Session, permitted_source: KnowledgeSource
):
    """Two blank placeholders are not evidence of the same photograph."""
    from PIL import Image

    _analysed(
        db,
        permitted_source,
        "https://permitted.example.org/blank1.png",
        encode(Image.new("RGB", (400, 300), (120, 120, 120))),
    )
    _analysed(
        db,
        permitted_source,
        "https://permitted.example.org/blank2.png",
        encode(Image.new("RGB", (200, 200), (30, 180, 90))),
    )
    db.commit()

    assert images.find_duplicates(db) == []


def test_deduplication_never_merges_anything(
    db: Session, permitted_source: KnowledgeSource
):
    data = encode(structured(0.0))
    first = _analysed(db, permitted_source, "https://permitted.example.org/1.png", data)
    second = _analysed(db, permitted_source, "https://permitted.example.org/2.png", data)
    db.commit()

    images.find_duplicates(db)
    db.refresh(first)
    db.refresh(second)

    assert first.duplicate_of_id is None
    assert second.duplicate_of_id is None


def test_marking_a_duplicate_keeps_the_row(
    db: Session, permitted_source: KnowledgeSource, admin_user: User
):
    data = encode(structured(0.0))
    original = _analysed(db, permitted_source, "https://permitted.example.org/1.png", data)
    copy = _analysed(db, permitted_source, "https://permitted.example.org/2.png", data)

    images.mark_duplicate(db, asset=copy, original=original, reviewer=admin_user)
    db.commit()

    assert copy.duplicate_of_id == original.id
    assert db.get(ImageAsset, copy.id) is not None
    assert copy.reviewed_by_id == admin_user.id


def test_an_image_cannot_duplicate_itself(
    db: Session, permitted_source: KnowledgeSource, admin_user: User
):
    asset = _register(db, permitted_source, "https://permitted.example.org/1.png")
    with pytest.raises(images.ImageError):
        images.mark_duplicate(db, asset=asset, original=asset, reviewer=admin_user)


def test_two_images_cannot_point_at_each_other(
    db: Session, permitted_source: KnowledgeSource, admin_user: User
):
    first = _register(db, permitted_source, "https://permitted.example.org/1.png")
    second = _register(db, permitted_source, "https://permitted.example.org/2.png")
    images.mark_duplicate(db, asset=first, original=second, reviewer=admin_user)

    with pytest.raises(images.ImageError, match="point at each other"):
        images.mark_duplicate(db, asset=second, original=first, reviewer=admin_user)


# --- review ---------------------------------------------------------------


def test_review_is_the_only_route_to_a_verified_image(
    db: Session, permitted_source: KnowledgeSource, admin_user: User
):
    asset = _analysed(
        db, permitted_source, "https://permitted.example.org/a.png", encode(structured(0.0))
    )
    assert asset.verification_status is VerificationStatus.UNVERIFIED

    images.review_image(
        db,
        asset=asset,
        verified=True,
        reviewer=admin_user,
        subject_label="Paddy leaf with lesions",
    )

    assert asset.verification_status is VerificationStatus.HUMAN_REVIEWED
    assert asset.subject_label == "Paddy leaf with lesions"
    assert asset.reviewed_at is not None


def test_rejecting_an_image_marks_it_disputed(
    db: Session, permitted_source: KnowledgeSource, admin_user: User
):
    asset = _register(db, permitted_source, "https://permitted.example.org/a.png")
    images.review_image(db, asset=asset, verified=False, reviewer=admin_user)
    assert asset.verification_status is VerificationStatus.DISPUTED


# --- search and statistics ------------------------------------------------


def test_search_matches_caption_alt_text_and_subject_label(
    db: Session, permitted_source: KnowledgeSource, admin_user: User
):
    _register(db, permitted_source, "https://permitted.example.org/1.png", caption="Paddy leaf")
    _register(db, permitted_source, "https://permitted.example.org/2.png", alt_text="Maize cob")
    labelled = _register(db, permitted_source, "https://permitted.example.org/3.png")
    images.review_image(
        db, asset=labelled, verified=True, reviewer=admin_user, subject_label="Stem borer"
    )
    db.commit()

    assert len(images.search_images(db, query="paddy")[0]) == 1
    assert len(images.search_images(db, query="maize")[0]) == 1
    assert len(images.search_images(db, query="borer")[0]) == 1


def test_statistics_count_real_rows(db: Session, permitted_source: KnowledgeSource):
    _analysed(
        db, permitted_source, "https://permitted.example.org/a.png", encode(structured(0.0))
    )
    _register(db, permitted_source, "https://permitted.example.org/b.png")
    broken = _register(db, permitted_source, "https://permitted.example.org/c.png")
    images.analyse_bytes(
        db, asset=broken, data=b"nope", source=permitted_source, store_binary=False
    )
    db.commit()

    stats = images.image_statistics(db)
    assert stats["total"] == 3
    assert stats["analysed"] == 2  # one succeeded, one tried and failed
    assert stats["metadata_only"] == 1
    assert stats["analysis_failures"] == 1
    assert stats["binaries_retained"] == 0
    assert stats["awaiting_review"] == 3
    assert stats["by_format"] == {"PNG": 1}
