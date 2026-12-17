"""Logical backup, verification and restore.

A backup that has never been restored is a hope, not a backup. These tests
take a dump of a populated database, load it into a freshly migrated empty
one, and assert the data arrives intact -- including the taxonomy provenance,
which is what makes an imported species record trustworthy.
"""
from __future__ import annotations

import gzip
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.database.models import Species, SpeciesName, TaxonomyImport, VerificationStatus
from app.database.session import engine as live_engine
from app.services.backup import (
    DUMP_FORMAT_VERSION,
    create_dump,
    ordered_tables,
    read_manifest,
    restore_dump,
    verify_dump,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _stamped_revision() -> Iterator[None]:
    """Give the test database an ``alembic_version`` row.

    The suite builds its schema with ``create_all`` for speed, so unlike a real
    deployment it has no revision stamp. The backup format deliberately records
    the revision, so these tests stamp the database to the current head to
    mirror production.
    """
    head = _head_revision()
    with live_engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS alembic_version "
            "(version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
        )
        connection.exec_driver_sql("DELETE FROM alembic_version")
        connection.exec_driver_sql(
            "INSERT INTO alembic_version (version_num) VALUES (:v)".replace(":v", f"'{head}'")
        )
    yield
    with live_engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")


def _head_revision() -> str:
    """The current migration head, read from the migration scripts."""
    from alembic.script import ScriptDirectory

    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return ScriptDirectory.from_config(cfg).get_current_head()


@pytest.fixture
def populated(db: Session) -> Species:
    """A species with a vernacular name and a recorded import provenance."""
    species = Species(
        scientific_name="Oryza sativa L.",
        accepted_name="Oryza sativa",
        accepted_name_normalised="oryza sativa",
        rank="species",
        kingdom="Plantae",
        family="Poaceae",
        genus="Oryza",
        domains=["crop", "cereal"],
        external_ids={"gbif": "2703465"},
        verification_status=VerificationStatus.MACHINE_EXTRACTED,
    )
    db.add(species)
    db.flush()
    db.add(
        SpeciesName(
            species_id=species.id,
            language_code="ta",
            name="நெல்",
            transliteration="nel",
            name_type="common",
            is_preferred=True,
        )
    )
    db.add(
        TaxonomyImport(
            authority="gbif",
            dataset_title="GBIF Backbone Taxonomy",
            dataset_version="2024-01",
            licence="CC0 1.0",
            attribution="GBIF Secretariat",
            started_at=__import__("datetime").datetime.now(__import__("datetime").UTC),
            status="completed",
            records_seen=1,
            species_created=1,
            names_created=1,
        )
    )
    db.commit()
    return species


def _fresh_migrated_database(tmp_path: Path, name: str):
    """An empty database migrated to the current head."""
    db_path = tmp_path / name
    url = f"sqlite:///{db_path.as_posix()}"
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    return create_engine(url)


class TestDumpCreation:
    def test_dump_writes_a_manifest_and_a_file_per_table(
        self, tmp_path: Path, populated: Species
    ) -> None:
        destination = tmp_path / "dump"
        manifest = create_dump(live_engine, destination)

        assert (destination / "manifest.json").exists()
        assert manifest.format_version == DUMP_FORMAT_VERSION
        assert manifest.alembic_revision, "the schema revision must be recorded"
        assert len(manifest.tables) == len(ordered_tables(live_engine))

        for table in manifest.tables:
            assert (destination / f"{table.name}.csv.gz").exists(), table.name

    def test_dump_contains_the_actual_rows(
        self, tmp_path: Path, populated: Species
    ) -> None:
        destination = tmp_path / "dump"
        create_dump(live_engine, destination)

        with gzip.open(destination / "species.csv.gz", "rt", encoding="utf-8") as fh:
            content = fh.read()
        assert "Oryza sativa" in content
        assert "Poaceae" in content

    def test_alembic_version_is_recorded_not_dumped(
        self, tmp_path: Path, populated: Species
    ) -> None:
        """The revision belongs in the manifest; the table is set by migrating."""
        destination = tmp_path / "dump"
        manifest = create_dump(live_engine, destination)
        assert not (destination / "alembic_version.csv.gz").exists()
        assert manifest.alembic_revision is not None

    def test_uncompressed_dump(self, tmp_path: Path, populated: Species) -> None:
        destination = tmp_path / "plain"
        create_dump(live_engine, destination, compress=False)
        assert (destination / "species.csv").exists()

    def test_manifest_round_trips(self, tmp_path: Path, populated: Species) -> None:
        destination = tmp_path / "dump"
        written = create_dump(live_engine, destination)
        read_back = read_manifest(destination)
        assert read_back.alembic_revision == written.alembic_revision
        assert read_back.total_rows == written.total_rows


