"""Perceptual hashing, implemented on Pillow alone.

``imagehash`` is the obvious library here, but it depends on numpy and scipy,
neither of which is installed. Average hash and difference hash need nothing
but a resize and a greyscale conversion, so they are implemented directly --
no new dependency, nothing to install on the deployment host, and the
behaviour is fully testable.

Difference hash is the one that matters for this platform. It compares
adjacent pixels rather than absolute brightness, so the same photograph
re-encoded, resized or lightly re-compressed by a second site still hashes
close, which is exactly the near-duplicate case an agricultural image library
accumulates. Average hash is kept alongside it as a cheap cross-check: two
images agreeing on both is strong evidence, and they fail in different ways.

A perceptual hash is **not** a judgement that two images are the same. It is a
candidate for a person to confirm, in the same way the duplicate detector
never merges records on its own.
"""
from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass

#: Side length of the grid each hash is computed from. 8 gives a 64-bit hash,
#: which is the standard trade-off: small enough to compare cheaply, large
#: enough that unrelated agricultural photographs do not collide.
HASH_SIZE = 8

#: Hamming distance at or below which two images are proposed as the same
#: picture. Measured on re-encoded and resized copies: an identical photograph
#: saved at a different quality typically differs by 0-4 bits, while two
#: different photographs of the same crop differ by well over 20. Ten leaves
#: headroom without pulling in genuinely different images.
NEAR_DUPLICATE_DISTANCE = 10

#: A hash with fewer set bits than this (or fewer clear bits) carries almost no
#: structure. Testing found why this matters: a solid-colour image hashes to
#: 0000000000000000, so without this guard every blank placeholder, spacer and
#: "image not available" tile in a collection is proposed as a duplicate of
#: every other one. A degenerate hash is not evidence of anything, so
#: deduplication falls back to exact sha256 for these.
MIN_STRUCTURE_BITS = 4


class ImageDecodeError(ValueError):
    """The bytes are not an image this platform can read.

    Raised rather than returning a null hash, because a null hash would
    silently group every unreadable file together as duplicates of each other.
    """


@dataclass(frozen=True)
class ImageFingerprint:
    """Everything derivable from the bytes themselves."""

    #: Exact-match identity. Two files with the same sha256 are byte identical.
    sha256: str
    #: 16 hex characters = 64 bits.
    difference_hash: str
    average_hash: str
    width: int
    height: int
    #: "JPEG", "PNG", "WEBP"...
    image_format: str | None
    #: Pillow's mode: "RGB", "L", "P", "RGBA"...
    mode: str
    size_bytes: int
    #: True when the file carries EXIF. Agricultural field photographs often
    #: carry GPS, which is why this is surfaced rather than ignored.
    has_exif: bool = False

    @property
    def is_degenerate(self) -> bool:
        """Whether the perceptual hash is too featureless to compare.

        A blank or near-blank image produces an all-zero hash, which would
        otherwise match every other blank image.
        """
        return not has_structure(self.difference_hash)

    @property
    def megapixels(self) -> float:
        return round((self.width * self.height) / 1_000_000, 3)

    @property
    def aspect_ratio(self) -> float:
        return round(self.width / self.height, 4) if self.height else 0.0

    def as_dict(self) -> dict:
        return {
            "sha256": self.sha256,
            "difference_hash": self.difference_hash,
            "average_hash": self.average_hash,
            "width": self.width,
            "height": self.height,
            "image_format": self.image_format,
            "mode": self.mode,
            "size_bytes": self.size_bytes,
            "has_exif": self.has_exif,
            "megapixels": self.megapixels,
            "aspect_ratio": self.aspect_ratio,
            "is_degenerate": self.is_degenerate,
        }


def _bits_to_hex(bits: list[bool]) -> str:
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    # Two hex characters per byte, so the string length is stable and
    # comparable regardless of leading zero bits.
    return f"{value:0{len(bits) // 4}x}"


def difference_hash(image, hash_size: int = HASH_SIZE) -> str:
    """Compare each pixel with its right-hand neighbour.

    Resized to ``hash_size + 1`` columns so there are exactly ``hash_size``
    comparisons per row. Robust to brightness and contrast shifts, because it
    encodes gradients rather than absolute values.
    """
    from PIL import Image

    small = image.convert("L").resize(
        (hash_size + 1, hash_size), Image.Resampling.LANCZOS
    )
    pixels = list(small.getdata())
    bits: list[bool] = []
    for row in range(hash_size):
        offset = row * (hash_size + 1)
        for column in range(hash_size):
            bits.append(pixels[offset + column] > pixels[offset + column + 1])
    return _bits_to_hex(bits)


def average_hash(image, hash_size: int = HASH_SIZE) -> str:
    """Compare each pixel with the image's mean brightness."""
    from PIL import Image

    small = image.convert("L").resize((hash_size, hash_size), Image.Resampling.LANCZOS)
    pixels = list(small.getdata())
    mean = sum(pixels) / len(pixels)
    return _bits_to_hex([pixel > mean for pixel in pixels])


def hamming_distance(left: str, right: str) -> int:
    """Differing bits between two hex hashes.

    Hashes of different lengths are not comparable, and returning 0 for that
    case would read as "identical", so it raises instead.
    """
    if len(left) != len(right):
        raise ValueError(
            f"Cannot compare a {len(left)}-character hash with a "
            f"{len(right)}-character one; they encode different hash sizes."
        )
    return bin(int(left, 16) ^ int(right, 16)).count("1")


def fingerprint(data: bytes) -> ImageFingerprint:
    """Everything derivable from the image bytes.

    Deliberately does not keep the decoded image: the caller decides whether
    the binary may be retained at all, and that is a permission question, not
    a hashing one.
    """
    if not data:
        raise ImageDecodeError("No image data was supplied.")

    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as exc:  # pragma: no cover - Pillow is a hard dependency
        raise ImageDecodeError(
            "Pillow is not installed, so images cannot be analysed."
        ) from exc

    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            width, height = image.size
            image_format = image.format
            mode = image.mode
            has_exif = bool(getattr(image, "_getexif", lambda: None)())
            return ImageFingerprint(
                sha256=hashlib.sha256(data).hexdigest(),
                difference_hash=difference_hash(image),
                average_hash=average_hash(image),
                width=width,
                height=height,
                image_format=image_format,
                mode=mode,
                size_bytes=len(data),
                has_exif=has_exif,
            )
    except UnidentifiedImageError as exc:
        raise ImageDecodeError(
            "These bytes are not a recognised image format."
        ) from exc
    except OSError as exc:
        # Pillow raises OSError for a truncated or corrupt file.
        raise ImageDecodeError(f"The image could not be decoded: {exc}") from exc


def has_structure(hash_hex: str, *, minimum: int = MIN_STRUCTURE_BITS) -> bool:
    """Whether a hash carries enough structure to be worth comparing.

    An image of a single flat colour yields all zeros; a fully saturated one
    yields all ones. Neither says anything about which picture it is.
    """
    if not hash_hex:
        return False
    set_bits = bin(int(hash_hex, 16)).count("1")
    clear_bits = (len(hash_hex) * 4) - set_bits
    return min(set_bits, clear_bits) >= minimum


def is_near_duplicate(
    left: str, right: str, *, threshold: int = NEAR_DUPLICATE_DISTANCE
) -> bool:
    """Whether two perceptual hashes are close enough to propose as the same.

    Returns False for a featureless hash on either side, however close the
    distance is: two blank images being bit-identical is not evidence that
    they are the same photograph.
    """
    if not has_structure(left) or not has_structure(right):
        return False
    return hamming_distance(left, right) <= threshold
