"""Controlled vocabularies shared across the knowledge schema."""
from __future__ import annotations

import enum


class UserRole(str, enum.Enum):
    """Role-based access control, with real separation of duties.

    These are not seniority tiers with a bit more access each. They separate
    *different kinds of act*, because the acts carry different risks and
    should not accumulate in one person by default:

    ``ADMIN``
        System administration: accounts, roles and configuration.
    ``DATA_COLLECTOR``
        Registers sources and runs collection. Cannot grant permission to use
        a source, cannot approve knowledge and cannot publish -- so the person
        who wants the data is not the person who decides it may be taken.
    ``PERMISSION_OFFICER``
        Records source permissions and their legal basis. Deliberately split
        from collection: whoever benefits from a grant should not be the one
        recording that it exists.
    ``REVIEWER``
        Works the review queue and approves ordinary knowledge.
    ``SUBJECT_MATTER_REVIEWER``
        Additionally required for high-risk veterinary and agro-chemical
        recommendations, where a wrong dose causes real harm.
    ``PUBLISHER``
        Releases approved knowledge as a package. Approving content and
        releasing it are different acts, so one role does not do both.
    ``VIEWER``
        Read-only.
    """

    ADMIN = "admin"
    DATA_COLLECTOR = "data_collector"
    PERMISSION_OFFICER = "permission_officer"
    REVIEWER = "reviewer"
    SUBJECT_MATTER_REVIEWER = "subject_matter_reviewer"
    PUBLISHER = "publisher"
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


class EntityType(str, enum.Enum):
    """What a knowledge-graph node represents.

    Generic on purpose: a new agricultural domain adds a member here rather
    than a new table, so the graph can grow without a migration per concept.
    """

    # --- plants and taxonomy
    CROP = "crop"
    CROP_VARIETY = "crop_variety"
    SPECIES = "species"
    WEED = "weed"
    TREE = "tree"
    MEDICINAL_PLANT = "medicinal_plant"

    # --- soil, water, climate
    SOIL_TYPE = "soil_type"
    SOIL_PROPERTY = "soil_property"
    NUTRIENT = "nutrient"
    FERTILIZER = "fertilizer"
    ORGANIC_AMENDMENT = "organic_amendment"
    IRRIGATION_METHOD = "irrigation_method"
    WATER_REQUIREMENT = "water_requirement"
    CLIMATE_CONDITION = "climate_condition"
    WEATHER_CONDITION = "weather_condition"

    # --- plant health
    DISEASE = "disease"
    PEST = "pest"
    PATHOGEN = "pathogen"
    MICROORGANISM = "microorganism"
    SYMPTOM = "symptom"
    TREATMENT = "treatment"
    PREVENTIVE_MEASURE = "preventive_measure"

    # --- practice
    CULTIVATION_METHOD = "cultivation_method"
    AGRICULTURAL_PRACTICE = "agricultural_practice"
    GROWTH_STAGE = "growth_stage"
    EQUIPMENT = "equipment"

    # --- animals
    LIVESTOCK = "livestock"
    POULTRY = "poultry"
    AQUATIC_ORGANISM = "aquatic_organism"

    # --- context and provenance
    REGION = "region"
    INSTITUTION = "institution"
    RESEARCH_PAPER = "research_paper"
    RESEARCH_STUDY = "research_study"
    DOCUMENT = "document"
    CLAIM = "claim"
    EVIDENCE = "evidence"
    SCHEME = "scheme"
    OTHER = "other"


class RelationshipType(str, enum.Enum):
    """A typed edge. The vocabulary is closed so traversal stays predictable."""

    BELONGS_TO_SPECIES = "belongs_to_species"
    BELONGS_TO_TAXONOMY = "belongs_to_taxonomy"
    IS_VARIETY_OF = "is_variety_of"
    GROWS_IN_SOIL = "grows_in_soil"
    REQUIRES_NUTRIENT = "requires_nutrient"
    REQUIRES_CLIMATE = "requires_climate"
    REQUIRES_WATER = "requires_water"
    AFFECTED_BY_PEST = "affected_by_pest"
    AFFECTED_BY_DISEASE = "affected_by_disease"
    CAUSED_BY_ORGANISM = "caused_by_organism"
    HOSTS_PATHOGEN = "hosts_pathogen"
    CAUSES_SYMPTOM = "causes_symptom"
    DEFICIENCY_CAUSES_SYMPTOM = "deficiency_causes_symptom"
    TREATED_BY = "treated_by"
    TREATMENT_ADDRESSES = "treatment_addresses"
    PREVENTED_BY = "prevented_by"
    HAS_GROWTH_STAGE = "has_growth_stage"
    CULTIVATED_BY = "cultivated_by"
    USES_EQUIPMENT = "uses_equipment"
    SUITABLE_FOR_REGION = "suitable_for_region"
    FEEDS_ON = "feeds_on"
    SUPPORTED_BY_EVIDENCE = "supported_by_evidence"
    CONTRADICTED_BY_EVIDENCE = "contradicted_by_evidence"
    EXTRACTED_FROM_DOCUMENT = "extracted_from_document"
    PUBLISHED_BY = "published_by"
    STUDIES = "studies"
    RELATED_TO = "related_to"

    @classmethod
    def numeric_conflict_candidates(cls) -> frozenset[RelationshipType]:
        """Edge types where two sources commonly disagree on a value."""
        return frozenset(
            {
                cls.REQUIRES_NUTRIENT,
                cls.REQUIRES_WATER,
                cls.REQUIRES_CLIMATE,
                cls.GROWS_IN_SOIL,
            }
        )


