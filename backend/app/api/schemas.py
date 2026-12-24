"""Pydantic request/response models for the administration API."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.collectors.safety import BLOCKED_HOSTNAMES, forbidden_ip_reason
from app.collectors.urls import InvalidUrlError, normalise_url
from app.database.models.enums import (
    CollectionScope,
    DocumentStatus,
    EntityType,
    EvidenceClass,
    EvidenceStance,
    EvidenceStrength,
    JobState,
    JobStatus,
    JobType,
    KnowledgeCategory,
    PageDiscoveryStatus,
    PermissionStatus,
    RelationshipType,
    RiskLevel,
    UserRole,
    VerificationStatus,
    WorkerState,
)


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Auth -----------------------------------------------------------------


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in_minutes: int
    user: UserRead


class UserRead(ORMModel):
    id: uuid.UUID
    email: str
    full_name: str | None = None
    role: UserRole
    is_active: bool
    # Recorded for subject-matter reviewers, e.g. a veterinary registration
    # number. Never a password or any secret.
    qualification: str | None = None
    last_login_at: datetime | None = None
    created_at: datetime | None = None
    # Derived from the role table, so the dashboard shows what the backend
    # will actually accept rather than its own idea of it.
    capabilities: list[str] = Field(default_factory=list)


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=72)
    full_name: str | None = Field(default=None, max_length=200)
    role: UserRole = UserRole.VIEWER
    qualification: str | None = Field(default=None, max_length=500)


# --- Sources --------------------------------------------------------------


class SourceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=300)
    base_url: str = Field(max_length=2048)
    category: KnowledgeCategory
    organisation: str | None = Field(default=None, max_length=300)
    region: str | None = Field(default=None, max_length=200)
    country: str = Field(default="India", max_length=100)
    languages: list[str] = Field(default_factory=lambda: ["en"])
    collection_scope: CollectionScope = CollectionScope.SINGLE_PAGE
    scope_paths: list[str] = Field(default_factory=list)
    crawl_depth: int = Field(default=1, ge=0, le=10)
    permitted_file_types: list[str] = Field(default_factory=lambda: ["text/html"])
    collection_schedule: str | None = Field(default=None, max_length=100)
    # An administrator registering a source may only start at pending,
    # discovery_allowed, restricted or rejected. Stronger grants must be
    # recorded through the permission endpoint with a legal basis.
    permission_status: Literal[
        "pending", "discovery_allowed", "restricted", "rejected"
    ] = "pending"
    licence: str | None = Field(default=None, max_length=200)
    licence_url: str | None = Field(default=None, max_length=2048)
    attribution_text: str | None = None
    terms_url: str | None = Field(default=None, max_length=2048)
    notes: str | None = None
    request_delay_seconds: float | None = Field(default=None, ge=0, le=60)

    @field_validator("base_url")
    @classmethod
    def _validate_url(cls, v: str) -> str:
        try:
            parsed = normalise_url(v)
        except InvalidUrlError as exc:
            raise ValueError(str(exc)) from exc

        # Defence in depth: a source must never be registered against an
        # internal or metadata address. The collector would refuse the request
        # anyway, but refusing at registration keeps the allowlist clean.
        host = parsed.host
        if host in BLOCKED_HOSTNAMES:
            raise ValueError(f"Host {host!r} may not be registered as a source")
        reason = forbidden_ip_reason(host)
        if reason:
            raise ValueError(
                f"Host {host!r} is a {reason} and may not be registered as a source"
            )
        return parsed.canonical

    @field_validator("languages", "permitted_file_types", "scope_paths")
    @classmethod
    def _limit_lists(cls, v: list[str]) -> list[str]:
        if len(v) > 50:
            raise ValueError("At most 50 entries are allowed")
        return [item.strip() for item in v if item and item.strip()]


class SourceUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=300)
    organisation: str | None = Field(default=None, max_length=300)
    region: str | None = Field(default=None, max_length=200)
    languages: list[str] | None = None
    collection_scope: CollectionScope | None = None
    scope_paths: list[str] | None = None
    crawl_depth: int | None = Field(default=None, ge=0, le=10)
    permitted_file_types: list[str] | None = None
    collection_schedule: str | None = Field(default=None, max_length=100)
    licence: str | None = Field(default=None, max_length=200)
    licence_url: str | None = Field(default=None, max_length=2048)
    attribution_text: str | None = None
    terms_url: str | None = Field(default=None, max_length=2048)
    notes: str | None = None
    is_active: bool | None = None
    request_delay_seconds: float | None = Field(default=None, ge=0, le=60)


class PermissionRead(ORMModel):
    id: uuid.UUID
    status: PermissionStatus
    basis: str | None = None
    evidence_url: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    granted_on: date | None = None
    expires_on: date | None = None
    scope_notes: str | None = None
    is_current: bool
    created_at: datetime


class PermissionCreate(BaseModel):
    status: PermissionStatus
    # Required for anything beyond discovery: a status without a recorded
    # basis grants nothing (enforced in app.collectors.permissions).
    basis: str | None = Field(default=None, max_length=4000)
    evidence_url: str | None = Field(default=None, max_length=2048)
    evidence_document_path: str | None = Field(default=None, max_length=1024)
    contact_name: str | None = Field(default=None, max_length=200)
    contact_email: EmailStr | None = None
    granted_on: date | None = None
    expires_on: date | None = None
    scope_notes: str | None = None
    image_level_permission: bool | None = None

    @field_validator("status")
    @classmethod
    def _reject_unknown(cls, v: PermissionStatus) -> PermissionStatus:
        return v


class CapabilityState(BaseModel):
    capability: str
    allowed: bool
    reason: str


class SourceRead(ORMModel):
    id: uuid.UUID
    name: str
    slug: str
    base_url: str
    domain: str
    organisation: str | None = None
    category: KnowledgeCategory
    region: str | None = None
    country: str
    languages: list[str] = Field(default_factory=list)
    collection_scope: CollectionScope
    scope_paths: list[str] = Field(default_factory=list)
    crawl_depth: int
    permitted_file_types: list[str] = Field(default_factory=list)
    collection_schedule: str | None = None
    permission_status: PermissionStatus
    licence: str | None = None
    licence_url: str | None = None
    attribution_text: str | None = None
    terms_url: str | None = None
    robots_url: str | None = None
    notes: str | None = None
    is_active: bool
    request_delay_seconds: float
    created_at: datetime
    updated_at: datetime


class SourceDetail(SourceRead):
    capabilities: list[CapabilityState] = Field(default_factory=list)
    permission_gaps: list[str] = Field(default_factory=list)
    current_permission: PermissionRead | None = None
    permission_history: list[PermissionRead] = Field(default_factory=list)
    discovered_url_count: int = 0
    job_count: int = 0


# --- Jobs -----------------------------------------------------------------


class DiscoveryJobCreate(BaseModel):
    """Start a discovery-only audit. No content is retained by this job."""

    reference: str | None = Field(default=None, max_length=80, pattern=r"^[A-Za-z0-9_\-]*$")
    scope: CollectionScope | None = None
    max_depth: int | None = Field(default=None, ge=0, le=5)
    max_urls: int | None = Field(default=None, ge=1, le=5000)
    run_inline: bool = True


class JobRead(ORMModel):
    id: uuid.UUID
    reference: str
    source_id: uuid.UUID
    job_type: JobType
    status: JobStatus
    scope: CollectionScope
    max_depth: int
    max_urls: int
    started_at: datetime | None = None
    finished_at: datetime | None = None
    urls_discovered: int
    urls_fetched: int
    urls_disallowed: int
    external_domains_found: int
    error_count: int
    failure_reason: str | None = None
    created_at: datetime


class JobDetail(JobRead):
    report: dict[str, Any] = Field(default_factory=dict)
    errors: list[Any] = Field(default_factory=list)
    source_name: str | None = None


# --- Discovered pages -----------------------------------------------------


class PageRead(ORMModel):
    """The canonical record of a discovered URL, with its latest metadata."""

    id: uuid.UUID
    url: str
    canonical_url: str
    domain: str
    path_depth: int
    discovery_depth: int
    status: PageDiscoveryStatus
    is_external: bool
    robots_allowed: bool | None = None
    discovered_via: str | None = None
    section: str | None = None
    section_label: str | None = None
    inferred_category: str | None = None
    section_rule_version: str | None = None
    http_status: int | None = None
    content_type: str | None = None
    content_length: int | None = None
    last_modified: str | None = None
    sitemap_lastmod: str | None = None
    title: str | None = None
    detected_language: str | None = None
    error_message: str | None = None
    created_at: datetime
    # Discovery history. ``job_id`` is the job that FIRST found this URL and is
    # never reassigned; ``last_job_id`` is the most recent job that saw it.
    job_id: uuid.UUID | None = None
    last_job_id: uuid.UUID | None = None
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None
    observation_count: int = 0


class PageListResponse(BaseModel):
    items: list[PageRead]
    total: int
    limit: int
    offset: int


class PageObservationRead(ORMModel):
    """What ONE job saw at ONE URL. Immutable once written."""

    id: uuid.UUID
    job_id: uuid.UUID
    page_id: uuid.UUID
    canonical_url: str
    url: str
    observed_at: datetime
    path_depth: int
    discovery_depth: int
    status: PageDiscoveryStatus
    is_external: bool
    robots_allowed: bool | None = None
    discovered_via: str | None = None
    referrer_url: str | None = None
    section: str | None = None
    section_label: str | None = None
    inferred_category: str | None = None
    section_rule_version: str | None = None
    http_status: int | None = None
    content_type: str | None = None
    content_length: int | None = None
    last_modified: str | None = None
    sitemap_lastmod: str | None = None
    title: str | None = None
    detected_language: str | None = None
    error_message: str | None = None
    # Job reference (GG-INGEST-...), resolved for display.
    job_reference: str | None = None


class PageObservationListResponse(BaseModel):
    items: list[PageObservationRead]
    total: int
    limit: int
    offset: int


class PageHistoryResponse(BaseModel):
    """Every recorded observation of one canonical URL, oldest first."""

    page: PageRead
    observations: list[PageObservationRead]
    total: int
    note: str = (
        "Each row is one discovery job's own observation of this URL. Rows are "
        "never overwritten by a later audit."
    )


class SectionSummary(BaseModel):
    section: str
    label: str
    inferred_category: str | None = None
    url_count: int
    document_count: int = 0
    error_count: int = 0
    robots_disallowed: int = 0
    languages: dict[str, int] = Field(default_factory=dict)


class ExternalDomainSummary(BaseModel):
    domain: str
    reference_count: int
    is_registered: bool
    note: str


class InventoryReport(BaseModel):
    source: SourceRead
    latest_job: JobRead | None = None
    totals: dict[str, int]
    sections: list[SectionSummary]
    external_domains: list[ExternalDomainSummary]
    content_types: dict[str, int]
    languages: dict[str, int]
    status_breakdown: dict[str, int]
    policy_documents: list[dict[str, Any]] = Field(default_factory=list)
    permission_gaps: list[str] = Field(default_factory=list)
    robots: dict[str, Any] = Field(default_factory=dict)
    sitemaps: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[dict[str, Any]] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


# --- Documents ------------------------------------------------------------


class DocumentRead(ORMModel):
    id: uuid.UUID
    source_id: uuid.UUID
    source_name: str | None = None
    page_id: uuid.UUID | None = None
    url: str
    title: str | None = None
    author: str | None = None
    institution: str | None = None
    publication_date: date | None = None
    document_type: str | None = None
    mime_type: str | None = None
    byte_size: int | None = None
    content_sha256: str | None = None
    language: str | None = None
    detected_languages: dict[str, Any] = Field(default_factory=dict)
    page_count: int | None = None

    status: DocumentStatus
    status_reason: str | None = None
    extracted_at: datetime | None = None
    extraction_method: str | None = None
    extraction_version: str | None = None
    extraction_quality: float | None = None
    extraction_error: str | None = None
    extraction_attempts: int = 0
    character_count: int | None = None
    word_count: int | None = None
    needs_ocr: bool = False
    is_scanned: bool = False
    ocr_applied: bool = False
    ocr_confidence: float | None = None
    unreadable_pages: list[Any] = Field(default_factory=list)

    # Provenance travels with the document, not just with the source.
    permission_status_at_extraction: str | None = None
    licence: str | None = None
    attribution_text: str | None = None

    revision: int = 1
    is_current: bool = True
    supersedes_id: uuid.UUID | None = None
    reviewed_at: datetime | None = None
    review_notes: str | None = None

    section_count: int = 0
    # Populated by the router. The alias keeps model_validate() off the ORM's
    # own `categories` relationship, which holds DocumentCategory rows.
    categories: list[str] = Field(
        default_factory=list, validation_alias="category_values"
    )
    created_at: datetime
    updated_at: datetime


class DocumentDetail(DocumentRead):
    category_detail: list[dict[str, Any]] = Field(default_factory=list)
    revisions: list[dict[str, Any]] = Field(default_factory=list)
    original_text: str | None = None
    cleaned_text: str | None = None


class DocumentSectionRead(ORMModel):
    id: uuid.UUID
    ordinal: int
    kind: str
    text: str
    heading_level: int | None = None
    page_number: int | None = None
    section_path: str | None = None
    language: str | None = None
    # Row/column grid for table sections, preserved exactly as extracted.
    table_data: dict[str, Any] = Field(default_factory=dict)
    character_count: int | None = None


class DocumentListResponse(BaseModel):
    items: list[DocumentRead]
    total: int
    limit: int
    offset: int


class DocumentStatisticsResponse(BaseModel):
    total: int
    by_status: dict[str, int] = Field(default_factory=dict)
    by_category: dict[str, int] = Field(default_factory=dict)
    by_language: dict[str, int] = Field(default_factory=dict)
    sections: int = 0
    blocked_by_permission: int = 0
    needs_review: int = 0
    failed: int = 0


class DocumentIngestRequest(BaseModel):
    force: bool = Field(
        default=False,
        description="Re-fetch and re-extract even when the content is unchanged.",
    )


class DocumentReviewRequest(BaseModel):
    approved: bool
    notes: str | None = Field(default=None, max_length=4000)


class IngestResultRead(BaseModel):
    document: DocumentRead
    fetched: bool
    stored: bool
    extracted: bool
    unchanged: bool
    status: str
    byte_size: int | None = None
    content_sha256: str | None = None
    storage_key: str | None = None
    message: str | None = None
    section_count: int = 0
    extraction_quality: float | None = None
    extraction_error: str | None = None


# --- Taxonomy -------------------------------------------------------------


class SpeciesRead(ORMModel):
    id: uuid.UUID
    scientific_name: str
    accepted_name: str | None = None
    authorship: str | None = None
    rank: str | None = None
    kingdom: str | None = None
    phylum: str | None = None
    family: str | None = None
    genus: str | None = None
    specific_epithet: str | None = None
    infraspecific_epithet: str | None = None
    domains: list[Any] = Field(default_factory=list)
    external_ids: dict[str, Any] = Field(default_factory=dict)
    verification_status: VerificationStatus
    name_count: int = 0
    synonym_count: int = 0
    created_at: datetime
    updated_at: datetime


class SpeciesDetail(SpeciesRead):
    names: list[dict[str, Any]] = Field(default_factory=list)
    synonyms: list[dict[str, Any]] = Field(default_factory=list)
    notes: str | None = None


class SpeciesListResponse(BaseModel):
    items: list[SpeciesRead]
    total: int
    limit: int
    offset: int


class CatalogueStatisticsResponse(BaseModel):
    species_total: int
    by_kingdom: dict[str, int] = Field(default_factory=dict)
    by_family: dict[str, int] = Field(default_factory=dict)
    by_verification_status: dict[str, int] = Field(default_factory=dict)
    vernacular_names_total: int = 0
    vernacular_names_by_language: dict[str, int] = Field(default_factory=dict)
    synonyms_total: int = 0
    imports: list[dict[str, Any]] = Field(default_factory=list)


class TaxonomyImportRead(ORMModel):
    id: uuid.UUID
    authority: str
    dataset_key: str | None = None
    dataset_title: str | None = None
    dataset_version: str | None = None
    licence: str | None = None
    licence_url: str | None = None
    attribution: str | None = None
    source_url: str | None = None
    query: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime
    finished_at: datetime | None = None
    status: str
    records_seen: int = 0
    species_created: int = 0
    species_updated: int = 0
    species_skipped: int = 0
    names_created: int = 0
    synonyms_created: int = 0
    error_count: int = 0
    errors: list[Any] = Field(default_factory=list)
    notes: list[Any] = Field(default_factory=list)


class TaxonomySourceReference(BaseModel):
    authority: str
    dataset_title: str
    licence: str
    licence_url: str
    attribution: str
    doi: str
    verified_families: dict[str, int] = Field(default_factory=dict)
    groups: dict[str, list[str]] = Field(default_factory=dict)
    note: str


class ClaimReviewRequest(BaseModel):
    """A human decision on one claim."""

    decision: Literal["approve", "reject", "needs_correction"]
    notes: str | None = Field(
        default=None,
        max_length=4000,
        description=(
            "What you checked. This is the only record of why the decision "
            "was made, so write what you actually verified."
        ),
    )


class ClaimReviewResponse(BaseModel):
    claim_id: str
    decision: str
    verification_status: str
    risk_level: str
    reviewed_by: str
    reviewed_at: str | None = None
    expert_review: bool = False
    queue_state: str | None = None
    notes: str | None = None


class ReviewQueueItemRead(BaseModel):
    id: str
    claim_id: str | None = None
    record_id: str | None = None
    state: str
    priority: int
    requires_subject_matter_expert: bool
    reason: str | None = None
    claim_type: str | None = None
    statement: str | None = None
    crop_name: str | None = None
    region: str | None = None
    risk_level: str | None = None
    page_number: int | None = None
    citation: str | None = None
    source_url: str | None = None


class ReviewQueueResponse(BaseModel):
    items: list[ReviewQueueItemRead]
    total: int
    pending: int
    requiring_expert: int
    limit: int
    offset: int


class ReviewQueueBackfillResponse(BaseModel):
    examined: int
    queued: int
    already_queued: int


class ClaimProposalRequest(BaseModel):
    """Bounded by design, like every other extraction entry point."""

    max_claims: int = Field(
        default=40,
        ge=1,
        le=500,
        description=(
            "Stop after this many new claims from this document. A review "
            "queue nobody can finish is the same as no review queue."
        ),
    )


class ClaimProposalResponse(BaseModel):
    document_id: str
    record_id: str | None = None
    sections_seen: int = 0
    sections_eligible: int = 0
    claims_created: int = 0
    claims_existing: int = 0
    quantitative_claims: int = 0
    qualitative_claims: int = 0
    high_risk: int = 0
    skipped: dict[str, int] = Field(default_factory=dict)


class SpeciesImportRequest(BaseModel):
    """Bounded by design: an unbounded import gives no definite answer."""

    families: list[str] | None = Field(
        default=None, description="Verified family names, e.g. ['Poaceae']"
    )
    groups: list[str] | None = Field(
        default=None, description="Named family groups, e.g. ['cereals']"
    )
    species: list[str] | None = Field(
        default=None,
        description=(
            "Specific species by scientific name, e.g. ['Oryza sativa']. A "
            "family slice takes an arbitrary first N species, which for a "
            "14,000-species family will not contain the crops you care about."
        ),
    )
    max_species: int | None = Field(default=200, ge=1, le=20_000)
    per_family_limit: int | None = Field(default=None, ge=1, le=20_000)
    vernacular_limit: int = Field(default=20, ge=0, le=500)
    include_synonyms: bool = Field(
        default=False, description="One extra upstream request per species."
    )

    @field_validator("families", "groups", "species")
    @classmethod
    def _limit_selection(cls, v: list[str] | None) -> list[str] | None:
        if v is not None and len(v) > 100:
            raise ValueError("At most 100 entries are allowed")
        return v


class SpeciesImportResult(BaseModel):
    import_id: str
    status: str
    records_seen: int = 0
    species_created: int = 0
    species_updated: int = 0
    species_skipped: int = 0
    names_created: int = 0
    synonyms_created: int = 0
    errors: list[Any] = Field(default_factory=list)
    notes: list[Any] = Field(default_factory=list)
    families: dict[str, int] = Field(default_factory=dict)


# --- URL intake and ingestion preview -------------------------------------


class UrlIntakeRequest(BaseModel):
    """Supply URLs as a list, or as pasted text / CSV content.

    ``text`` accepts newline-separated URLs, a single-column list, or CSV with
    a url/link/href column. At least one of the two fields must be given.
    """

    urls: list[str] | None = Field(default=None, max_length=5000)
    text: str | None = Field(default=None, max_length=2_000_000)

    @field_validator("urls")
    @classmethod
    def _strip_urls(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        return [u.strip() for u in v if u and u.strip()]


class UrlVerdictRead(BaseModel):
    submitted: str
    outcome: str
    canonical_url: str | None = None
    domain: str | None = None
    section: str | None = None
    reason: str | None = None
    page_id: str | None = None


class UrlIntakeResponse(BaseModel):
    source_id: str
    source_name: str
    submitted_count: int
    accepted: int
    already_known: int
    external: int
    out_of_scope: int
    invalid: int
    duplicate_in_batch: int
    external_domains: dict[str, int] = Field(default_factory=dict)
    verdicts: list[UrlVerdictRead] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class FormatBucketRead(BaseModel):
    media_type: str
    count: int
    supported: bool
    may_need_ocr: bool
    note: str | None = None


class IngestionPreviewResponse(BaseModel):
    source_id: str
    source_name: str
    domain: str
    permission_status: str

    urls_total: int
    urls_internal: int
    urls_external: int
    by_discovery_method: dict[str, int] = Field(default_factory=dict)
    by_page_status: dict[str, int] = Field(default_factory=dict)
    by_section: dict[str, int] = Field(default_factory=dict)

    formats: list[FormatBucketRead] = Field(default_factory=list)
    supported_count: int = 0
    unsupported_count: int = 0
    unknown_type_count: int = 0
    may_need_ocr_count: int = 0
    image_count: int = 0

    documents_registered: int = 0
    documents_by_status: dict[str, int] = Field(default_factory=dict)
    duplicates_detected: int = 0
    failed_count: int = 0
    ready_to_process: int = 0
    awaiting_review: int = 0

    can_discover: bool = False
    can_fetch: bool = False
    permission_blockers: list[str] = Field(default_factory=list)
    ocr_available: bool = False
    ocr_detail: str | None = None
    next_actions: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class RegisterDocumentsRequest(BaseModel):
    """Create document rows from known URLs. Still fetches nothing."""

    limit: int = Field(default=500, ge=1, le=5000)


class RegisterDocumentsResponse(BaseModel):
    source_id: str
    registered: int
    already_present: int
    blocked_by_permission: int
    note: str


# --- Claims and evidence --------------------------------------------------


class ClaimRead(ORMModel):
    id: uuid.UUID
    record_id: uuid.UUID
    claim_type: str
    statement: str
    crop_name: str | None = None
    variety_name: str | None = None
    region: str | None = None
    season: str | None = None
    soil_type: str | None = None
    climate: str | None = None
    growth_stage: str | None = None
    value_numeric: float | None = None
    value_min: float | None = None
    value_max: float | None = None
    original_value_text: str | None = None
    original_unit: str | None = None
    normalised_unit: str | None = None
    source_id: uuid.UUID
    source_url: str
    source_document_id: uuid.UUID | None = None
    page_number: int | None = None
    section_reference: str | None = None
    quoted_excerpt: str | None = None
    publication_date: date | None = None
    language: str
    evidence_class: EvidenceClass
    verification_status: VerificationStatus
    risk_level: RiskLevel
    revision: int
    review_notes: str | None = None
    is_unsupported: bool = False
    evidence_count: int = 0
    contradicting_count: int = 0
    created_at: datetime
    updated_at: datetime


class EvidenceRead(ORMModel):
    id: uuid.UUID
    claim_id: uuid.UUID
    source_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    section_id: uuid.UUID | None = None
    research_study_id: uuid.UUID | None = None
    source_url: str | None = None
    page_number: int | None = None
    section_reference: str | None = None
    quoted_excerpt: str | None = None
    citation: str | None = None
    publication_date: date | None = None
    language: str
    evidence_class: EvidenceClass
    stance: EvidenceStance
    strength: EvidenceStrength
    quality_factors: dict[str, Any] = Field(default_factory=dict)
    extraction_method: str
    model_provider: str | None = None
    model_name: str | None = None
    # Diagnostic only. A model confidence score is never verification.
    model_confidence: float | None = None
    verification_status: VerificationStatus
    reviewed_at: datetime | None = None
    review_notes: str | None = None
    is_active: bool
    detached_reason: str | None = None
    created_at: datetime


class EvidenceEventRead(ORMModel):
    id: uuid.UUID
    created_at: datetime
    action: str
    actor_label: str | None = None
    from_status: str | None = None
    to_status: str | None = None
    notes: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class ClaimRevisionRead(ORMModel):
    id: uuid.UUID
    created_at: datetime
    revision: int
    changed_fields: list[Any] = Field(default_factory=list)
    change_reason: str | None = None
    verification_status: str | None = None
    actor_label: str | None = None
    snapshot: dict[str, Any] = Field(default_factory=dict)


class ClaimReadinessResponse(BaseModel):
    claim_id: str
    publishable: bool
    verification_status: str
    supporting_active: int = 0
    contradicting_active: int = 0
    human_verified_evidence: int = 0
    authoritative_evidence: int = 0
    open_conflicts: int = 0
    blockers: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ClaimDetail(ClaimRead):
    evidence: list[EvidenceRead] = Field(default_factory=list)
    revisions: list[ClaimRevisionRead] = Field(default_factory=list)
    conflicts: list[dict[str, Any]] = Field(default_factory=list)
    readiness: ClaimReadinessResponse | None = None


class ClaimListResponse(BaseModel):
    items: list[ClaimRead]
    total: int
    limit: int
    offset: int


class EvidenceListResponse(BaseModel):
    items: list[EvidenceRead]
    total: int
    limit: int
    offset: int


class EvidenceAttachRequest(BaseModel):
    document_id: uuid.UUID | None = None
    section_id: uuid.UUID | None = None
    research_study_id: uuid.UUID | None = None
    source_url: str | None = Field(default=None, max_length=2048)
    page_number: int | None = Field(default=None, ge=1)
    section_reference: str | None = Field(default=None, max_length=300)
    quoted_excerpt: str | None = Field(default=None, max_length=20000)
    citation: str | None = Field(default=None, max_length=4000)
    evidence_class: EvidenceClass = EvidenceClass.UNSOURCED
    stance: EvidenceStance = EvidenceStance.SUPPORTS
    strength: EvidenceStrength = EvidenceStrength.UNGRADED
    quality_factors: dict[str, Any] = Field(default_factory=dict)
    extraction_method: Literal["manual", "rules", "ai"] = "manual"


class EvidenceDetachRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=4000)


class EvidenceReviewRequest(BaseModel):
    verified: bool
    expert: bool = False
    strength: EvidenceStrength | None = None
    quality_factors: dict[str, Any] | None = None
    notes: str | None = Field(default=None, max_length=4000)


class ClaimUpdateRequest(BaseModel):
    statement: str | None = Field(default=None, min_length=3, max_length=20000)
    claim_type: str | None = Field(default=None, max_length=80)
    crop_name: str | None = Field(default=None, max_length=200)
    variety_name: str | None = Field(default=None, max_length=200)
    region: str | None = Field(default=None, max_length=200)
    season: str | None = Field(default=None, max_length=60)
    soil_type: str | None = Field(default=None, max_length=120)
    climate: str | None = Field(default=None, max_length=120)
    growth_stage: str | None = Field(default=None, max_length=120)
    value_numeric: float | None = None
    value_min: float | None = None
    value_max: float | None = None
    original_value_text: str | None = Field(default=None, max_length=500)
    original_unit: str | None = Field(default=None, max_length=80)
    normalised_unit: str | None = Field(default=None, max_length=80)
    evidence_class: EvidenceClass | None = None
    risk_level: RiskLevel | None = None
    change_reason: str | None = Field(default=None, max_length=4000)


class EvidenceStatisticsResponse(BaseModel):
    claims_total: int
    evidence_active: int
    evidence_detached: int
    by_verification_status: dict[str, int] = Field(default_factory=dict)
    by_stance: dict[str, int] = Field(default_factory=dict)
    by_evidence_class: dict[str, int] = Field(default_factory=dict)
    by_extraction_method: dict[str, int] = Field(default_factory=dict)
    awaiting_review: int = 0
    open_conflicts: int = 0
    claims_without_evidence: int = 0


# --- Job queue and workers ------------------------------------------------


class JobRecordRead(ORMModel):
    id: uuid.UUID
    queue: str
    task: str
    payload: dict[str, Any] = Field(default_factory=dict)
    state: JobState
    priority: int
    attempts: int
    max_attempts: int
    scheduled_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    locked_by: str | None = None
    heartbeat_at: datetime | None = None
    lease_expires_at: datetime | None = None
    timeout_seconds: int
    progress_percent: float = 0.0
    progress_message: str | None = None
    result: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    # Full traceback. Returned to administrators only.
    error_detail: str | None = None
    dead_lettered_at: datetime | None = None
    cancel_requested: bool = False
    cancel_reason: str | None = None
    dedupe_key: str | None = None
    source_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    ingestion_job_id: uuid.UUID | None = None
    parent_job_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class JobEventRead(ORMModel):
    id: uuid.UUID
    created_at: datetime
    action: str
    worker: str | None = None
    attempt: int | None = None
    message: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class JobDetailRead(JobRecordRead):
    events: list[JobEventRead] = Field(default_factory=list)


class JobListResponse(BaseModel):
    items: list[JobRecordRead]
    total: int
    limit: int
    offset: int


class JobQueueStatsResponse(BaseModel):
    by_state: dict[str, int] = Field(default_factory=dict)
    by_queue: dict[str, int] = Field(default_factory=dict)
    ready_now: int = 0
    running: int = 0
    dead_lettered: int = 0
    #: How long the oldest ready job has been waiting. The clearest single
    #: signal that no worker is consuming the queue.
    oldest_ready_age_seconds: float | None = None
    workers_alive: int = 0
    workers_lost: int = 0
    registered_tasks: list[str] = Field(default_factory=list)


class WorkerRead(ORMModel):
    id: uuid.UUID
    name: str
    hostname: str | None = None
    pid: int | None = None
    queues: list[Any] = Field(default_factory=list)
    concurrency: int = 1
    state: WorkerState
    started_at: datetime
    last_heartbeat_at: datetime | None = None
    stopped_at: datetime | None = None
    jobs_processed: int = 0
    jobs_failed: int = 0
    current_job_id: uuid.UUID | None = None
    version: str | None = None
    #: Derived from the heartbeat, not the stored state: a crashed worker
    #: never gets the chance to update its own row.
    seconds_since_heartbeat: float | None = None
    is_alive: bool = False


class WorkerListResponse(BaseModel):
    items: list[WorkerRead]
    total: int


class JobEnqueueRequest(BaseModel):
    task: str = Field(max_length=120)
    payload: dict[str, Any] = Field(default_factory=dict)
    queue: str = Field(default="default", max_length=60)
    priority: int = Field(default=100, ge=0, le=1000)
    max_attempts: int = Field(default=3, ge=1, le=20)
    timeout_seconds: int = Field(default=1800, ge=10, le=86_400)
    delay_seconds: int = Field(default=0, ge=0, le=86_400)
    dedupe_key: str | None = Field(default=None, max_length=300)


class JobCancelRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=4000)


# --- Overview -------------------------------------------------------------


class OverviewCounts(BaseModel):
    sources: int
    sources_by_permission: dict[str, int]
    discovered_urls: int
    internal_urls: int
    external_urls: int
    documents: int
    jobs: int
    jobs_by_status: dict[str, int]
    species: int
    crops: int
    diseases: int
    pests: int
    graph_entities: int
    graph_relationships: int
    knowledge_records: int
    knowledge_claims: int
    approved_claims: int
    review_queue_pending: int
    duplicate_candidates: int
    conflicts_open: int
    packages: int
    published_versions: int
    audit_events: int


class ModuleStatus(BaseModel):
    """Honest implementation state for each dashboard area.

    The dashboard reads this instead of inventing metrics for features that
    are not built yet.
    """

    key: str
    label: str
    milestone: int
    state: Literal["available", "in_progress", "planned"]
    detail: str


class OverviewResponse(BaseModel):
    counts: OverviewCounts
    modules: list[ModuleStatus]
    environment: str
    database_dialect: str
    content_extraction_enabled: bool
    publishing_enabled: bool
    generated_at: datetime


# --- Audit ----------------------------------------------------------------


class AuditLogRead(ORMModel):
    id: uuid.UUID
    created_at: datetime
    actor_email: str | None = None
    # "user" | "cli" | "system". A non-user row keeps actor_email NULL on
    # purpose: no identity is invented for automated work.
    actor_type: str = "system"
    actor_label: str | None = None
    # Resolved for display: the email for a human, otherwise the component or
    # command that acted.
    actor_display: str | None = None
    action: str
    entity_type: str | None = None
    entity_id: uuid.UUID | None = None
    summary: str | None = None
    outcome: str
    ip_address: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class AuditListResponse(BaseModel):
    items: list[AuditLogRead]
    total: int
    limit: int
    offset: int


TokenResponse.model_rebuild()


# --- Knowledge graph ------------------------------------------------------


class GraphEntityRead(ORMModel):
    id: uuid.UUID
    entity_type: EntityType
    name: str
    normalised_name: str
    aliases: list[str] = Field(default_factory=list)
    scientific_name: str | None = None
    description: str | None = None
    subject_type: str | None = None
    subject_id: uuid.UUID | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    external_ids: dict[str, Any] = Field(default_factory=dict)
    verification_status: VerificationStatus
    created_method: str
    source_id: uuid.UUID | None = None
    reviewed_at: datetime | None = None
    merged_into_id: uuid.UUID | None = None
    is_active: bool
    revision: int
    created_at: datetime
    # Filled by the router; the ORM does not store a degree counter because it
    # would need invalidating on every edge write.
    relationship_count: int = 0


class GraphEntityListResponse(BaseModel):
    items: list[GraphEntityRead]
    total: int
    limit: int
    offset: int


class GraphEntityCreateRequest(BaseModel):
    entity_type: EntityType
    name: str = Field(min_length=1, max_length=300)
    aliases: list[str] = Field(default_factory=list, max_length=50)
    scientific_name: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=5000)
    subject_type: str | None = Field(default=None, max_length=60)
    subject_id: uuid.UUID | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    external_ids: dict[str, Any] = Field(default_factory=dict)
    source_id: uuid.UUID | None = None

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("An entity name cannot be blank.")
        return value.strip()


class GraphEntityMergeRequest(BaseModel):
    """Fold ``merge_entity_id`` into the entity being addressed."""

    merge_entity_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)


class GraphReviewRequest(BaseModel):
    verified: bool
    expert: bool = False
    notes: str | None = Field(default=None, max_length=2000)


class GraphRelationshipRead(ORMModel):
    id: uuid.UUID
    subject_entity_id: uuid.UUID
    relationship_type: RelationshipType
    object_entity_id: uuid.UUID
    qualifiers: dict[str, Any] = Field(default_factory=dict)
    attributes: dict[str, Any] = Field(default_factory=dict)
    claim_id: uuid.UUID | None = None
    evidence_id: uuid.UUID | None = None
    source_id: uuid.UUID | None = None
    source_document_id: uuid.UUID | None = None
    # Model confidence when extracted automatically. Diagnostic only; it is
    # never treated as verification.
    confidence: float | None = None
    created_method: str
    verification_status: VerificationStatus
    reviewed_at: datetime | None = None
    review_notes: str | None = None
    is_active: bool
    retired_reason: str | None = None
    created_at: datetime
    subject_name: str | None = None
    object_name: str | None = None


class GraphRelationshipListResponse(BaseModel):
    items: list[GraphRelationshipRead]
    total: int
    limit: int
    offset: int


class GraphRelationshipCreateRequest(BaseModel):
    subject_entity_id: uuid.UUID
    relationship_type: RelationshipType
    object_entity_id: uuid.UUID
    qualifiers: dict[str, Any] = Field(default_factory=dict)
    attributes: dict[str, Any] = Field(default_factory=dict)
    claim_id: uuid.UUID | None = None
    evidence_id: uuid.UUID | None = None
    source_id: uuid.UUID | None = None
    source_document_id: uuid.UUID | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class GraphRetireRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class GraphNode(BaseModel):
    id: str
    entity_type: str
    name: str
    depth: int
    verification_status: str


class GraphEdge(BaseModel):
    id: str
    from_id: str = Field(validation_alias="from", serialization_alias="from_id")
    to_id: str = Field(validation_alias="to", serialization_alias="to_id")
    relationship_type: str
    verification_status: str
    confidence: float | None = None
    qualifiers: dict[str, Any] = Field(default_factory=dict)

    model_config = ConfigDict(populate_by_name=True)


class GraphTraversalResponse(BaseModel):
    root_id: str
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    # True when the node budget was hit; the dashboard says so rather than
    # presenting a partial graph as complete.
    truncated: bool
    depth: int


class GraphConflictRead(BaseModel):
    left_relationship_id: str
    right_relationship_id: str
    relationship_type: str
    subject_name: str
    reason: str
    left_value: Any = None
    right_value: Any = None
    shared_qualifiers: dict[str, Any] = Field(default_factory=dict)


class GraphConflictListResponse(BaseModel):
    items: list[GraphConflictRead]
    total: int


class GraphEventRead(ORMModel):
    id: uuid.UUID
    created_at: datetime
    target_type: str
    target_id: uuid.UUID
    action: str
    actor_label: str | None = None
    message: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class GraphStatisticsResponse(BaseModel):
    entities: int
    relationships: int
    merged_entities: int
    retired_relationships: int
    by_entity_type: dict[str, int] = Field(default_factory=dict)
    by_relationship_type: dict[str, int] = Field(default_factory=dict)
    by_verification_status: dict[str, int] = Field(default_factory=dict)
    awaiting_review: int
    # Should always be zero: the service refuses an edge without provenance.
    # Surfaced so a regression is visible instead of silent.
    unattributed_relationships: int


class GraphVocabularyResponse(BaseModel):
    """The types the graph accepts, so the dashboard never hard-codes them."""

    entity_types: list[str]
    relationship_types: list[str]
    conflict_candidate_types: list[str]


# --- AI intelligence ------------------------------------------------------


class AiProviderStatusResponse(BaseModel):
    """What the operator is told about model availability.

    ``degraded`` true is a supported state, not a fault: a hosted API server
    cannot reach a local model, and the platform then answers from stored text
    with citations instead of generating.
    """

    name: str
    available: bool
    model: str | None = None
    detail: str
    models_installed: list[str] = Field(default_factory=list)
    endpoint: str | None = None
    degraded: bool
    # Stated explicitly so nobody has to infer it from the absence of a key.
    paid_api_configured: bool = False


class AiPassageRead(BaseModel):
    section_id: str
    document_id: str
    document_title: str | None = None
    source_id: str
    source_name: str | None = None
    url: str | None = None
    section_path: str | None = None
    page_number: int | None = None
    kind: str
    text: str
    score: float
    matched_terms: list[str] = Field(default_factory=list)
    citation: str


class AiQuestionRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    limit: int = Field(default=6, ge=1, le=12)
    document_id: uuid.UUID | None = None
    source_id: uuid.UUID | None = None
    # Lets an operator compare the generated answer against the raw passages.
    allow_generation: bool = True


class AiAnswerResponse(BaseModel):
    question: str
    # grounded = model rephrased cited passages; extractive = passages quoted
    # verbatim because no model was reachable; no_answer = nothing retrieved.
    mode: Literal["grounded", "extractive", "no_answer"]
    answer: str
    passages: list[AiPassageRead] = Field(default_factory=list)
    claims: list[dict[str, Any]] = Field(default_factory=list)
    model: str | None = None
    provider: str | None = None
    duration_ms: int | None = None
    degraded_reason: str | None = None
    warnings: list[str] = Field(default_factory=list)
    generated: bool
    verification_notice: str


class AiSearchResponse(BaseModel):
    query: str
    passages: list[AiPassageRead] = Field(default_factory=list)
    total: int


class AiCandidateRead(BaseModel):
    kind: Literal["entity", "relationship"]
    entity_type: str | None = None
    name: str | None = None
    subject: str | None = None
    relationship_type: str | None = None
    object: str | None = None
    # Copied exactly as the source wrote it. Never converted or rounded.
    value: str | None = None
    qualifiers: dict[str, Any] = Field(default_factory=dict)
    section_id: str | None = None
    evidence_text: str | None = None
    method: str
    confidence: float | None = None


class AiExtractionRequest(BaseModel):
    use_model: bool = True
    max_model_sections: int = Field(default=5, ge=1, le=20)
    # Writing is a separate, explicit decision from proposing.
    write: bool = False


class AiExtractionResponse(BaseModel):
    document_id: str
    sections_examined: int
    candidates: list[AiCandidateRead] = Field(default_factory=list)
    candidate_count: int
    model: str | None = None
    provider: str | None = None
    model_used: bool
    degraded_reason: str | None = None
    written_entities: int
    written_relationships: int
    verification_notice: str


# --- Image intelligence ---------------------------------------------------


class ImageAssetRead(ORMModel):
    id: uuid.UUID
    source_id: uuid.UUID
    document_id: uuid.UUID | None = None
    image_url: str
    source_page_url: str | None = None
    caption: str | None = None
    alt_text: str | None = None
    attribution: str | None = None
    licence: str | None = None
    # "unknown" until someone records otherwise. Discovery is not permission.
    reuse_permission: str
    is_downloaded: bool
    storage_key: str | None = None

    # Null until the binary has been analysed. Null is how "not analysed" is
    # distinguished from "analysed and found to be 0x0".
    content_sha256: str | None = None
    difference_hash: str | None = None
    average_hash: str | None = None
    width: int | None = None
    height: int | None = None
    image_format: str | None = None
    colour_mode: str | None = None
    size_bytes: int | None = None
    has_exif: bool = False
    is_featureless: bool = False
    analysed_at: datetime | None = None
    analysis_error: str | None = None

    verification_status: VerificationStatus
    reviewed_at: datetime | None = None
    review_notes: str | None = None
    subject_label: str | None = None
    duplicate_of_id: uuid.UUID | None = None
    created_at: datetime


class ImageListResponse(BaseModel):
    items: list[ImageAssetRead]
    total: int
    limit: int
    offset: int


class ImageRegisterRequest(BaseModel):
    """Record that an image exists. The binary is not fetched."""

    source_id: uuid.UUID
    image_url: str = Field(min_length=1, max_length=2048)
    document_id: uuid.UUID | None = None
    source_page_url: str | None = Field(default=None, max_length=2048)
    caption: str | None = Field(default=None, max_length=5000)
    alt_text: str | None = Field(default=None, max_length=5000)
    attribution: str | None = Field(default=None, max_length=2000)
    licence: str | None = Field(default=None, max_length=200)


class ImageReviewRequest(BaseModel):
    verified: bool
    expert: bool = False
    subject_label: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=2000)


class ImageDuplicateRequest(BaseModel):
    """Record a reviewer's decision that this image duplicates another."""

    original_image_id: uuid.UUID
    notes: str | None = Field(default=None, max_length=2000)


