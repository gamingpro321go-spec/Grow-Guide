"""Source registry, permission ledger, discovery inventory and documents."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.database.models.enums import (
    CollectionScope,
    JobStatus,
    JobType,
    KnowledgeCategory,
    PageDiscoveryStatus,
    PermissionStatus,
)
from app.database.types import GUID, JSONBType, StringArray


def _default_file_types() -> list[str]:
    return ["text/html"]


class KnowledgeSource(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A registered website, institution or publication series."""

    __tablename__ = "knowledge_sources"

    name: Mapped[str] = mapped_column(String(300), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    base_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    # Registrable domain used for the network allowlist. Requests are never
    # issued to a host that is not derived from a registered source.
    domain: Mapped[str] = mapped_column(String(253), index=True, nullable=False)
    organisation: Mapped[str | None] = mapped_column(String(300))
    category: Mapped[KnowledgeCategory] = mapped_column(
        Enum(KnowledgeCategory, native_enum=False, length=40), nullable=False
    )
    region: Mapped[str | None] = mapped_column(String(200))
    country: Mapped[str] = mapped_column(String(100), default="India")
    languages: Mapped[list[str]] = mapped_column(StringArray, default=list)

    collection_scope: Mapped[CollectionScope] = mapped_column(
        Enum(CollectionScope, native_enum=False, length=40),
        default=CollectionScope.SINGLE_PAGE,
        nullable=False,
    )
    scope_paths: Mapped[list[str]] = mapped_column(StringArray, default=list)
    crawl_depth: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    permitted_file_types: Mapped[list[str]] = mapped_column(
        StringArray, default=_default_file_types
    )
    collection_schedule: Mapped[str | None] = mapped_column(String(100))
    request_delay_seconds: Mapped[float] = mapped_column(Float, default=1.5, nullable=False)

    # Denormalised pointer to the current effective permission grant. The
    # authoritative history lives in source_permissions.
    permission_status: Mapped[PermissionStatus] = mapped_column(
        Enum(PermissionStatus, native_enum=False, length=40),
        default=PermissionStatus.PENDING,
        nullable=False,
        index=True,
    )
    licence: Mapped[str | None] = mapped_column(String(200))
    licence_url: Mapped[str | None] = mapped_column(String(2048))
    attribution_text: Mapped[str | None] = mapped_column(Text)
    terms_url: Mapped[str | None] = mapped_column(String(2048))
    robots_url: Mapped[str | None] = mapped_column(String(2048))
    notes: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )

    permissions: Mapped[list[SourcePermission]] = relationship(
        back_populates="source",
        cascade="all, delete-orphan",
        order_by="SourcePermission.created_at",
    )
    jobs: Mapped[list[IngestionJob]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )
    pages: Mapped[list[SourcePage]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )


class SourcePermission(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Append-only ledger of permission grants for a source.

    A grant is evidence, not an assumption: ``basis`` records WHY the grant
    exists (written permission, open licence, statutory exception). A grant
    with no basis is not accepted by the permission gate.
    """

    __tablename__ = "source_permissions"

    source_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("knowledge_sources.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    status: Mapped[PermissionStatus] = mapped_column(
        Enum(PermissionStatus, native_enum=False, length=40), nullable=False
    )
    basis: Mapped[str | None] = mapped_column(Text)
    evidence_url: Mapped[str | None] = mapped_column(String(2048))
    evidence_document_path: Mapped[str | None] = mapped_column(String(1024))
    contact_name: Mapped[str | None] = mapped_column(String(200))
    contact_email: Mapped[str | None] = mapped_column(String(320))
    granted_on: Mapped[date | None] = mapped_column(Date)
    expires_on: Mapped[date | None] = mapped_column(Date)
    scope_notes: Mapped[str | None] = mapped_column(Text)
    recorded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    source: Mapped[KnowledgeSource] = relationship(back_populates="permissions")


class IngestionJob(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One run of a collection pipeline against a source."""

    __tablename__ = "ingestion_jobs"

    # Human-facing job reference, e.g. GG-INGEST-TNAU-001.
    reference: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("knowledge_sources.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    job_type: Mapped[JobType] = mapped_column(
        Enum(JobType, native_enum=False, length=40), nullable=False
    )
    status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus, native_enum=False, length=40), default=JobStatus.QUEUED, nullable=False
    )
    scope: Mapped[CollectionScope] = mapped_column(
        Enum(CollectionScope, native_enum=False, length=40), nullable=False
    )
    max_depth: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    max_urls: Mapped[int] = mapped_column(Integer, default=500, nullable=False)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    urls_discovered: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    urls_fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    urls_disallowed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    external_domains_found: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Full structured discovery report (robots, sitemaps, sections, gaps).
    report: Mapped[dict] = mapped_column(JSONBType, default=dict)
    errors: Mapped[list] = mapped_column(JSONBType, default=list)
    failure_reason: Mapped[str | None] = mapped_column(Text)
    triggered_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )

    source: Mapped[KnowledgeSource] = relationship(back_populates="jobs")
    # Canonical pages this job was the FIRST to discover.
    pages: Mapped[list[SourcePage]] = relationship(
        back_populates="job", foreign_keys="SourcePage.job_id"
    )
    # Everything this job actually observed, including URLs an earlier job
    # had already found.
    observations: Mapped[list[SourcePageObservation]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )


