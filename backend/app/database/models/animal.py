"""Livestock and fisheries."""
from __future__ import annotations

import uuid

from sqlalchemy import Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.database.models.enums import RiskLevel
from app.database.types import GUID, JSONBType


class LivestockSpecies(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "livestock_species"

    species_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("species.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)
    animal_group: Mapped[str | None] = mapped_column(String(80))  # cattle, poultry, goat...
    purpose: Mapped[list] = mapped_column(JSONBType, default=list)  # milk, meat, draught
    housing_requirements: Mapped[str | None] = mapped_column(Text)
    reproduction_notes: Mapped[str | None] = mapped_column(Text)
    management_notes: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)

    breeds: Mapped[list[LivestockBreed]] = relationship(
        back_populates="livestock_species", cascade="all, delete-orphan"
    )


class LivestockBreed(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "livestock_breeds"

    livestock_species_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("livestock_species.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    origin_region: Mapped[str | None] = mapped_column(String(200))
    characteristics: Mapped[dict] = mapped_column(JSONBType, default=dict)
    productivity: Mapped[dict] = mapped_column(JSONBType, default=dict)
    adaptability: Mapped[str | None] = mapped_column(Text)

    livestock_species: Mapped[LivestockSpecies] = relationship(back_populates="breeds")


class FeedRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Feeding and nutrition records for livestock and fish.

    Veterinary feed additives and medicated feed are HIGH RISK and require a
    qualified subject-matter reviewer.
    """

    __tablename__ = "feed_records"

    livestock_species_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("livestock_species.id", ondelete="CASCADE"), index=True
    )
    breed_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("livestock_breeds.id", ondelete="SET NULL")
    )
    fisheries_species_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("fisheries_species.id", ondelete="CASCADE"), index=True
    )
    feed_name: Mapped[str] = mapped_column(String(300), nullable=False)
    feed_type: Mapped[str | None] = mapped_column(String(80))
    life_stage: Mapped[str | None] = mapped_column(String(80))
    composition: Mapped[dict] = mapped_column(JSONBType, default=dict)
    quantity_original_text: Mapped[str | None] = mapped_column(String(300))
    quantity_normalised: Mapped[dict] = mapped_column(JSONBType, default=dict)
    feeding_schedule: Mapped[str | None] = mapped_column(Text)
    risk_level: Mapped[RiskLevel] = mapped_column(
        Enum(RiskLevel, native_enum=False, length=20), default=RiskLevel.MODERATE, nullable=False
    )
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)


class FisheriesSpecies(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "fisheries_species"

    species_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("species.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)
    water_type: Mapped[str | None] = mapped_column(String(60))  # freshwater, brackish, marine
    culture_systems: Mapped[list] = mapped_column(JSONBType, default=list)
    temperature_min_c: Mapped[float | None] = mapped_column(Float)
    temperature_max_c: Mapped[float | None] = mapped_column(Float)
    ph_min: Mapped[float | None] = mapped_column(Float)
    ph_max: Mapped[float | None] = mapped_column(Float)
    dissolved_oxygen_mg_l: Mapped[float | None] = mapped_column(Float)
    salinity_ppt_min: Mapped[float | None] = mapped_column(Float)
    salinity_ppt_max: Mapped[float | None] = mapped_column(Float)
    stocking_density: Mapped[dict] = mapped_column(JSONBType, default=dict)
    grow_out_days: Mapped[int | None] = mapped_column(Integer)
    common_diseases: Mapped[list] = mapped_column(JSONBType, default=list)
    management_notes: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)
