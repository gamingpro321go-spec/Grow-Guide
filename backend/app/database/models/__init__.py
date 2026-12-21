"""All ORM models.

Importing this package registers every table on ``Base.metadata``, which is
what Alembic autogenerate and the test fixtures rely on.
"""
from app.database.base import Base
from app.database.models.agronomy import (
    Crop,
    CropVariety,
    CultivationPractice,
    Nutrient,
    NutrientDeficiency,
    SoilType,
)
from app.database.models.animal import (
    FeedRecord,
    FisheriesSpecies,
    LivestockBreed,
    LivestockSpecies,
)
from app.database.models.domains import ForestryRecord, MedicinalPlant, ResearchStudy
from app.database.models.enums import (
    AgriculturalCategory,
    CollectionScope,
    DocumentStatus,
    DuplicateMethod,
    EntityType,
    EvidenceClass,
    EvidenceStance,
    EvidenceStrength,
    JobState,
    JobStatus,
    JobType,
    KnowledgeCategory,
    PackageStatus,
    PageDiscoveryStatus,
    PermissionStatus,
    RelationshipType,
    ReviewState,
    RiskLevel,
    TranslationStatus,
    UserRole,
    VerificationStatus,
    WorkerState,
)
from app.database.models.evidence import ClaimRevision, EvidenceEvent, EvidenceRecord
from app.database.models.graph import GraphEntity, GraphEvent, GraphRelationship
from app.database.models.jobs import BackgroundJob, JobEvent, WorkerRegistration
from app.database.models.knowledge import (
    KnowledgeClaim,
    KnowledgeRecord,
    RegionalRecommendation,
    Translation,
)
from app.database.models.plant_health import (
    Disease,
    ManagementPractice,
    Pathogen,
    Pest,
    Symptom,
)
from app.database.models.publishing import (
    AuditLog,
    KnowledgePackage,
    ModelRegistry,
    PackageVersion,
)
from app.database.models.review import ConflictRecord, DuplicateCandidate, ReviewQueueItem
from app.database.models.sources import (
    DocumentCategory,
    DocumentSection,
    ImageAsset,
    IngestionJob,
    KnowledgeSource,
    SourceDocument,
    SourcePage,
    SourcePageObservation,
    SourcePermission,
)
from app.database.models.submissions import UserSubmission
from app.database.models.taxonomy import (
    Species,
    SpeciesName,
    TaxonomicRelationship,
    TaxonomicSynonym,
    TaxonomyImport,
)
from app.database.models.user import User

__all__ = [
    "Base",
    # sources
    "KnowledgeSource",
    "SourcePermission",
    "IngestionJob",
    "SourcePage",
    "SourcePageObservation",
    "SourceDocument",
    "DocumentSection",
    "DocumentCategory",
    "ImageAsset",
    # taxonomy
    "Species",
    "SpeciesName",
    "TaxonomicSynonym",
    "TaxonomicRelationship",
    "TaxonomyImport",
    # agronomy
    "Crop",
    "CropVariety",
    "CultivationPractice",
    "SoilType",
    "Nutrient",
    "NutrientDeficiency",
    # plant health
    "Pathogen",
    "Disease",
    "Pest",
    "Symptom",
    "ManagementPractice",
    # animal
    "LivestockSpecies",
    "LivestockBreed",
    "FeedRecord",
    "FisheriesSpecies",
    # other domains
    "ForestryRecord",
    "MedicinalPlant",
    "ResearchStudy",
    # knowledge
    "KnowledgeRecord",
    "KnowledgeClaim",
    "RegionalRecommendation",
    "Translation",
    # review
    "DuplicateCandidate",
    "ConflictRecord",
    "ReviewQueueItem",
    # publishing
    "KnowledgePackage",
    "PackageVersion",
    "ModelRegistry",
    "AuditLog",
    # users
    "User",
    "UserSubmission",
    # enums
    "AgriculturalCategory",
    "CollectionScope",
    "DocumentStatus",
    "DuplicateMethod",
    "EntityType",
    "RelationshipType",
    "GraphEntity",
    "GraphRelationship",
    "GraphEvent",
    "EvidenceClass",
    "EvidenceStance",
    "EvidenceStrength",
    "EvidenceRecord",
    "EvidenceEvent",
    "ClaimRevision",
    "JobState",
    "JobStatus",
    "BackgroundJob",
    "JobEvent",
    "WorkerRegistration",
    "WorkerState",
    "JobType",
    "KnowledgeCategory",
    "PackageStatus",
    "PageDiscoveryStatus",
    "PermissionStatus",
    "ReviewState",
    "RiskLevel",
    "TranslationStatus",
    "UserRole",
    "VerificationStatus",
]