class SourcePage(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """The CANONICAL record of a discovered URL for a source.

    Discovery stores METADATA ONLY -- never page content.

    There is exactly one row per ``(source_id, canonical_url)``. It carries the
    URL's identity and its *latest known* metadata, which is what the URL
    inventory screen lists.

    The per-job history lives in :class:`SourcePageObservation`: one row per
    job that saw this URL. Re-running an audit therefore appends a new
    observation instead of overwriting the previous job's findings.
    """

    __tablename__ = "source_pages"
    __table_args__ = (
        UniqueConstraint("source_id", "canonical_url", name="uq_source_pages_source_canonical"),
        Index("ix_source_pages_source_section", "source_id", "section"),
    )

    source_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("knowledge_sources.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # The job that FIRST discovered this URL. Written once, on insert, and
    # never reassigned -- a later job that re-finds the URL records itself in
    # ``last_job_id`` and in its own observation row. Attribution of a
    # discovery to the audit that actually made it is therefore permanent.
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("ingestion_jobs.id", ondelete="SET NULL"), index=True
    )
    # The most recent job that observed this URL.
    last_job_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("ingestion_jobs.id", ondelete="SET NULL"), index=True
    )
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Number of observation rows, maintained alongside them.
    observation_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    canonical_url: Mapped[str] = mapped_column(String(2048), nullable=False, index=True)
    url_sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    domain: Mapped[str] = mapped_column(String(253), index=True, nullable=False)
    path_depth: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    discovery_depth: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    status: Mapped[PageDiscoveryStatus] = mapped_column(
        Enum(PageDiscoveryStatus, native_enum=False, length=40),
        default=PageDiscoveryStatus.DISCOVERED,
        nullable=False,
        index=True,
    )
    is_external: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    robots_allowed: Mapped[bool | None] = mapped_column(Boolean)
    discovered_via: Mapped[str | None] = mapped_column(String(40))  # sitemap | link | seed
    referrer_url: Mapped[str | None] = mapped_column(String(2048))

    # Section classification, e.g. "horticulture", "agriculture".
    section: Mapped[str | None] = mapped_column(String(200), index=True)
    section_label: Mapped[str | None] = mapped_column(String(200))
    inferred_category: Mapped[str | None] = mapped_column(String(60))
    # Rule-table version that produced the section above.
    section_rule_version: Mapped[str | None] = mapped_column(String(20))

    # HTTP metadata recorded during the audit (metadata only, no body retained).
    http_status: Mapped[int | None] = mapped_column(Integer)
    content_type: Mapped[str | None] = mapped_column(String(200))
    content_length: Mapped[int | None] = mapped_column(Integer)
    last_modified: Mapped[str | None] = mapped_column(String(100))
    etag: Mapped[str | None] = mapped_column(String(200))
    sitemap_lastmod: Mapped[str | None] = mapped_column(String(100))
    title: Mapped[str | None] = mapped_column(String(500))
    detected_language: Mapped[str | None] = mapped_column(String(16))
    redirect_chain: Mapped[list] = mapped_column(JSONBType, default=list)
    error_message: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)

    source: Mapped[KnowledgeSource] = relationship(back_populates="pages")
    # Two FKs point at ingestion_jobs, so both relationships name their column.
    job: Mapped[IngestionJob | None] = relationship(
        back_populates="pages", foreign_keys=[job_id]
    )
    last_job: Mapped[IngestionJob | None] = relationship(foreign_keys=[last_job_id])
    observations: Mapped[list[SourcePageObservation]] = relationship(
        back_populates="page",
        cascade="all, delete-orphan",
        order_by="SourcePageObservation.observed_at",
    )


