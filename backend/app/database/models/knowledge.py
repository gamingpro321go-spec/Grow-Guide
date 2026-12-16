"""Knowledge records, atomic claims, regional recommendations, translations.

``KnowledgeClaim`` is the provenance-bearing unit of the whole platform. Every
single claim carries its source, document, page, section, units, evidence
class and verification state. Nothing may be published without them.
"""
from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import (
    Boolean,
    Date,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.database.models.enums import (
    EvidenceClass,
    KnowledgeCategory,
    ReviewState,
    RiskLevel,
    TranslationStatus,
    VerificationStatus,
)
from app.database.types import GUID, JSONBType


class KnowledgeRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A reviewable unit of extracted knowledge about one subject."""

    __tablename__ = "knowledge_records"
    __table_args__ = (Index("ix_knowledge_records_subject", "subject_type", "subject_id"),)

    title: Mapped[str] = mapped_column(String(600), nullable=False)
    category: Mapped[KnowledgeCategory] = mapped_column(
        Enum(KnowledgeCategory, native_enum=False, length=40), nullable=False, index=True
    )
    # Polymorphic pointer to the domain entity this record describes.
    subject_type: Mapped[str | None] = mapped_column(String(60))
    subject_id: Mapped[uuid.UUID | None] = mapped_column(GUID())

    source_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("knowledge_sources.id", ondelete="CASCADE"), index=True, nullable=False
    )
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("source_documents.id", ondelete="SET NULL"), index=True
    )
    source_page_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("source_pages.id", ondelete="SET NULL")
    )

    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    # The verbatim extracted source text. Kept SEPARATE from any model output.
    original_text: Mapped[str | None] = mapped_column(Text)
    # The model-produced structured candidate, never published directly.
    structured_payload: Mapped[dict] = mapped_column(JSONBType, default=dict)
    model_provider: Mapped[str | None] = mapped_column(String(40))
    model_name: Mapped[str | None] = mapped_column(String(120))
    extraction_confidence: Mapped[float | None] = mapped_column(Float)
    extraction_quality: Mapped[dict] = mapped_column(JSONBType, default=dict)

    review_state: Mapped[ReviewState] = mapped_column(
        Enum(ReviewState, native_enum=False, length=40),
        default=ReviewState.PENDING,
        nullable=False,
        index=True,
    )
    verification_status: Mapped[VerificationStatus] = mapped_column(
        Enum(VerificationStatus, native_enum=False, length=40),
        default=VerificationStatus.MACHINE_EXTRACTED,
        nullable=False,
    )
    risk_level: Mapped[RiskLevel] = mapped_column(
        Enum(RiskLevel, native_enum=False, length=20), default=RiskLevel.LOW, nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("knowledge_records.id", ondelete="SET NULL")
    )

    claims: Mapped[list[KnowledgeClaim]] = relationship(
        back_populates="record", cascade="all, delete-orphan"
    )


class KnowledgeClaim(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One atomic, individually attributable agricultural assertion."""

    __tablename__ = "knowledge_claims"
    __table_args__ = (
        Index("ix_knowledge_claims_applicability", "crop_name", "region", "season"),
    )

    record_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("knowledge_records.id", ondelete="CASCADE"), index=True, nullable=False
    )
    claim_type: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)

    # --- Applicability conditions. Two claims that differ on ANY of these
    # are not contradictory; they are differently scoped and both are kept.
    crop_name: Mapped[str | None] = mapped_column(String(200), index=True)
    variety_name: Mapped[str | None] = mapped_column(String(200))
    region: Mapped[str | None] = mapped_column(String(200), index=True)
    season: Mapped[str | None] = mapped_column(String(60))
    soil_type: Mapped[str | None] = mapped_column(String(120))
    climate: Mapped[str | None] = mapped_column(String(120))
    growth_stage: Mapped[str | None] = mapped_column(String(120))
    geographic_applicability: Mapped[dict] = mapped_column(JSONBType, default=dict)

    # --- Values, with the published form preserved verbatim.
    value_numeric: Mapped[float | None] = mapped_column(Float)
    value_min: Mapped[float | None] = mapped_column(Float)
    value_max: Mapped[float | None] = mapped_column(Float)
    original_value_text: Mapped[str | None] = mapped_column(String(500))
    original_unit: Mapped[str | None] = mapped_column(String(80))
    normalised_unit: Mapped[str | None] = mapped_column(String(80))

    # --- Provenance. All of these are required for publication.
    source_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("knowledge_sources.id", ondelete="CASCADE"), index=True, nullable=False
    )
    source_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("source_documents.id", ondelete="SET NULL")
    )
    page_number: Mapped[int | None] = mapped_column(Integer)
    section_reference: Mapped[str | None] = mapped_column(String(300))
    quoted_excerpt: Mapped[str | None] = mapped_column(Text)
    publication_date: Mapped[date | None] = mapped_column(Date)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)

    evidence_class: Mapped[EvidenceClass] = mapped_column(
        Enum(EvidenceClass, native_enum=False, length=40),
        default=EvidenceClass.UNSOURCED,
        nullable=False,
    )
    verification_status: Mapped[VerificationStatus] = mapped_column(
        Enum(VerificationStatus, native_enum=False, length=40),
        default=VerificationStatus.MACHINE_EXTRACTED,
        nullable=False,
        index=True,
    )
    risk_level: Mapped[RiskLevel] = mapped_column(
        Enum(RiskLevel, native_enum=False, length=20), default=RiskLevel.LOW, nullable=False
    )
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[date | None] = mapped_column(Date)
    review_notes: Mapped[str | None] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    revision_history: Mapped[list] = mapped_column(JSONBType, default=list)
    # Claims the model could not support from the source text.
    is_unsupported: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    record: Mapped[KnowledgeRecord] = relationship(back_populates="claims")


class RegionalRecommendation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """An approved, region-scoped recommendation assembled from claims."""

    __tablename__ = "regional_recommendations"

    claim_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("knowledge_claims.id", ondelete="SET NULL"), index=True
    )
    crop_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("crops.id", ondelete="SET NULL"), index=True
    )
    region: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    district: Mapped[str | None] = mapped_column(String(200))
    agro_climatic_zone: Mapped[str | None] = mapped_column(String(200))
    season: Mapped[str | None] = mapped_column(String(60))
    recommendation: Mapped[str] = mapped_column(Text, nullable=False)
    issuing_authority: Mapped[str | None] = mapped_column(String(300))
    valid_from: Mapped[date | None] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)


class Translation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Translated field values with provenance.

    Machine translation of chemical instructions, dosages or treatment advice
    is never auto-approved: such rows stay ``machine`` until a human review.
    """

    __tablename__ = "translations"
    __table_args__ = (
        Index("ix_translations_target", "entity_type", "entity_id", "field_name", "language_code"),
    )

    entity_type: Mapped[str] = mapped_column(String(60), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    field_name: Mapped[str] = mapped_column(String(120), nullable=False)
    language_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    source_language_code: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    translated_text: Mapped[str] = mapped_column(Text, nullable=False)
    transliteration: Mapped[str | None] = mapped_column(Text)
    translator: Mapped[str | None] = mapped_column(String(200))  # model id or person
    translation_method: Mapped[str] = mapped_column(String(40), default="machine", nullable=False)
    status: Mapped[TranslationStatus] = mapped_column(
        Enum(TranslationStatus, native_enum=False, length=40),
        default=TranslationStatus.MACHINE,
        nullable=False,
        index=True,
    )
    # Set when the text contains dosage/treatment content that must not be
    # trusted in machine-translated form.
    requires_expert_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
    glossary_terms: Mapped[dict] = mapped_column(JSONBType, default=dict)