class ImageDuplicateGroupRead(BaseModel):
    # exact = byte-identical; near = perceptually close, needs confirming.
    kind: Literal["exact", "near"]
    reason: str
    image_ids: list[str]
    distance: int | None = None


class ImageDuplicateListResponse(BaseModel):
    items: list[ImageDuplicateGroupRead]
    total: int
    threshold: int


class ImageRetentionResponse(BaseModel):
    """Whether this source's image binaries may be kept at all."""

    source_id: uuid.UUID
    may_retain: bool
    reason: str
    image_grant_recorded: bool


class ImageStatisticsResponse(BaseModel):
    total: int
    analysed: int
    metadata_only: int
    binaries_retained: int
    analysis_failures: int
    # Blank or solid-colour images, excluded from perceptual deduplication.
    featureless: int
    # Field photographs often carry GPS; surfaced for a retention decision.
    with_exif: int
    confirmed_duplicates: int
    awaiting_review: int
    by_verification_status: dict[str, int] = Field(default_factory=dict)
    by_format: dict[str, int] = Field(default_factory=dict)


# --- Research intelligence ------------------------------------------------


class ResearchStudyRead(ORMModel):
    id: uuid.UUID
    title: str
    doi: str | None = None
    normalised_doi: str | None = None
    authors: list[Any] = Field(default_factory=list)
    institution: str | None = None
    journal: str | None = None
    publication_date: date | None = None
    methodology: str | None = None
    findings: str | None = None
    limitations: str | None = None
    sample_size: str | None = None
    study_region: str | None = None
    # This platform's own assessment of how far the study may be relied on.
    evidence_class: EvidenceClass
    # A fact about the paper, recorded separately from evidence_class. NULL
    # means not recorded, which is not the same as "not peer reviewed".
    peer_reviewed: bool | None = None
    source_document_id: uuid.UUID | None = None
    source_url: str | None = None
    metadata_source: str
    verification_status: VerificationStatus
    reviewed_at: datetime | None = None
    review_notes: str | None = None
    # A retracted study is kept, so claims citing it can be re-reviewed.
    is_retracted: bool
    retraction_notes: str | None = None
    duplicate_of_id: uuid.UUID | None = None
    created_at: datetime
    # Filled by the router.
    citing_claims: int = 0