class SourcePageObservation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """What ONE discovery job saw at ONE URL.

    This is the append-only discovery history. Each audit writes one row per
    URL it visited, so re-running an audit never overwrites what an earlier
    audit recorded: the earlier job keeps its own rows, with its own HTTP
    status, content type, section, language, depth and timestamp.

    Rows are immutable once written. A job that is re-run replaces only its
    OWN observations (keyed by ``uq_page_observations_job_url``), never
    another job's.
    """

    __tablename__ = "source_page_observations"
    __table_args__ = (
        UniqueConstraint(
            "job_id", "canonical_url", name="uq_page_observations_job_url"
        ),
        Index("ix_page_observations_page_observed", "page_id", "observed_at"),
        Index("ix_page_observations_source_job", "source_id", "job_id"),
    )

    source_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("knowledge_sources.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("ingestion_jobs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    page_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("source_pages.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # Denormalised so an observation is self-describing in an export even if
    # the canonical page row is later removed with its source.
    canonical_url: Mapped[str] = mapped_column(String(2048), nullable=False, index=True)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    url_sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )

    path_depth: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    discovery_depth: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[PageDiscoveryStatus] = mapped_column(
        Enum(PageDiscoveryStatus, native_enum=False, length=40),
        default=PageDiscoveryStatus.DISCOVERED,
        nullable=False,
        index=True,
    )
    is_external: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    robots_allowed: Mapped[bool | None] = mapped_column(Boolean)
    discovered_via: Mapped[str | None] = mapped_column(String(40))
    referrer_url: Mapped[str | None] = mapped_column(String(2048))

    section: Mapped[str | None] = mapped_column(String(200), index=True)
    section_label: Mapped[str | None] = mapped_column(String(200))
    inferred_category: Mapped[str | None] = mapped_column(String(60))
    section_rule_version: Mapped[str | None] = mapped_column(String(20))

    http_status: Mapped[int | None] = mapped_column(Integer)
    content_type: Mapped[str | None] = mapped_column(String(200))
    content_length: Mapped[int | None] = mapped_column(Integer)
    last_modified: Mapped[str | None] = mapped_column(String(100))
    etag: Mapped[str | None] = mapped_column(String(200))
    sitemap_lastmod: Mapped[str | None] = mapped_column(String(100))
    title: Mapped[str | None] = mapped_column(String(500))
    detected_language: Mapped[str | None] = mapped_column(String(16))
    redirect_chain: Mapped[list] = mapped_column(JSONBType, default=list)
    error_message: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)

    page: Mapped[SourcePage] = relationship(back_populates="observations")
    job: Mapped[IngestionJob] = relationship(back_populates="observations")


class SourceDocument(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A retained document (HTML snapshot or PDF).

    Rows are only created once ``extraction_allowed`` (or stronger) has been
    recorded for the owning source.
    """

    __tablename__ = "source_documents"

    source_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("knowledge_sources.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    page_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("source_pages.id", ondelete="SET NULL")
    )
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    title: Mapped[str | None] = mapped_column(String(500))
    author: Mapped[str | None] = mapped_column(String(300))
    institution: Mapped[str | None] = mapped_column(String(300))
    publication_date: Mapped[date | None] = mapped_column(Date)
    document_type: Mapped[str | None] = mapped_column(String(40))  # html | pdf
    mime_type: Mapped[str | None] = mapped_column(String(200))
    byte_size: Mapped[int | None] = mapped_column(Integer)
    content_sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    simhash: Mapped[str | None] = mapped_column(String(32), index=True)
    language: Mapped[str | None] = mapped_column(String(16))
    page_count: Mapped[int | None] = mapped_column(Integer)
    # Path to the preserved original, kept separate from normalised content.
    raw_storage_key: Mapped[str | None] = mapped_column(String(1024))
    extracted_storage_key: Mapped[str | None] = mapped_column(String(1024))
    ocr_applied: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ocr_confidence: Mapped[float | None] = mapped_column(Float)
    unreadable_pages: Mapped[list] = mapped_column(JSONBType, default=list)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)


class ImageAsset(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Image METADATA only.

    Discovering an image never implies a licence to download it, redistribute
    it or train on it. ``reuse_permission`` defaults to unknown and the
    binary is not retained unless an image-level grant is recorded.
    """

    __tablename__ = "image_assets"

    source_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("knowledge_sources.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("source_documents.id", ondelete="SET NULL")
    )
    image_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    source_page_url: Mapped[str | None] = mapped_column(String(2048))
    caption: Mapped[str | None] = mapped_column(Text)
    alt_text: Mapped[str | None] = mapped_column(Text)
    attribution: Mapped[str | None] = mapped_column(Text)
    licence: Mapped[str | None] = mapped_column(String(200))
    reuse_permission: Mapped[str] = mapped_column(String(40), default="unknown", nullable=False)
    is_downloaded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    storage_key: Mapped[str | None] = mapped_column(String(1024))
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)
