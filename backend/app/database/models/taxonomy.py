"""Species catalogue and taxonomic reconciliation.

The scientific name is deliberately NOT the primary key: accepted names are
revised, homonyms exist across kingdoms, and synonyms must be resolvable to a
stable identifier.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.database.models.enums import VerificationStatus
from app.database.types import GUID, JSONBType


class Species(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "species"
    __table_args__ = (
        Index("ix_species_accepted_name_norm", "accepted_name_normalised"),
    )

    scientific_name: Mapped[str] = mapped_column(String(300), index=True, nullable=False)
    accepted_name: Mapped[str | None] = mapped_column(String(300))
    # Lowercased, de-authored, whitespace-collapsed form used for matching.
    accepted_name_normalised: Mapped[str | None] = mapped_column(String(300))
    authorship: Mapped[str | None] = mapped_column(String(200))
    rank: Mapped[str | None] = mapped_column(String(40))

    kingdom: Mapped[str | None] = mapped_column(String(100))
    phylum: Mapped[str | None] = mapped_column(String(100))
    class_name: Mapped[str | None] = mapped_column("class", String(100))
    order_name: Mapped[str | None] = mapped_column("order", String(100))
    family: Mapped[str | None] = mapped_column(String(100), index=True)
    genus: Mapped[str | None] = mapped_column(String(100), index=True)
    specific_epithet: Mapped[str | None] = mapped_column(String(100))
    infraspecific_epithet: Mapped[str | None] = mapped_column(String(100))

    # Domain tags, e.g. ["crop", "medicinal"], used by the catalogue filters.
    domains: Mapped[list] = mapped_column(JSONBType, default=list)
    # External authority identifiers: {"gbif": "...", "pow": "...", "itis": "..."}
    external_ids: Mapped[dict] = mapped_column(JSONBType, default=dict)
    verification_status: Mapped[VerificationStatus] = mapped_column(
        Enum(VerificationStatus, native_enum=False, length=40),
        default=VerificationStatus.UNVERIFIED,
        nullable=False,
    )
    notes: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)

    names: Mapped[list[SpeciesName]] = relationship(
        back_populates="species", cascade="all, delete-orphan"
    )
    synonyms: Mapped[list[TaxonomicSynonym]] = relationship(
        back_populates="species",
        cascade="all, delete-orphan",
        foreign_keys="TaxonomicSynonym.species_id",
    )


class SpeciesName(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Vernacular names, one row per (language, name)."""

    __tablename__ = "species_names"
    __table_args__ = (
        UniqueConstraint("species_id", "language_code", "name", name="uq_species_names"),
    )

    species_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("species.id", ondelete="CASCADE"), index=True, nullable=False
    )
    language_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    script: Mapped[str | None] = mapped_column(String(32))
    transliteration: Mapped[str | None] = mapped_column(String(300))
    name_type: Mapped[str] = mapped_column(String(40), default="common")
    region: Mapped[str | None] = mapped_column(String(200))
    is_preferred: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("knowledge_sources.id", ondelete="SET NULL")
    )

    species: Mapped[Species] = relationship(back_populates="names")


class TaxonomicSynonym(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "taxonomic_synonyms"

    species_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("species.id", ondelete="CASCADE"), index=True, nullable=False
    )
    synonym_name: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    synonym_name_normalised: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    authorship: Mapped[str | None] = mapped_column(String(200))
    synonym_type: Mapped[str | None] = mapped_column(String(40))
    authority: Mapped[str | None] = mapped_column(String(200))

    species: Mapped[Species] = relationship(
        back_populates="synonyms", foreign_keys=[species_id]
    )


class TaxonomicRelationship(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Parent/child and cross-reference edges between taxa."""

    __tablename__ = "taxonomic_relationships"

    parent_species_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("species.id", ondelete="CASCADE"), index=True, nullable=False
    )
    child_species_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("species.id", ondelete="CASCADE"), index=True, nullable=False
    )
    relationship_type: Mapped[str] = mapped_column(String(40), default="parent_of", nullable=False)
    rank_distance: Mapped[int | None] = mapped_column(Integer)
    authority: Mapped[str | None] = mapped_column(String(200))


class TaxonomyImport(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Provenance for one run of a taxonomic dataset import.

    A species record is only trustworthy if you can say where it came from.
    This table answers that for every import: which authority, which dataset,
    which version, under what licence, with what attribution, and when.

    It is also what makes re-import safe. ``source_record_count`` and the
    counters below let a second run be compared against the first, so a
    partial or failed import is visible rather than being mistaken for a
    complete catalogue.
    """

    __tablename__ = "taxonomy_imports"
    __table_args__ = (
        # Named distinctly from the single-column index that ``index=True``
        # creates on ``authority``.
        Index("ix_taxonomy_imports_authority_started", "authority", "started_at"),
    )

    # "gbif" | "pow" | "itis" | ... The code that produced the records.
    authority: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    dataset_key: Mapped[str | None] = mapped_column(String(120))
    dataset_title: Mapped[str | None] = mapped_column(String(300))
    dataset_version: Mapped[str | None] = mapped_column(String(80))
    #: SPDX identifier or licence URL exactly as the authority publishes it.
    licence: Mapped[str | None] = mapped_column(String(200))
    licence_url: Mapped[str | None] = mapped_column(String(2048))
    attribution: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(String(2048))

    #: What was asked for, e.g. {"families": ["Poaceae"], "rank": "SPECIES"}.
    query: Mapped[dict] = mapped_column(JSONBType, default=dict)

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: "running" | "completed" | "failed" | "partial"
    status: Mapped[str] = mapped_column(String(20), default="running", nullable=False)

    records_seen: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    species_created: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    species_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    species_skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    names_created: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    synonyms_created: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    errors: Mapped[list] = mapped_column(JSONBType, default=list)
    notes: Mapped[list] = mapped_column(JSONBType, default=list)
    triggered_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )
