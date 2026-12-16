"""Crops, cultivation, soils and plant nutrition."""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.database.models.enums import RiskLevel
from app.database.types import GUID, JSONBType


class Crop(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "crops"

    species_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("species.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)
    crop_group: Mapped[str | None] = mapped_column(String(100))  # cereal, pulse, oilseed...
    season: Mapped[list] = mapped_column(JSONBType, default=list)  # kharif, rabi, summer
    description: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)

    varieties: Mapped[list[CropVariety]] = relationship(
        back_populates="crop", cascade="all, delete-orphan"
    )
    practices: Mapped[list[CultivationPractice]] = relationship(
        back_populates="crop", cascade="all, delete-orphan"
    )


class CropVariety(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "crop_varieties"

    crop_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("crops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    released_by: Mapped[str | None] = mapped_column(String(300))
    release_year: Mapped[int | None] = mapped_column(Integer)
    duration_days_min: Mapped[int | None] = mapped_column(Integer)
    duration_days_max: Mapped[int | None] = mapped_column(Integer)
    yield_value: Mapped[float | None] = mapped_column(Float)
    yield_unit: Mapped[str | None] = mapped_column(String(40))
    # Original wording and units exactly as published, kept alongside the
    # normalised numeric fields above.
    yield_original_text: Mapped[str | None] = mapped_column(String(300))
    recommended_regions: Mapped[list] = mapped_column(JSONBType, default=list)
    traits: Mapped[dict] = mapped_column(JSONBType, default=dict)

    crop: Mapped[Crop] = relationship(back_populates="varieties")


class CultivationPractice(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Sowing, spacing, irrigation, harvest and other agronomic practice."""

    __tablename__ = "cultivation_practices"

    crop_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("crops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    variety_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("crop_varieties.id", ondelete="SET NULL")
    )
    practice_type: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    growth_stage: Mapped[str | None] = mapped_column(String(100))
    season: Mapped[str | None] = mapped_column(String(60))
    region: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    # Structured parameters, e.g. {"spacing_cm": {"row": 30, "plant": 10}}
    parameters: Mapped[dict] = mapped_column(JSONBType, default=dict)
    original_units: Mapped[dict] = mapped_column(JSONBType, default=dict)
    soil_requirements: Mapped[dict] = mapped_column(JSONBType, default=dict)
    climate_requirements: Mapped[dict] = mapped_column(JSONBType, default=dict)
    risk_level: Mapped[RiskLevel] = mapped_column(
        Enum(RiskLevel, native_enum=False, length=20), default=RiskLevel.LOW, nullable=False
    )

    crop: Mapped[Crop] = relationship(back_populates="practices")


class SoilType(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "soil_types"

    name: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    classification_system: Mapped[str | None] = mapped_column(String(100))
    texture: Mapped[str | None] = mapped_column(String(100))
    ph_min: Mapped[float | None] = mapped_column(Float)
    ph_max: Mapped[float | None] = mapped_column(Float)
    salinity_ds_per_m: Mapped[float | None] = mapped_column(Float)
    organic_matter_percent: Mapped[float | None] = mapped_column(Float)
    drainage: Mapped[str | None] = mapped_column(String(100))
    region: Mapped[str | None] = mapped_column(String(200))
    nutrient_characteristics: Mapped[dict] = mapped_column(JSONBType, default=dict)
    suitable_crops: Mapped[list] = mapped_column(JSONBType, default=list)
    description: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)


class Nutrient(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "nutrients"

    name: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    symbol: Mapped[str | None] = mapped_column(String(10))
    nutrient_class: Mapped[str | None] = mapped_column(String(40))  # macro | secondary | micro
    mobility_in_plant: Mapped[str | None] = mapped_column(String(40))
    functions: Mapped[str | None] = mapped_column(Text)
    # Documented antagonism/synergy with other nutrients.
    interactions: Mapped[dict] = mapped_column(JSONBType, default=dict)
    toxicity_notes: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)

    deficiencies: Mapped[list[NutrientDeficiency]] = relationship(
        back_populates="nutrient", cascade="all, delete-orphan"
    )


class NutrientDeficiency(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "nutrient_deficiencies"

    nutrient_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("nutrients.id", ondelete="CASCADE"), index=True, nullable=False
    )
    crop_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("crops.id", ondelete="SET NULL"), index=True
    )
    symptoms: Mapped[str | None] = mapped_column(Text)
    affected_plant_part: Mapped[str | None] = mapped_column(String(100))
    growth_stage: Mapped[str | None] = mapped_column(String(100))
    diagnostic_threshold: Mapped[dict] = mapped_column(JSONBType, default=dict)
    correction_practices: Mapped[dict] = mapped_column(JSONBType, default=dict)
    # Fertiliser/chemical corrections are high-risk by default and require a
    # qualified subject-matter reviewer before approval.
    risk_level: Mapped[RiskLevel] = mapped_column(
        Enum(RiskLevel, native_enum=False, length=20), default=RiskLevel.MODERATE, nullable=False
    )
    is_toxicity: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    nutrient: Mapped[Nutrient] = relationship(back_populates="deficiencies")