class ResearchListResponse(BaseModel):
    items: list[ResearchStudyRead]
    total: int
    limit: int
    offset: int


class ResearchStudyCreateRequest(BaseModel):
    title: str = Field(min_length=3, max_length=600)
    doi: str | None = Field(default=None, max_length=300)
    authors: list[str] = Field(default_factory=list, max_length=100)
    institution: str | None = Field(default=None, max_length=300)
    journal: str | None = Field(default=None, max_length=300)
    publication_date: date | None = None
    methodology: str | None = Field(default=None, max_length=10000)
    findings: str | None = Field(default=None, max_length=10000)
    limitations: str | None = Field(default=None, max_length=10000)
    sample_size: str | None = Field(default=None, max_length=200)
    study_region: str | None = Field(default=None, max_length=200)
    evidence_class: EvidenceClass = EvidenceClass.EXPERIMENTAL_RESEARCH
    peer_reviewed: bool | None = None
    source_document_id: uuid.UUID | None = None
    source_url: str | None = Field(default=None, max_length=2048)


class ResearchReviewRequest(BaseModel):
    verified: bool
    expert: bool = False
    notes: str | None = Field(default=None, max_length=2000)


class ResearchRetractionRequest(BaseModel):
    """Record a retraction. The study row is kept."""

    retracted: bool = True
    # Mandatory when retracting: where the retraction was published.
    notes: str = Field(min_length=3, max_length=2000)


