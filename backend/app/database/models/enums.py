"""Controlled vocabularies shared across the knowledge schema."""
from __future__ import annotations

import enum


class UserRole(str, enum.Enum):
    """Role-based access control.

    ``ADMIN`` manages sources, permissions and publishing.
    ``REVIEWER`` may approve ordinary knowledge records.
    ``SUBJECT_MATTER_REVIEWER`` is additionally required to approve high-risk
    veterinary and agro-chemical recommendations.
    ``VIEWER`` is read-only.
    """

    ADMIN = "admin"
    REVIEWER = "reviewer"
    SUBJECT_MATTER_REVIEWER = "subject_matter_reviewer"
    VIEWER = "viewer"


class PermissionStatus(str, enum.Enum):
    """Source permission ladder.

    These are DISTINCT grants. None of them implies any other: a source that
    allows discovery does not thereby allow extraction, and a source that
    allows extraction does not thereby allow redistribution.
    """

    PENDING = "pending"
    DISCOVERY_ALLOWED = "discovery_allowed"
    EXTRACTION_ALLOWED = "extraction_allowed"
    DERIVATIVE_USE_ALLOWED = "derivative_use_allowed"
    REDISTRIBUTION_ALLOWED = "redistribution_allowed"
    RESTRICTED = "restricted"
    REJECTED = "rejected"


class CollectionScope(str, enum.Enum):
    SINGLE_PAGE = "single_page"
    SELECTED_SECTION = "selected_section"
    DOMAIN_DISCOVERY = "domain_discovery"


class KnowledgeCategory(str, enum.Enum):
    AGRICULTURE = "agriculture"
    HORTICULTURE = "horticulture"
    SOIL_SCIENCE = "soil_science"
    PLANT_NUTRITION = "plant_nutrition"
    PLANT_HEALTH = "plant_health"
    LIVESTOCK = "livestock"
    VETERINARY = "veterinary"
    FISHERIES = "fisheries"
    FORESTRY = "forestry"
    MEDICINAL_PLANTS = "medicinal_plants"
    MACHINERY = "machinery"
    ORGANIC_FARMING = "organic_farming"
    RESEARCH = "research"
    OTHER = "other"


class JobType(str, enum.Enum):
    DISCOVERY_AUDIT = "discovery_audit"
    CONTENT_EXTRACTION = "content_extraction"
    AI_STRUCTURING = "ai_structuring"
    PACKAGE_BUILD = "package_build"


class JobStatus(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    BLOCKED_BY_PERMISSION = "blocked_by_permission"


class PageDiscoveryStatus(str, enum.Enum):
    DISCOVERED = "discovered"
    ROBOTS_DISALLOWED = "robots_disallowed"
    OUT_OF_SCOPE = "out_of_scope"
    EXTERNAL = "external"
    ERROR = "error"
    EXTRACTED = "extracted"


class ReviewState(str, enum.Enum):
    PENDING = "pending"
    NEEDS_CORRECTION = "needs_correction"
    POSSIBLE_DUPLICATE = "possible_duplicate"
    CONFLICTING = "conflicting"
    HIGH_RISK = "high_risk"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class VerificationStatus(str, enum.Enum):
    UNVERIFIED = "unverified"
    MACHINE_EXTRACTED = "machine_extracted"
    HUMAN_REVIEWED = "human_reviewed"
    EXPERT_VERIFIED = "expert_verified"
    DISPUTED = "disputed"


class EvidenceClass(str, enum.Enum):
    """How strongly a claim is supported. Research findings are deliberately
    kept separate from established extension recommendations."""

    PEER_REVIEWED = "peer_reviewed"
    GOVERNMENT_EXTENSION = "government_extension"
    UNIVERSITY_EXTENSION = "university_extension"
    INDUSTRY = "industry"
    TRADITIONAL_PRACTICE = "traditional_practice"
    EXPERIMENTAL_RESEARCH = "experimental_research"
    UNSOURCED = "unsourced"


class RiskLevel(str, enum.Enum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"


class DuplicateMethod(str, enum.Enum):
    URL_CANONICAL = "url_canonical"
    CONTENT_SHA256 = "content_sha256"
    SIMHASH = "simhash"
    MINHASH = "minhash"
    SCIENTIFIC_NAME = "scientific_name"
    CLAIM_COMPARISON = "claim_comparison"
    SEMANTIC = "semantic"


class PackageStatus(str, enum.Enum):
    DRAFT = "draft"
    BUILDING = "building"
    VALIDATING = "validating"
    VALIDATED = "validated"
    PUBLISHED = "published"
    DEPRECATED = "deprecated"
    FAILED = "failed"


class TranslationStatus(str, enum.Enum):
    MACHINE = "machine"
    HUMAN_REVIEWED = "human_reviewed"
    APPROVED = "approved"
    REJECTED = "rejected"