class TestVerification:
    def test_a_good_dump_verifies(self, tmp_path: Path, populated: Species) -> None:
        destination = tmp_path / "dump"
        create_dump(live_engine, destination)
        report = verify_dump(live_engine, destination)
        assert report["ok"] is True
        assert report["revision_matches"] is True
        assert report["tables_checked"] > 0

    def test_a_missing_manifest_fails_verification(self, tmp_path: Path) -> None:
        empty = tmp_path / "not-a-dump"
        empty.mkdir()
        report = verify_dump(live_engine, empty)
        assert report["ok"] is False
        assert any("manifest.json is missing" in p for p in report["problems"])

    def test_a_truncated_data_file_fails_verification(
        self, tmp_path: Path, populated: Species
    ) -> None:
        """Corruption must be detected, not restored."""
        destination = tmp_path / "dump"
        create_dump(live_engine, destination)
        # Replace the species data with a header only.
        with gzip.open(destination / "species.csv.gz", "rt", encoding="utf-8") as fh:
            header = fh.readline()
        with gzip.open(destination / "species.csv.gz", "wt", encoding="utf-8") as fh:
            fh.write(header)

        report = verify_dump(live_engine, destination)
        assert report["ok"] is False
        assert any("species" in p and "rows" in p for p in report["problems"])

    def test_a_missing_data_file_fails_verification(
        self, tmp_path: Path, populated: Species
    ) -> None:
        destination = tmp_path / "dump"
        create_dump(live_engine, destination)
        (destination / "species.csv.gz").unlink()
        report = verify_dump(live_engine, destination)
        assert report["ok"] is False
        assert any("data file is missing" in p for p in report["problems"])

    def test_a_revision_mismatch_is_reported(
        self, tmp_path: Path, populated: Species
    ) -> None:
        destination = tmp_path / "dump"
        create_dump(live_engine, destination)
        manifest_path = destination / "manifest.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        data["alembic_revision"] = "deadbeef1234"
        manifest_path.write_text(json.dumps(data), encoding="utf-8")

        report = verify_dump(live_engine, destination)
        assert report["revision_matches"] is False
        assert any("revision" in p for p in report["problems"])


class TestRestore:
    def test_full_round_trip_preserves_the_data(
        self, tmp_path: Path, populated: Species
    ) -> None:
        destination = tmp_path / "dump"
        create_dump(live_engine, destination)

        target = _fresh_migrated_database(tmp_path, "restored.db")
        try:
            report = restore_dump(target, destination)
            assert report["total_rows"] > 0

            SessionFactory = sessionmaker(bind=target)
            with SessionFactory() as restored:
                assert restored.scalar(select(func.count()).select_from(Species)) == 1
                species = restored.scalar(select(Species))
                assert species.scientific_name == "Oryza sativa L."
                assert species.family == "Poaceae"
                assert species.external_ids["gbif"] == "2703465"
                assert species.domains == ["crop", "cereal"]

                # The Tamil vernacular name survives the round trip intact.
                name = restored.scalar(select(SpeciesName))
                assert name.name == "நெல்"
                assert name.transliteration == "nel"
                assert name.is_preferred is True

                # Provenance is what makes the record trustworthy; it must survive.
                imported = restored.scalar(select(TaxonomyImport))
                assert imported.authority == "gbif"
                assert imported.licence == "CC0 1.0"
                assert imported.species_created == 1
        finally:
            target.dispose()

    def test_restore_refuses_a_revision_mismatch(
        self, tmp_path: Path, populated: Species
    ) -> None:
        destination = tmp_path / "dump"
        create_dump(live_engine, destination)
        manifest_path = destination / "manifest.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        data["alembic_revision"] = "not-the-same"
        manifest_path.write_text(json.dumps(data), encoding="utf-8")

        target = _fresh_migrated_database(tmp_path, "mismatch.db")
        try:
            with pytest.raises(ValueError, match="does not match"):
                restore_dump(target, destination)
        finally:
            target.dispose()

    def test_restore_refuses_a_non_empty_target(
        self, tmp_path: Path, populated: Species
    ) -> None:
        """Silently overwriting live data is never the right default."""
        destination = tmp_path / "dump"
        create_dump(live_engine, destination)

        target = _fresh_migrated_database(tmp_path, "occupied.db")
        try:
            restore_dump(target, destination)  # first load succeeds
            with pytest.raises(ValueError, match="already holds"):
                restore_dump(target, destination)  # second must refuse
        finally:
            target.dispose()

    def test_restore_of_an_empty_database_is_a_no_op_not_an_error(
        self, tmp_path: Path
    ) -> None:
        destination = tmp_path / "dump"
        create_dump(live_engine, destination)
        target = _fresh_migrated_database(tmp_path, "empty.db")
        try:
            report = restore_dump(target, destination)
            assert report["total_rows"] == 0
            assert report["problems"] == []
        finally:
            target.dispose()