class ResearchMergeRequest(BaseModel):
    merge_study_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)


class ResearchCiteRequest(BaseModel):
    claim_id: uuid.UUID
    stance: EvidenceStance = EvidenceStance.SUPPORTS
    excerpt: str | None = Field(default=None, max_length=5000)


class StudyMatchRead(BaseModel):
    study_id: str
    title: str
    reason: str
    basis: Literal["doi", "title"]


class StudyMatchListResponse(BaseModel):
    items: list[StudyMatchRead]
    total: int


class RetractionImpactResponse(BaseModel):
    """Which claims a retraction affects, so they can be re-reviewed."""

    study_id: uuid.UUID
    is_retracted: bool
    affected_claim_ids: list[uuid.UUID] = Field(default_factory=list)
    affected_claims: int


class ClaimSupportResponse(BaseModel):
    claim_id: str
    studies: int
    retracted_studies: int
    # True when the only backing is primary research: a finding, not guidance.
    primary_research_only: bool
    corroborated: bool
    may_present_as_extension_guidance: bool
    caveats: list[str] = Field(default_factory=list)


class DocumentDoiResponse(BaseModel):
    document_id: uuid.UUID
    dois: list[str] = Field(default_factory=list)
    total: int


class ResearchStatisticsResponse(BaseModel):
    total: int
    with_doi: int
    without_doi: int
    retracted: int
    merged: int
    peer_reviewed: int
    awaiting_review: int
    cited_by_claims: int
    uncited: int
    by_evidence_class: dict[str, int] = Field(default_factory=dict)


