"""Perceptual hashing.

The thresholds in this module are claims about real behaviour, so they are
tested against actually re-encoded and resized images rather than asserted.
"""
from __future__ import annotations

import io
import math

import pytest

from app.images import hashing


def structured(seed: float, size: tuple[int, int] = (400, 300)):
    """A smooth, structured image, standing in for a photograph's broad tones.

    A flat colour will not do: it collapses to an all-zero hash, which is
    itself a case worth testing but tells you nothing about whether the hash
    distinguishes pictures.
    """
    from PIL import Image

    image = Image.new("RGB", size)
    pixels = image.load()
    for x in range(size[0]):
        for y in range(size[1]):
            value = int(
                127 + 120 * math.sin((x / 40.0) + seed) * math.cos((y / 55.0) + seed * 2)
            )
            value = max(0, min(255, value))
            pixels[x, y] = (value, int(value * 2 + seed * 30) % 256, 255 - value)
    return image


def encode(image, image_format: str = "PNG", **options) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, image_format, **options)
    return buffer.getvalue()


def flat(colour=(120, 120, 120), size=(400, 300)) -> bytes:
    """A solid colour: the degenerate case the structure guard exists for."""
    from PIL import Image

    return encode(Image.new("RGB", size, colour))


# --- fingerprint ----------------------------------------------------------


def test_fingerprint_reads_the_real_dimensions_and_format():
    fingerprint = hashing.fingerprint(encode(structured(0.0), "PNG"))

    assert fingerprint.width == 400
    assert fingerprint.height == 300
    assert fingerprint.image_format == "PNG"
    assert fingerprint.mode == "RGB"
    assert fingerprint.megapixels == 0.12
    assert fingerprint.aspect_ratio == round(400 / 300, 4)
    assert len(fingerprint.sha256) == 64
    assert len(fingerprint.difference_hash) == 16


def test_empty_data_is_refused_rather_than_hashed_as_null():
    with pytest.raises(hashing.ImageDecodeError):
        hashing.fingerprint(b"")


def test_non_image_bytes_are_refused():
    """A null hash would silently group every corrupt file as duplicates."""
    with pytest.raises(hashing.ImageDecodeError):
        hashing.fingerprint(b"this is not an image, it is a sentence")


def test_a_truncated_image_is_refused():
    data = encode(structured(0.0), "PNG")
    with pytest.raises(hashing.ImageDecodeError):
        hashing.fingerprint(data[: len(data) // 3])


# --- near-duplicate behaviour --------------------------------------------


def test_the_same_photograph_resized_and_recompressed_still_matches():
    """The case this module exists for: one picture republished elsewhere."""
    original = structured(0.0)
    first = hashing.fingerprint(encode(original, "PNG"))
    second = hashing.fingerprint(
        encode(original.resize((260, 195)), "JPEG", quality=70)
    )

    # Byte identity fails, which is exactly why a perceptual hash is needed.
    assert first.sha256 != second.sha256
    assert hashing.hamming_distance(
        first.difference_hash, second.difference_hash
    ) <= 4
    assert hashing.is_near_duplicate(first.difference_hash, second.difference_hash)


def test_two_different_photographs_are_not_proposed_as_duplicates():
    first = hashing.fingerprint(encode(structured(0.0)))
    second = hashing.fingerprint(encode(structured(1.7)))

    distance = hashing.hamming_distance(
        first.difference_hash, second.difference_hash
    )
    assert distance > hashing.NEAR_DUPLICATE_DISTANCE
    assert not hashing.is_near_duplicate(
        first.difference_hash, second.difference_hash
    )


def test_byte_identical_files_share_a_content_hash():
    data = encode(structured(0.4))
    assert hashing.fingerprint(data).sha256 == hashing.fingerprint(data).sha256


# --- the featureless-image hazard ----------------------------------------


def test_a_flat_image_is_reported_as_degenerate():
    """Found by running real images through the hash.

    A solid colour downscales to a uniform grid, so no pixel exceeds its
    neighbour and every bit is zero.
    """
    fingerprint = hashing.fingerprint(flat())
    assert fingerprint.difference_hash == "0" * 16
    assert fingerprint.is_degenerate is True


def test_two_different_flat_images_are_never_proposed_as_duplicates():
    """The hazard this guard exists for.

    Without it, every blank placeholder, spacer and "image not available"
    tile in a collection is proposed as a duplicate of every other one.
    """
    from PIL import Image

    grey = hashing.fingerprint(encode(Image.new("RGB", (400, 300), (120, 120, 120))))
    green = hashing.fingerprint(encode(Image.new("RGB", (200, 200), (30, 180, 90))))

    assert grey.difference_hash == green.difference_hash
    assert grey.sha256 != green.sha256
    assert not hashing.is_near_duplicate(
        grey.difference_hash, green.difference_hash
    )


def test_a_structured_image_is_not_reported_as_degenerate():
    assert hashing.fingerprint(encode(structured(0.0))).is_degenerate is False


@pytest.mark.parametrize(
    ("hash_hex", "expected"),
    [
        ("0000000000000000", False),
        ("ffffffffffffffff", False),
        ("0000000000000001", False),  # a single set bit is not structure
        ("7154b2aa8e8ea314", True),
        ("", False),
    ],
)
def test_has_structure(hash_hex, expected):
    assert hashing.has_structure(hash_hex) is expected


# --- distance -------------------------------------------------------------


def test_hamming_distance_counts_differing_bits():
    assert hashing.hamming_distance("00", "ff") == 8
    assert hashing.hamming_distance("0f", "0f") == 0
    assert hashing.hamming_distance("00", "01") == 1


def test_comparing_hashes_of_different_lengths_raises():
    """Returning 0 here would read as 'identical', which is the worst answer."""
    with pytest.raises(ValueError, match="different hash sizes"):
        hashing.hamming_distance("0f", "0f0f")