class JobState(str, enum.Enum):
    """Lifecycle of a durable background job.

    ``DEAD_LETTERED`` is distinct from ``FAILED``: a failed job may still be
    retried automatically, whereas a dead-lettered one has exhausted its
    attempts and needs a person to look at it.
    """

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    RETRYING = "retrying"
    CANCELLED = "cancelled"
    DEAD_LETTERED = "dead_lettered"

    @classmethod
    def terminal(cls) -> frozenset[JobState]:
        """States from which a job will not run again on its own."""
        return frozenset({cls.COMPLETED, cls.CANCELLED, cls.DEAD_LETTERED})

    @classmethod
    def runnable(cls) -> frozenset[JobState]:
        return frozenset({cls.QUEUED, cls.RETRYING})


class WorkerState(str, enum.Enum):
    STARTING = "starting"
    IDLE = "idle"
    BUSY = "busy"
    DRAINING = "draining"
    STOPPED = "stopped"
    #: No heartbeat within the expected window; its leases are reclaimable.
    LOST = "lost"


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


class DocumentStatus(str, enum.Enum):
    """Lifecycle of one retained document.

    The states are ordered by the path a document actually takes, and two of
    them exist specifically to keep failures visible:

    ``PERMISSION_BLOCKED``
        The owning source does not hold ``extraction_allowed``. The document is
        recorded as *known about* but nothing of its content is fetched or
        stored. This is the state every TNAU document would occupy today.
    ``EXTRACTION_FAILED``
        Extraction was attempted and did not succeed. Kept distinct from
        "extracted with no text", so a parser bug is never mistaken for an
        empty source document.
    """

    DISCOVERED = "discovered"
    PERMISSION_BLOCKED = "permission_blocked"
    QUEUED = "queued"
    EXTRACTING = "extracting"
    EXTRACTED = "extracted"
    EXTRACTION_FAILED = "extraction_failed"
    NEEDS_REVIEW = "needs_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    ARCHIVED = "archived"

    @classmethod
    def terminal(cls) -> frozenset[DocumentStatus]:
        """States from which no further automatic processing happens."""
        return frozenset({cls.APPROVED, cls.REJECTED, cls.ARCHIVED})

    @classmethod
    def retryable(cls) -> frozenset[DocumentStatus]:
        """States a retry may legitimately start from."""
        return frozenset({cls.EXTRACTION_FAILED, cls.DISCOVERED, cls.QUEUED})


class AgriculturalCategory(str, enum.Enum):
    """The 20 agricultural categories a document may be classified into.

    Multi-label by design: a paper on groundnut leaf miner belongs to crop
    cultivation, plant pests and crop protection at once. Forcing a single
    label would lose two of those.

    Distinct from :class:`KnowledgeCategory`, which is the coarser grouping
    used for sources and knowledge records. This enum is the document-level
    classification vocabulary.
    """

    AGRICULTURE = "agriculture"
    HORTICULTURE = "horticulture"
    CROP_CULTIVATION = "crop_cultivation"
    SOIL_SCIENCE = "soil_science"
    SOIL_NUTRIENTS = "soil_nutrients"
    NUTRIENT_DEFICIENCY = "nutrient_deficiency"
    PLANT_DISEASES = "plant_diseases"
    PLANT_PESTS = "plant_pests"
    CROP_PROTECTION = "crop_protection"
    CROP_IMPROVEMENT = "crop_improvement"
    SEEDS_AND_VARIETIES = "seeds_and_varieties"
    LIVESTOCK = "livestock"
    POULTRY = "poultry"
    FISHERIES = "fisheries"
    FORESTRY = "forestry"
    MEDICINAL_PLANTS = "medicinal_plants"
    ORGANIC_FARMING = "organic_farming"
    IRRIGATION = "irrigation"
    AGRICULTURAL_ENGINEERING = "agricultural_engineering"
    AGRICULTURAL_RESEARCH = "agricultural_research"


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


class EvidenceStance(str, enum.Enum):
    """What a piece of evidence does to a claim.

    ``CONTRADICTS`` is a first-class value: conflicting sources are recorded
    and surfaced, never silently dropped in favour of the agreeable one.
    """

    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    QUALIFIES = "qualifies"
    CONTEXT = "context"


class EvidenceStrength(str, enum.Enum):
    """Transparent strength grade, set by a reviewer from stated factors.

    Deliberately separate from any model confidence score: an opaque number
    from a language model is not a measure of scientific support.
    """

    UNGRADED = "ungraded"
    WEAK = "weak"
    MODERATE = "moderate"
    STRONG = "strong"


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
