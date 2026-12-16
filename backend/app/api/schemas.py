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
    JobStatus,
    JobType,
    KnowledgeCategory,
    PageDiscoveryStatus,
    PermissionStatus,
    UserRole,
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
    qualification: str | None = None
    last_login_at: datetime | None = None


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
