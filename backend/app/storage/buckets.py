"""The four Foundry storage buckets and the rules that govern each one.

Every bucket is PRIVATE. Nothing here ever makes an object publicly readable:
a client that needs an object receives a short-lived signed URL minted by the
backend, or the bytes are streamed through the API. The Supabase secret key
never leaves the server.

Each bucket also declares the permission capability a source must hold before
anything belonging to that source may be written into it. This is the same
gate as the rest of the platform -- :mod:`app.collectors.permissions` -- so
storage cannot become a side door around the permission ledger.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from app.collectors.permissions import Capability


class Bucket(str, Enum):
    """The buckets provisioned in the Supabase project (ap-south-1, Mumbai).

    These names must match the existing buckets exactly. Nothing in the
    platform creates buckets; a missing bucket is reported as a configuration
    error rather than silently provisioned, so a typo can never cause a
    duplicate bucket to appear alongside the real one.
    """

    SOURCE_DOCUMENTS = "source-documents"
    AGRICULTURAL_IMAGES = "agricultural-images"
    KNOWLEDGE_PACKAGES = "knowledge-packages"
    AI_MODELS = "ai-models"


@dataclass(frozen=True)
class BucketPolicy:
    """Least-privilege rules applied before any object is written.

    Attributes:
        description: What the bucket is for.
        required_capability: The source permission that must be recorded
            before an object belonging to that source may be stored. ``None``
            means the bucket holds no third-party source material, so no
            source permission applies (it still requires an authenticated
            administrator).
        allowed_content_types: Exact MIME types accepted. An unlisted type is
            refused rather than stored under a guessed type.
        max_bytes: Hard upload ceiling.
        public: Always ``False``. Present so that an attempt to make a bucket
            public is a visible code change rather than a console click.
    """

    description: str
    required_capability: Capability | None
    allowed_content_types: frozenset[str]
    max_bytes: int
    public: bool = False
    notes: tuple[str, ...] = field(default_factory=tuple)


_MB = 1024 * 1024

# Ceilings below are kept at or under the limits configured on the real
# Supabase buckets (verified 2026-12-16: source-documents, knowledge-packages
# and ai-models 50 MB; agricultural-images 10 MB). Declaring a LOOSER limit
# here would let an upload pass local validation and then be rejected by
# Supabase, turning a clear client error into an upstream failure. The health
# check compares these against the live values and reports any drift.

BUCKET_POLICIES: dict[Bucket, BucketPolicy] = {
    Bucket.SOURCE_DOCUMENTS: BucketPolicy(
        description=(
            "Retained source documents (HTML snapshots, PDFs) for sources that "
            "have recorded extraction permission."
        ),
        # The central rule: a document may only be retained once the owning
        # source records extraction_allowed with a legal basis.
        required_capability=Capability.EXTRACT_CONTENT,
        allowed_content_types=frozenset(
            {
                "text/html",
                "application/xhtml+xml",
                "application/pdf",
                "text/plain",
                "application/json",
            }
        ),
        max_bytes=50 * _MB,
        notes=(
            "TNAU currently holds discovery_allowed only, so no TNAU document "
            "may be written here.",
        ),
    ),
    Bucket.AGRICULTURAL_IMAGES: BucketPolicy(
        description="Image binaries for sources with an image-level grant.",
        # Image binaries are never covered by a site-wide text permission.
        required_capability=Capability.DOWNLOAD_IMAGES,
        allowed_content_types=frozenset(
            {"image/jpeg", "image/png", "image/webp", "image/gif", "image/tiff"}
        ),
        max_bytes=10 * _MB,
        notes=(
            "Discovering an image is not a licence to download it. This bucket "
            "requires a separate image-level permission on the source.",
        ),
    ),
    Bucket.KNOWLEDGE_PACKAGES: BucketPolicy(
        description="Built, validated and signed distributable knowledge packages.",
        # A package redistributes source-derived material.
        required_capability=Capability.REDISTRIBUTE,
        allowed_content_types=frozenset(
            {
                "application/octet-stream",
                "application/zip",
                "application/x-sqlite3",
                "application/json",
            }
        ),
        max_bytes=50 * _MB,
        notes=(
            "Every contributing source must hold redistribution permission "
            "before a package containing its material is stored or served.",
        ),
    ),
    Bucket.AI_MODELS: BucketPolicy(
        description="Model artefacts and prompt assets owned by the platform.",
        # Platform-owned material: no third-party source permission applies.
        required_capability=None,
        allowed_content_types=frozenset(
            {
                "application/octet-stream",
                "application/json",
                "text/plain",
                "application/zip",
            }
        ),
        max_bytes=50 * _MB,
        notes=("Platform-owned artefacts only; never third-party source content.",),
    ),
}


def policy_for(bucket: Bucket) -> BucketPolicy:
    return BUCKET_POLICIES[bucket]


def bucket_reference() -> list[dict]:
    """Serialisable bucket configuration for the health and settings screens."""
    return [
        {
            "bucket": bucket.value,
            "description": policy.description,
            "private": not policy.public,
            "required_capability": (
                policy.required_capability.value if policy.required_capability else None
            ),
            "allowed_content_types": sorted(policy.allowed_content_types),
            "max_bytes": policy.max_bytes,
            "notes": list(policy.notes),
        }
        for bucket, policy in BUCKET_POLICIES.items()
    ]
