"""Knowledge packages, versions, AI model registry and audit logs."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.database.models.enums import PackageStatus
from app.database.types import GUID, JSONBType


class KnowledgePackage(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A distributable knowledge bundle, e.g. ``tn-agriculture``."""

    __tablename__ = "knowledge_packages"

    package_key: Mapped[str] = mapped_column(
        String(120), unique=True, index=True, nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    region: Mapped[str | None] = mapped_column(String(200))
    category: Mapped[str | None] = mapped_column(String(60))
    # Selection rules deciding which approved records belong to the package.
    selection_query: Mapped[dict] = mapped_column(JSONBType, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    versions: Mapped[list[PackageVersion]] = relationship(
        back_populates="package", cascade="all, delete-orphan"
    )


class PackageVersion(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One built artefact of a package.

    A new version never replaces the live one until validation succeeds; the
    currently served version is the single row with ``is_current`` set.
    """

    __tablename__ = "package_versions"
    __table_args__ = (
        UniqueConstraint("package_id", "version", name="uq_package_versions_pkg_version"),
    )

    package_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("knowledge_packages.id", ondelete="CASCADE"), index=True, nullable=False
    )
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[PackageStatus] = mapped_column(
        Enum(PackageStatus, native_enum=False, length=40),
        default=PackageStatus.DRAFT,
        nullable=False,
        index=True,
    )
    record_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    claim_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    byte_size: Mapped[int | None] = mapped_column(Integer)
    sqlite_storage_key: Mapped[str | None] = mapped_column(String(1024))
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    signature: Mapped[str | None] = mapped_column(Text)
    signature_algorithm: Mapped[str | None] = mapped_column(String(40))
    signing_key_id: Mapped[str | None] = mapped_column(String(120))
    # Full source + licence attribution shipped with the package.
    source_manifest: Mapped[dict] = mapped_column(JSONBType, default=dict)
    licence_manifest: Mapped[dict] = mapped_column(JSONBType, default=dict)
    compatibility: Mapped[dict] = mapped_column(JSONBType, default=dict)
    validation_report: Mapped[dict] = mapped_column(JSONBType, default=dict)
    built_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_current: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    published_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )

    package: Mapped[KnowledgePackage] = relationship(back_populates="versions")


class ModelRegistry(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Configured AI extraction models and their operating limits."""

    __tablename__ = "model_registry"
    __table_args__ = (UniqueConstraint("provider", "model_name", name="uq_model_registry"),)

    provider: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    model_name: Mapped[str] = mapped_column(String(160), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(200))
    purpose: Mapped[str | None] = mapped_column(String(80))  # extraction | translation
    max_input_tokens: Mapped[int | None] = mapped_column(Integer)
    max_output_tokens: Mapped[int | None] = mapped_column(Integer)
    temperature: Mapped[float | None] = mapped_column(Float)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    input_cost_per_mtok: Mapped[float | None] = mapped_column(Float)
    output_cost_per_mtok: Mapped[float | None] = mapped_column(Float)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Rolling usage counters maintained by the extraction service.
    usage_stats: Mapped[dict] = mapped_column(JSONBType, default=dict)
    notes: Mapped[str | None] = mapped_column(Text)


class AuditLog(Base, UUIDPrimaryKeyMixin):
    """Append-only audit trail. Rows are never updated or deleted.

    The append-only property is enforced in code by
    :func:`app.services.audit.enforce_append_only`, which refuses any UPDATE or
    DELETE against this table at flush time.

    Actor attribution
    -----------------
    ``actor_type`` says WHAT kind of principal acted, and is never blank:

    * ``user``   -- a human. ``actor_id``/``actor_email`` identify them.
    * ``cli``    -- an operator running ``python -m app.cli`` without naming a
      user account. ``actor_label`` records the command.
    * ``system`` -- automated work with no human trigger (a scheduler, a
      background worker). ``actor_label`` records the component.

    No user identity is ever invented for ``cli`` or ``system`` actions: those
    rows carry a NULL ``actor_id`` on purpose, and the distinction between
    "nobody was signed in" and "we do not know" is explicit rather than
    rendered as "anonymous".
    """

    __tablename__ = "audit_logs"

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    actor_email: Mapped[str | None] = mapped_column(String(320))
    actor_type: Mapped[str] = mapped_column(
        String(20), default="system", nullable=False, index=True
    )
    # Component or command name for non-user actors, e.g. "cli:discover".
    actor_label: Mapped[str | None] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    entity_type: Mapped[str | None] = mapped_column(String(60), index=True)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), index=True)
    summary: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONBType, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(400))
    outcome: Mapped[str] = mapped_column(String(40), default="success", nullable=False)
