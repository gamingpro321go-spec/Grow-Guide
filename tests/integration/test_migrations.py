"""Alembic migrations must produce the same schema as the ORM metadata."""
from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.database.models import Base

REPO_ROOT = Path(__file__).resolve().parents[2]

# Tables whose rows the application never deletes; documented here so the
# intent is explicit rather than implied by the absence of code.
APPEND_ONLY_TABLES = {"audit_logs", "source_permissions"}


@pytest.fixture
def migrated_engine(tmp_path: Path):
    db_path = tmp_path / "migrated.db"
    url = f"sqlite:///{db_path.as_posix()}"
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    yield engine
    engine.dispose()


def test_migration_creates_every_model_table(migrated_engine) -> None:
    migrated = set(inspect(migrated_engine).get_table_names()) - {"alembic_version"}
    expected = set(Base.metadata.tables)
    assert migrated == expected, (
        f"missing from migration: {sorted(expected - migrated)}; "
        f"unexpected in migration: {sorted(migrated - expected)}"
    )


def test_all_required_entities_are_present(migrated_engine) -> None:
    """Every entity named in the platform specification exists."""
    required = {
        "species",
        "species_names",
        "taxonomic_synonyms",
        "taxonomic_relationships",
        "crops",
        "crop_varieties",
        "cultivation_practices",
        "soil_types",
        "nutrients",
        "nutrient_deficiencies",
        "diseases",
        "pathogens",
        "pests",
        "symptoms",
        "management_practices",
        "livestock_species",
        "livestock_breeds",
        "feed_records",
        "fisheries_species",
        "forestry_records",
        "medicinal_plants",
        "research_studies",
        "knowledge_records",
        "knowledge_claims",
        "regional_recommendations",
        "source_documents",
        "source_permissions",
        "knowledge_sources",
        "translations",
        "image_assets",
        "ingestion_jobs",
        "source_pages",
        "duplicate_candidates",
        "review_queue",
        "model_registry",
        "knowledge_packages",
        "package_versions",
        "audit_logs",
    }
    present = set(inspect(migrated_engine).get_table_names())
    assert required <= present, f"missing entities: {sorted(required - present)}"


def test_scientific_name_is_never_a_primary_key(migrated_engine) -> None:
    inspector = inspect(migrated_engine)
    for table in ("species", "pathogens", "pests"):
        pk = inspector.get_pk_constraint(table)["constrained_columns"]
        assert pk == ["id"], f"{table} primary key must be the UUID id, got {pk}"
        columns = {c["name"] for c in inspector.get_columns(table)}
        assert "scientific_name" in columns or table == "species"


def test_every_table_has_a_uuid_primary_key(migrated_engine) -> None:
    inspector = inspect(migrated_engine)
    for table in sorted(set(Base.metadata.tables)):
        pk = inspector.get_pk_constraint(table)["constrained_columns"]
        assert pk == ["id"], f"{table} should use a single UUID 'id' primary key, got {pk}"


def test_knowledge_claims_carry_full_provenance(migrated_engine) -> None:
    """Every provenance field the specification requires must exist."""
    columns = {c["name"]: c for c in inspect(migrated_engine).get_columns("knowledge_claims")}
    for field in (
        "source_id",
        "source_url",
        "source_document_id",
        "page_number",
        "section_reference",
        "publication_date",
        "geographic_applicability",
        "language",
        "original_unit",
        "normalised_unit",
        "evidence_class",
        "verification_status",
        "reviewed_by_id",
        "revision",
        "revision_history",
    ):
        assert field in columns, f"knowledge_claims is missing {field}"

    # Source attribution must not be optional.
    assert columns["source_id"]["nullable"] is False
    assert columns["source_url"]["nullable"] is False


def test_downgrade_removes_the_schema(tmp_path: Path) -> None:
    db_path = tmp_path / "down.db"
    url = f"sqlite:///{db_path.as_posix()}"
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    engine = create_engine(url)
    try:
        remaining = set(inspect(engine).get_table_names()) - {"alembic_version"}
        assert remaining == set()
    finally:
        engine.dispose()
