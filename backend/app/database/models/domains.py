"""Forestry, medicinal plants and research studies."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.database.models.enums import EvidenceClass, VerificationStatus
from app.database.types import GUID, JSONBType


class ForestryRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "forestry_records"

    species_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("species.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)
    tree_type: Mapped[str | None] = mapped_column(String(80))
    growth_requirements: Mapped[dict] = mapped_column(JSONBType, default=dict)
    soil_requirements: Mapped[dict] = mapped_column(JSONBType, default=dict)
    climate_requirements: Mapped[dict] = mapped_column(JSONBType, default=dict)
    propagation: Mapped[str | None] = mapped_column(Text)
    management: Mapped[str | None] = mapped_column(Text)
    rotation_years_min: Mapped[int | None] = mapped_column(Integer)
    rotation_years_max: Mapped[int | None] = mapped_column(Integer)
    uses: Mapped[list] = mapped_column(JSONBType, default=list)
    agroforestry_suitability: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)


class MedicinalPlant(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Medicinal plant records.

    Traditional uses and evidence-backed uses are stored in SEPARATE fields
    and must never be merged. Toxicity warnings are mandatory on review.
    """

    __tablename__ = "medicinal_plants"

    species_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("species.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)
    botanical_identity: Mapped[dict] = mapped_column(JSONBType, default=dict)
    plant_parts_used: Mapped[list] = mapped_column(JSONBType, default=list)
    traditional_uses: Mapped[list] = mapped_column(JSONBType, default=list)
    evidence_backed_uses: Mapped[list] = mapped_column(JSONBType, default=list)
    preparation_methods: Mapped[list] = mapped_column(JSONBType, default=list)
    toxicity_warnings: Mapped[str | None] = mapped_column(Text)
    contraindications: Mapped[str | None] = mapped_column(Text)
    research_references: Mapped[list] = mapped_column(JSONBType, default=list)
    conservation_status: Mapped[str | None] = mapped_column(String(80))
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)


class ResearchStudy(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Experimental research, kept separate from extension recommendations."""

    __tablename__ = "research_studies"

    title: Mapped[str] = mapped_column(String(600), index=True, nullable=False)
    institution: Mapped[str | None] = mapped_column(String(300))
    authors: Mapped[list] = mapped_column(JSONBType, default=list)
    publication_date: Mapped[date | None] = mapped_column(Date)
    journal: Mapped[str | None] = mapped_column(String(300))
    doi: Mapped[str | None] = mapped_column(String(200), index=True)
    methodology: Mapped[str | None] = mapped_column(Text)
    findings: Mapped[str | None] = mapped_column(Text)
    limitations: Mapped[str | None] = mapped_column(Text)
    evidence_class: Mapped[EvidenceClass] = mapped_column(
        Enum(EvidenceClass, native_enum=False, length=40),
        default=EvidenceClass.EXPERIMENTAL_RESEARCH,
        nullable=False,
    )
    sample_size: Mapped[str | None] = mapped_column(String(200))
    study_region: Mapped[str | None] = mapped_column(String(200))
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("source_documents.id", ondelete="SET NULL")
    )
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)

    # --- identity --------------------------------------------------------
    #: Lowercased, URL-wrapper-stripped DOI. The dedupe key, kept apart from
    #: ``doi`` because some DOI suffixes are meaningfully cased.
    normalised_doi: Mapped[str | None] = mapped_column(String(200), index=True)
    #: Falls back to a normalised title when a study has no DOI, so grey
    #: literature and extension bulletins can still be deduplicated.
    title_key: Mapped[str | None] = mapped_column(String(600), index=True)
    source_url: Mapped[str | None] = mapped_column(String(2048))
    #: Where the metadata came from: manual | crossref | document | import.
    metadata_source: Mapped[str] = mapped_column(
        String(20), default="manual", nullable=False
    )

    # --- how far this has been checked -----------------------------------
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

    #: A retracted paper stays in the database. Deleting it would let a claim
    #: that cites it keep looking supported, which is the opposite of what a
    #: retraction means.
    is_retracted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    retraction_notes: Mapped[str | None] = mapped_column(Text)
    #: Recorded separately from ``evidence_class``: a journal's peer review is
    #: a fact about the paper, while the evidence class is this platform's own
    #: assessment of how far it may be relied on.
    peer_reviewed: Mapped[bool | None] = mapped_column(Boolean)
    #: Set when a reviewer confirms this duplicates another study. The row is
    #: kept so references still resolve.
    duplicate_of_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("research_studies.id", ondelete="SET NULL"), index=True
    )
