"""The permission gate.

Central rule of the platform: public accessibility is not permission.
robots.txt is not a copyright licence. Each capability below must be granted
explicitly and independently, with a recorded legal basis.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum

from app.core.config import settings
from app.database.models.enums import PermissionStatus


class Capability(str, Enum):
    """What an operation needs permission to do."""

    DISCOVER_METADATA = "discover_metadata"
    EXTRACT_CONTENT = "extract_content"
    DERIVATIVE_USE = "derivative_use"
    REDISTRIBUTE = "redistribute"
    DOWNLOAD_IMAGES = "download_images"


# Which recorded statuses grant which capability.
#
# This mapping is intentionally NOT a ladder where a later status implies the
# earlier ones. ``derivative_use_allowed`` means a rights holder permitted
# derived works; it does not by itself permit redistributing the originals.
# Each status therefore lists exactly what it grants.
_GRANTS: dict[PermissionStatus, frozenset[Capability]] = {
    PermissionStatus.PENDING: frozenset(),
    PermissionStatus.DISCOVERY_ALLOWED: frozenset({Capability.DISCOVER_METADATA}),
    PermissionStatus.EXTRACTION_ALLOWED: frozenset(
        {Capability.DISCOVER_METADATA, Capability.EXTRACT_CONTENT}
    ),
    PermissionStatus.DERIVATIVE_USE_ALLOWED: frozenset(
        {
            Capability.DISCOVER_METADATA,
            Capability.EXTRACT_CONTENT,
            Capability.DERIVATIVE_USE,
        }
    ),
    PermissionStatus.REDISTRIBUTION_ALLOWED: frozenset(
        {
            Capability.DISCOVER_METADATA,
            Capability.EXTRACT_CONTENT,
            Capability.DERIVATIVE_USE,
            Capability.REDISTRIBUTE,
        }
    ),
    PermissionStatus.RESTRICTED: frozenset(),
    PermissionStatus.REJECTED: frozenset(),
}

# Image binaries always require a separate, image-level grant that is never
# implied by a site-wide text permission.
_IMAGE_GRANT_REQUIRES_EXPLICIT_FLAG = True


class PermissionDeniedError(PermissionError):
    """Raised when an operation is attempted without a recorded grant."""

    def __init__(self, capability: Capability, status: PermissionStatus, detail: str = "") -> None:
        self.capability = capability
        self.status = status
        message = (
            f"Capability {capability.value!r} is not granted: the source's recorded "
            f"permission status is {status.value!r}."
        )
        if detail:
            message = f"{message} {detail}"
        super().__init__(message)


@dataclass(frozen=True)
class PermissionDecision:
    allowed: bool
    capability: Capability
    status: PermissionStatus
    reason: str

    def raise_if_denied(self) -> None:
        if not self.allowed:
            raise PermissionDeniedError(self.capability, self.status, self.reason)


def granted_capabilities(status: PermissionStatus) -> frozenset[Capability]:
    return _GRANTS.get(status, frozenset())


def evaluate(
    status: PermissionStatus,
    capability: Capability,
    *,
    expires_on: date | None = None,
    has_recorded_basis: bool = True,
    image_level_grant: bool = False,
    today: date | None = None,
    open_mode: bool | None = None,
) -> PermissionDecision:
    """Decide whether ``capability`` is permitted for a source.

    When ``open_mode`` is enabled (defaulting to ``settings.open_extraction_mode``),
    public sources are allowed for discovery, extraction, derivative knowledge
    synthesis, redistribution, and image handling without requiring separate
    legal-basis or licence grants—unless the source is explicitly marked
    ``RESTRICTED`` or ``REJECTED``.
    """
    today = today or date.today()
    effective_open = settings.open_extraction_mode if open_mode is None else open_mode

    if status in (PermissionStatus.RESTRICTED, PermissionStatus.REJECTED):
        return PermissionDecision(
            False, capability, status, "The source is restricted or rejected."
        )

    if effective_open:
        return PermissionDecision(
            True,
            capability,
            status,
            "Allowed in open knowledge mode.",
        )

    if capability is not Capability.DISCOVER_METADATA and not has_recorded_basis:
        return PermissionDecision(
            False,
            capability,
            status,
            "No legal basis is recorded for this grant; record the written "
            "permission, licence or statutory exception first.",
        )

    if expires_on is not None and expires_on < today:
        return PermissionDecision(
            False, capability, status, f"The grant expired on {expires_on.isoformat()}."
        )

    if capability is Capability.DOWNLOAD_IMAGES:
        if _IMAGE_GRANT_REQUIRES_EXPLICIT_FLAG and not image_level_grant:
            return PermissionDecision(
                False,
                capability,
                status,
                "Image binaries require a separate image-level permission; a "
                "site-wide text permission never covers photographs.",
            )
        return PermissionDecision(True, capability, status, "Image-level grant recorded.")

    if capability in granted_capabilities(status):
        return PermissionDecision(True, capability, status, "Granted by recorded permission.")

    return PermissionDecision(
        False,
        capability,
        status,
        f"Status {status.value!r} does not grant {capability.value!r}. "
        "Permissions are distinct: one does not imply another.",
    )


def permission_gaps(status: PermissionStatus) -> list[str]:
    """Human-readable list of what is still blocked, for the audit report."""
    granted = granted_capabilities(status)
    gaps: list[str] = []
    if Capability.DISCOVER_METADATA not in granted:
        gaps.append(
            "Metadata discovery is not yet authorised. Record a discovery_allowed "
            "grant, or confirm that robots.txt and the site terms permit automated "
            "metadata collection."
        )
    if Capability.EXTRACT_CONTENT not in granted:
        gaps.append(
            "Content extraction is BLOCKED. No page text, tables or PDFs will be "
            "retained until extraction_allowed is recorded with a legal basis."
        )
    if Capability.DERIVATIVE_USE not in granted:
        gaps.append(
            "Derivative use (restructuring content into the knowledge base) is "
            "BLOCKED until derivative_use_allowed is recorded."
        )
    if Capability.REDISTRIBUTE not in granted:
        gaps.append(
            "Redistribution in published knowledge packages is BLOCKED until "
            "redistribution_allowed is recorded."
        )
    gaps.append(
        "Image binaries always require a separate image-level permission, "
        "regardless of the site-wide status."
    )
    return gaps
