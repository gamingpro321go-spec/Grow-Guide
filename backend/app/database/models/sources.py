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
    AgriculturalCategory,
    CollectionScope,
    DocumentStatus,
    JobStatus,
    JobType,
    KnowledgeCategory,
    PageDiscoveryStatus,
    PermissionStatus,
    VerificationStatus,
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
    """A document the platform knows about, and possibly has retained.

    A row may exist in two very different conditions, and the difference is
    the whole point of the permission model:

    * ``status = permission_blocked`` -- the document is *known about* from a
      discovery audit. No byte of its content has been fetched or stored. This
      is where every TNAU document sits today.
    * any other status -- the owning source records ``extraction_allowed``
      with a legal basis, so content may be retained.

    Original text is stored separately from cleaned text, and a new extraction
    never overwrites an earlier one: ``revision`` increments and
    ``supersedes_id`` points back, so a reviewer can always see what changed.
    """

    __tablename__ = "source_documents"
    __table_args__ = (
        # One canonical document per source URL per revision.
        UniqueConstraint(
            "source_id", "url", "revision", name="uq_source_documents_url_revision"
        ),
        # Named distinctly from the single-column index that ``index=True``
        # creates on ``status``, which would otherwise collide.
        Index("ix_source_documents_source_status", "source_id", "status"),
        Index("ix_source_documents_lang", "language"),
    )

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

    # --- lifecycle -------------------------------------------------------
    status: Mapped[DocumentStatus] = mapped_column(
        Enum(DocumentStatus, native_enum=False, length=40),
        default=DocumentStatus.DISCOVERED,
        nullable=False,
        index=True,
    )
    status_reason: Mapped[str | None] = mapped_column(Text)
    # The job that produced the current extraction.
    extraction_job_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("ingestion_jobs.id", ondelete="SET NULL"), index=True
    )
    extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    extraction_method: Mapped[str | None] = mapped_column(String(40))
    extraction_version: Mapped[str | None] = mapped_column(String(20))
    extraction_quality: Mapped[float | None] = mapped_column(Float)
    extraction_quality_detail: Mapped[dict] = mapped_column(JSONBType, default=dict)
    extraction_error: Mapped[str | None] = mapped_column(Text)
    extraction_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # --- content ----------------------------------------------------------
    # Verbatim parser output. Never rewritten by normalisation or by AI.
    original_text: Mapped[str | None] = mapped_column(Text)
    # NFC-normalised, de-hyphenated form used for hashing, search and AI input.
    cleaned_text: Mapped[str | None] = mapped_column(Text)
    character_count: Mapped[int | None] = mapped_column(Integer)
    word_count: Mapped[int | None] = mapped_column(Integer)
    detected_languages: Mapped[dict] = mapped_column(JSONBType, default=dict)
    needs_ocr: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_scanned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # --- permission snapshot ----------------------------------------------
    # Recorded at retention time. The live ledger remains authoritative, but a
    # stored document must be able to evidence the basis it was kept under even
    # if the grant is later superseded.
    permission_status_at_extraction: Mapped[str | None] = mapped_column(String(40))
    permission_basis: Mapped[str | None] = mapped_column(Text)
    licence: Mapped[str | None] = mapped_column(String(200))
    licence_url: Mapped[str | None] = mapped_column(String(2048))
    attribution_text: Mapped[str | None] = mapped_column(Text)

    # --- versioning ---------------------------------------------------------
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("source_documents.id", ondelete="SET NULL")
    )
    is_current: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False, index=True
    )

    # --- review -------------------------------------------------------------
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_notes: Mapped[str | None] = mapped_column(Text)

    sections: Mapped[list[DocumentSection]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="DocumentSection.ordinal",
    )
    categories: Mapped[list[DocumentCategory]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class DocumentSection(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One structural block of an extracted document.

    This is what makes a claim citable. A claim points at a section, and the
    section records its page number, heading path and ordinal, so "section 3.2,
    page 14 of document X" is a real reference rather than a gesture at a file.

    Tables keep their grid in ``table_data`` rather than being flattened into
    ``text``: an agronomic table's meaning lives in the row/column pairing.
    """

    __tablename__ = "document_sections"
    __table_args__ = (
        UniqueConstraint("document_id", "ordinal", name="uq_document_sections_ordinal"),
        Index("ix_document_sections_kind", "document_id", "kind"),
        Index("ix_document_sections_page", "document_id", "page_number"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("source_documents.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    # heading | paragraph | list_item | table | caption | reference | quote ...
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    heading_level: Mapped[int | None] = mapped_column(Integer)
    page_number: Mapped[int | None] = mapped_column(Integer)
    # "Cultivation > Irrigation": the heading stack this block sits under.
    section_path: Mapped[str | None] = mapped_column(String(1000), index=True)
    language: Mapped[str | None] = mapped_column(String(16))
    # Structured grid for table sections: {headers: [...], rows: [[...]]}.
    table_data: Mapped[dict] = mapped_column(JSONBType, default=dict)
    character_count: Mapped[int | None] = mapped_column(Integer)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)

    document: Mapped[SourceDocument] = relationship(back_populates="sections")


class DocumentCategory(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One agricultural category assigned to a document.

    Multi-label: a document about groundnut leaf miner is crop cultivation,
    plant pests and crop protection simultaneously. Each row records the rule
    version and the terms that matched, so a classification can always be
    explained and recomputed.
    """

    __tablename__ = "document_categories"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "category", name="uq_document_categories_document_category"
        ),
        # Named distinctly from the single-column index that ``index=True``
        # creates on ``category``.
        Index("ix_document_categories_ranked", "category", "confidence"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("source_documents.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    category: Mapped[AgriculturalCategory] = mapped_column(
        Enum(AgriculturalCategory, native_enum=False, length=40),
        nullable=False,
        index=True,
    )
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # True for the highest-scoring category, for single-label display.
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    matched_terms: Mapped[list] = mapped_column(JSONBType, default=list)
    rule_version: Mapped[str | None] = mapped_column(String(20))
    # "rules" today; "model" once a classifier model is configured.
    method: Mapped[str] = mapped_column(String(20), default="rules", nullable=False)

    document: Mapped[SourceDocument] = relationship(back_populates="categories")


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

    # --- fingerprint, set only once the binary has been analysed ---------
    #
    # All nullable: an image discovered as metadata has none of this, and
    # leaving it NULL is how "not analysed" is distinguished from "analysed
    # and found to be 0x0".
    #: Byte-exact identity. Two rows sharing this are the same file.
    content_sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    #: Difference hash: survives re-encoding and resizing, so it finds the
    #: same photograph republished by a second site.
    difference_hash: Mapped[str | None] = mapped_column(String(32), index=True)
    #: Average hash, kept as a cross-check because it fails differently.
    average_hash: Mapped[str | None] = mapped_column(String(32), index=True)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    image_format: Mapped[str | None] = mapped_column(String(20))
    colour_mode: Mapped[str | None] = mapped_column(String(20))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    #: Field photographs often carry GPS. Surfaced rather than ignored so a
    #: reviewer can decide whether it may be retained or republished.
    has_exif: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    #: True when the perceptual hash carries too little structure to compare
    #: (a blank placeholder or a solid-colour spacer). Such rows are excluded
    #: from perceptual deduplication, which falls back to the exact hash.
    is_featureless: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    analysed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Why analysis failed, when it did. A corrupt file is recorded as such
    #: rather than silently left unanalysed.
    analysis_error: Mapped[str | None] = mapped_column(Text)

    # --- review ----------------------------------------------------------
    #: No classifier is bundled, so an image is never auto-labelled. This is
    #: what a person recorded about it.
    verification_status: Mapped[VerificationStatus] = mapped_column(
        Enum(VerificationStatus, native_enum=False, length=40),
        default=VerificationStatus.UNVERIFIED,
        nullable=False,
        index=True,
    )
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_notes: Mapped[str | None] = mapped_column(Text)
    #: What the image depicts, as recorded by a reviewer. Free text, because
    #: inventing a taxonomy no one verified would be worse than none.
    subject_label: Mapped[str | None] = mapped_column(String(300), index=True)
    #: Set when a reviewer confirmed this row duplicates another. The row is
    #: kept, matching how merged graph entities and detached evidence are kept.
    duplicate_of_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("image_assets.id", ondelete="SET NULL"), index=True
    )
