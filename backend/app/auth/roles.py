"""What each role may actually do.

One table, consulted by the dependencies and served to the dashboard, so the
UI cannot drift from what the backend will accept. A screen that offers a
button the API refuses is worse than no button.

The mapping is **explicit per role**, never computed from a seniority rank.
The same reasoning as the source-permission grants: a ladder invites the
assumption that a "higher" role implies every lower one, and that assumption
is exactly how a collector quietly acquires the ability to grant themselves
permission to collect.

So ``DATA_COLLECTOR`` cannot record a permission, ``PERMISSION_OFFICER`` cannot
run a collection, and ``PUBLISHER`` cannot approve the knowledge it releases.
Those are the separations that matter; anyone who genuinely needs two of them
is given two accounts or the admin role, as a visible decision rather than an
accident of ordering.
"""
from __future__ import annotations

from enum import Enum

from app.database.models.enums import UserRole


class Capability(str, Enum):
    """A distinct kind of act, not a resource."""

    #: Read anything the platform holds.
    VIEW = "view"
    #: Register sources and run discovery or ingestion.
    COLLECT = "collect"
    #: Record that a source has granted permission, with its legal basis.
    RECORD_PERMISSION = "record_permission"
    #: Approve ordinary knowledge, evidence, entities and images.
    REVIEW = "review"
    #: Approve high-risk veterinary and agro-chemical recommendations.
    REVIEW_HIGH_RISK = "review_high_risk"
    #: Release approved knowledge as a distributable package.
    PUBLISH = "publish"
    #: Manage accounts, roles and system configuration.
    ADMINISTER = "administer"


#: Role -> capabilities. Written out in full, deliberately, so adding a role
#: forces a decision about every capability rather than inheriting a default.
ROLE_CAPABILITIES: dict[UserRole, frozenset[Capability]] = {
    UserRole.ADMIN: frozenset(
        {
            Capability.VIEW,
            Capability.COLLECT,
            Capability.RECORD_PERMISSION,
            Capability.REVIEW,
            Capability.PUBLISH,
            Capability.ADMINISTER,
        }
    ),
    UserRole.DATA_COLLECTOR: frozenset({Capability.VIEW, Capability.COLLECT}),
    UserRole.PERMISSION_OFFICER: frozenset(
        {Capability.VIEW, Capability.RECORD_PERMISSION}
    ),
    UserRole.REVIEWER: frozenset({Capability.VIEW, Capability.REVIEW}),
    UserRole.SUBJECT_MATTER_REVIEWER: frozenset(
        {Capability.VIEW, Capability.REVIEW, Capability.REVIEW_HIGH_RISK}
    ),
    UserRole.PUBLISHER: frozenset({Capability.VIEW, Capability.PUBLISH}),
    UserRole.VIEWER: frozenset({Capability.VIEW}),
}

#: Note what ADMIN does NOT hold: REVIEW_HIGH_RISK. A system administrator is
#: not thereby a veterinary or agro-chemical authority, and the one approval
#: where a wrong answer injures an animal or a person is the one an
#: administrator cannot grant themselves. This is the single most important
#: line in this file.

#: Short, user-facing explanation of each capability, for the dashboard.
CAPABILITY_DESCRIPTIONS: dict[Capability, str] = {
    Capability.VIEW: "Read sources, documents, knowledge and audit history.",
    Capability.COLLECT: (
        "Register sources and run discovery or ingestion, within whatever "
        "permission the source has already been granted."
    ),
    Capability.RECORD_PERMISSION: (
        "Record that a source has granted permission, together with the legal "
        "basis for it. Held separately from collection so the person who wants "
        "the data is not the person who decides it may be taken."
    ),
    Capability.REVIEW: (
        "Approve or dispute ordinary knowledge, evidence, graph facts, images "
        "and studies."
    ),
    Capability.REVIEW_HIGH_RISK: (
        "Approve veterinary and agro-chemical recommendations. Requires a "
        "recorded professional qualification, and is not held by "
        "administrators."
    ),
    Capability.PUBLISH: (
        "Release approved knowledge as a distributable package. Separate from "
        "review, because approving content and releasing it are different acts."
    ),
    Capability.ADMINISTER: "Manage accounts, roles and system configuration.",
}


def capabilities_for(role: UserRole) -> frozenset[Capability]:
    return ROLE_CAPABILITIES.get(role, frozenset())


def role_has(role: UserRole, capability: Capability) -> bool:
    return capability in capabilities_for(role)


def roles_with(capability: Capability) -> list[UserRole]:
    """Every role holding a capability, for an error message that helps."""
    return [role for role, caps in ROLE_CAPABILITIES.items() if capability in caps]


def capability_matrix() -> list[dict]:
    """The whole table, for the dashboard. Generated, never hand-maintained."""
    return [
        {
            "role": role.value,
            "capabilities": sorted(c.value for c in capabilities_for(role)),
            "missing": sorted(
                c.value for c in Capability if c not in capabilities_for(role)
            ),
        }
        for role in UserRole
    ]