# --- Users and roles ------------------------------------------------------


class UserUpdateRequest(BaseModel):
    """Change a user's details. The password is NOT changeable here.

    Password changes go through their own endpoint so an account edit cannot
    quietly reset someone's credentials as a side effect.
    """

    full_name: str | None = Field(default=None, max_length=200)
    role: UserRole | None = None
    is_active: bool | None = None
    qualification: str | None = Field(default=None, max_length=500)
    # Mandatory: a role or activation change is an access-control decision and
    # the reason belongs in the audit trail.
    reason: str = Field(min_length=3, max_length=500)


class UserPasswordResetRequest(BaseModel):
    """Set a new password for another account.

    The new password is supplied by the administrator and never returned,
    logged or echoed anywhere.
    """

    new_password: str = Field(min_length=12, max_length=72)
    reason: str = Field(min_length=3, max_length=500)


class RoleCapabilityRead(BaseModel):
    role: str
    label: str
    description: str
    capabilities: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    users: int = 0


class CapabilityDescriptionRead(BaseModel):
    capability: str
    description: str
    roles: list[str] = Field(default_factory=list)


class RoleMatrixResponse(BaseModel):
    """The whole access-control table, generated from one source."""

    roles: list[RoleCapabilityRead] = Field(default_factory=list)
    capabilities: list[CapabilityDescriptionRead] = Field(default_factory=list)
    # Stated explicitly because it is the least obvious and most important
    # rule: a system administrator is not a veterinary authority.
    notes: list[str] = Field(default_factory=list)


