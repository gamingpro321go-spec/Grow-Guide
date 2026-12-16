"""Diseases, pathogens, pests, symptoms and management practices."""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.database.models.enums import RiskLevel
from app.database.types import GUID, JSONBType


class Pathogen(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "pathogens"

    species_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("species.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(300), index=True, nullable=False)
    scientific_name: Mapped[str | None] = mapped_column(String(300), index=True)
    pathogen_type: Mapped[str | None] = mapped_column(String(60))  # fungus, bacterium, virus...
    transmission: Mapped[str | None] = mapped_column(Text)
    survival: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)


class Disease(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "diseases"

    name: Mapped[str] = mapped_column(String(300), index=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(300), unique=True, index=True, nullable=False)
    pathogen_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("pathogens.id", ondelete="SET NULL"), index=True
    )
    crop_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("crops.id", ondelete="SET NULL"), index=True
    )
    affected_crops: Mapped[list] = mapped_column(JSONBType, default=list)
    growth_stages: Mapped[list] = mapped_column(JSONBType, default=list)
    favourable_conditions: Mapped[str | None] = mapped_column(Text)
    economic_impact: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)

    symptoms: Mapped[list[Symptom]] = relationship(
        back_populates="disease", cascade="all, delete-orphan"
    )


class Pest(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "pests"

    name: Mapped[str] = mapped_column(String(300), index=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(300), unique=True, index=True, nullable=False)
    species_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("species.id", ondelete="SET NULL"), index=True
    )
    scientific_name: Mapped[str | None] = mapped_column(String(300), index=True)
    pest_type: Mapped[str | None] = mapped_column(String(60))  # insect, mite, nematode, rodent
    affected_crops: Mapped[list] = mapped_column(JSONBType, default=list)
    growth_stages: Mapped[list] = mapped_column(JSONBType, default=list)
    life_cycle: Mapped[str | None] = mapped_column(Text)
    damage_description: Mapped[str | None] = mapped_column(Text)
    economic_threshold: Mapped[dict] = mapped_column(JSONBType, default=dict)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)


class Symptom(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "symptoms"

    disease_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("diseases.id", ondelete="CASCADE"), index=True
    )
    pest_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("pests.id", ondelete="CASCADE"), index=True
    )
    nutrient_deficiency_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("nutrient_deficiencies.id", ondelete="CASCADE")
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    plant_part: Mapped[str | None] = mapped_column(String(100), index=True)
    growth_stage: Mapped[str | None] = mapped_column(String(100))
    severity: Mapped[str | None] = mapped_column(String(40))
    visual_markers: Mapped[dict] = mapped_column(JSONBType, default=dict)

    disease: Mapped[Disease | None] = relationship(back_populates="symptoms")


class ManagementPractice(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Prevention, cultural, biological, IPM and chemical management.

    Chemical and veterinary entries are HIGH RISK: the review workflow
    requires a qualified subject-matter reviewer, and dosage fields are never
    populated by a model without an explicit source reference.
    """

    __tablename__ = "management_practices"

    disease_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("diseases.id", ondelete="CASCADE"), index=True
    )
    pest_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("pests.id", ondelete="CASCADE"), index=True
    )
    crop_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("crops.id", ondelete="SET NULL"), index=True
    )
    approach: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    title: Mapped[str | None] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    is_chemical: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_organic_permitted: Mapped[bool | None] = mapped_column(Boolean)
    active_ingredient: Mapped[str | None] = mapped_column(String(300))
    # Dose fields are intentionally free-form plus structured, so the ORIGINAL
    # published wording and units survive normalisation.
    dose_original_text: Mapped[str | None] = mapped_column(String(500))
    dose_normalised: Mapped[dict] = mapped_column(JSONBType, default=dict)
    application_method: Mapped[str | None] = mapped_column(String(300))
    pre_harvest_interval_days: Mapped[int | None] = mapped_column(Integer)
    safety_precautions: Mapped[str | None] = mapped_column(Text)
    biological_agents: Mapped[list] = mapped_column(JSONBType, default=list)
    region: Mapped[str | None] = mapped_column(String(200))
    risk_level: Mapped[RiskLevel] = mapped_column(
        Enum(RiskLevel, native_enum=False, length=20), default=RiskLevel.MODERATE, nullable=False
    )
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)