class UserListResponse(BaseModel):
    items: list[UserRead]
    total: int
    # Guards against locking everyone out of administration.
    active_admins: int


# --- Cross-cutting quality ------------------------------------------------


class QualityGroupRead(BaseModel):
    """One thing a reviewer needs to decide, from whichever module found it."""

    # Which module detected it: claims, knowledge_graph, documents, images,
    # research, recorded.
    source: str
    kind: str
    severity: str
    summary: str
    reason: str
    item_ids: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)
    # Where in the dashboard the decision is actually made.
    review_path: str | None = None


class ConflictOverviewResponse(BaseModel):
    items: list[QualityGroupRead] = Field(default_factory=list)
    total: int
    by_source: dict[str, int] = Field(default_factory=dict)
    notice: str


class DuplicateOverviewResponse(BaseModel):
    items: list[QualityGroupRead] = Field(default_factory=list)
    total: int
    by_source: dict[str, int] = Field(default_factory=dict)
    notice: str


# --- Publishing -----------------------------------------------------------


class PackageBuildRequest(BaseModel):
    """Build and publish a knowledge package.

    The selection is declared here rather than inferred, so a package's
    contents are a recorded decision and the same request reproduces it.
    """

    key: str = Field(min_length=2, max_length=100, pattern=r"^[a-z0-9][a-z0-9._-]*$")
    display_name: str = Field(min_length=2, max_length=200)
    version: str = Field(min_length=1, max_length=50)
    language: str = Field(default="en", max_length=16)
    region: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    categories: list[str] = Field(default_factory=list, max_length=40)
    source_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    include_species: bool = True
    include_claims: bool = True
    # Refused by default: an empty package installed on a phone looks exactly
    # like a broken one.
    allow_empty: bool = False


class PackageExclusionRead(BaseModel):
    """Why content did not make it in. An empty package must be explainable."""

    documents_not_approved: int = 0
    documents_without_redistribution: int = 0
    sources_without_redistribution: list[str] = Field(default_factory=list)
    categories_filtered_out: int = 0


class PackagePublishResponse(BaseModel):
    package_key: str
    version: str
    status: str
    checksum_sha256: str
    byte_size: int
    record_count: int
    # A dotted string such as "1.0.0", not a number: the app compares the
    # MAJOR component to decide whether it can read the file at all.
    schema_version: str
    storage_key: str | None = None
    document_count: int = 0
    is_empty: bool = False
    exclusions: PackageExclusionRead
    validated: bool
    notice: str


class PackageValidationResponse(BaseModel):
    package_key: str
    version: str
    ok: bool
    problems: list[str] = Field(default_factory=list)
    checksum_matches: bool | None = None


class PackageRollbackRequest(BaseModel):
    target_version: str = Field(min_length=1, max_length=50)
    reason: str = Field(min_length=3, max_length=500)


class PackageUnpublishRequest(BaseModel):
    version: str = Field(min_length=1, max_length=50)
    reason: str = Field(min_length=3, max_length=500)


# --- Language coverage ----------------------------------------------------


class LanguageRowRead(BaseModel):
    code: str
    label: str
    # True for a language the platform is built to serve, so a gap shows as a
    # zero row rather than being absent from the report entirely.
    is_target: bool
    documents: int = 0
    sections: int = 0
    knowledge_records: int = 0
    claims: int = 0
    # The figure that decides whether the app can answer in this language.
    approved_claims: int = 0
    species_names: int = 0
    translations: int = 0


class LanguageCoverageResponse(BaseModel):
    languages: list[LanguageRowRead] = Field(default_factory=list)
    total_translations: int = 0
    machine_translations: int = 0
    translations_needing_expert_review: int = 0
    # Stated explicitly: there is no translation pipeline.
    has_translation_pipeline: bool = False
    notice: str
    caveats: list[str] = Field(default_factory=list)


# --- AI configuration -----------------------------------------------------


class AiConfigurationResponse(BaseModel):
    """Effective runtime AI configuration. Never contains a key."""

    provider: str
    model: str | None = None
    endpoint: str | None = None
    available: bool
    degraded: bool
    detail: str
    models_installed: list[str] = Field(default_factory=list)
    # Booleans only. A configured key is reported as present, never echoed.
    anthropic_key_configured: bool = False
    google_key_configured: bool = False
    openai_key_configured: bool = False
    openai_base_url: str | None = None
    gemini_model: str | None = None
    openai_model: str | None = None
    anthropic_model: str | None = None
    open_extraction_mode: bool = True
    timeout_seconds: float
    probe_cache_seconds: float
    # Where inference actually happens, which is the fact most easily misread.
    inference_location: str
    production_behaviour: str
    notices: list[str] = Field(default_factory=list)


class AiConfigurationUpdateRequest(BaseModel):
    """Save AI provider & API key from the dashboard (persisted server-side)."""

    provider: str = Field(pattern="^(gemini|openai|claude|ollama|none)$")
    google_api_key: str | None = None
    gemini_model: str | None = None
    openai_api_key: str | None = None
    openai_base_url: str | None = None
    openai_model: str | None = None
    anthropic_api_key: str | None = None
    anthropic_model: str | None = None
    ollama_base_url: str | None = None
    ollama_model: str | None = None
