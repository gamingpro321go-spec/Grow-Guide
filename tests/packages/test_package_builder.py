"""Offline knowledge package generation, end to end.

These tests build real SQLite files and then **open them and run real queries**,
because a ZIP that exists is not a package that works. The directive is
explicit about that, and the Android app only ever sees the finished file.
"""
from __future__ import annotations

import gzip
import json
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.database.models import (
    DocumentStatus,
    KnowledgeSource,
    Species,
    SpeciesName,
    User,
    VerificationStatus,
)
from app.packages.builder import PackageSpec, build_package, validate_package
from app.packages.schema import PACKAGE_SCHEMA_VERSION
from app.processing.documents import (
    extract_document_record,
    register_document,
    review_document,
)
from app.services.sources import record_permission

AGRONOMY_HTML = b"""<html lang="en"><head><title>Coconut Nutrient Management</title></head>
<body><main>
<h1>Coconut Nutrient Management</h1>
<p>Coconut palms require balanced fertiliser application through the year.</p>
<h2>Dose schedule</h2>
<p>Apply nitrogen, phosphorus and potassium in two equal splits.</p>
<ul><li>First split before the south-west monsoon</li><li>Second split after the north-east monsoon</li></ul>
<table><thead><tr><th>Nutrient</th><th>Dose</th></tr></thead>
<tbody><tr><td>Nitrogen</td><td>500 g/palm/year</td></tr>
<tr><td>Potassium</td><td>1200 g/palm/year</td></tr></tbody></table>
</main></body></html>"""

TAMIL_HTML = """<html lang="ta"><head><title>தென்னை உரம்</title></head>
<body><main><h1>தென்னை உர மேலாண்மை</h1>
<p>தென்னை மரங்களுக்கு சமச்சீர் உரம் தேவை.</p></main></body></html>""".encode()


def _redistributable_source(db: Session, name: str = "Open Agri Source") -> KnowledgeSource:
    """A source with a recorded redistribution grant.

    The licence named here is a synthetic test fixture, not a claim about any
    real organisation's terms.
    """
    from app.services.sources import register_source

    source = register_source(
        db,
        name=name,
        base_url="https://open.example.test/",
        category="agriculture",
        organisation="Example Agricultural Institute (synthetic fixture)",
        region="Tamil Nadu, India",
        licence="CC BY 4.0 (synthetic test fixture)",
        licence_url="https://creativecommons.org/licenses/by/4.0/",
        attribution_text="Example Agricultural Institute",
        request_delay_seconds=0,
    )
    record_permission(
        db,
        source=source,
        status="redistribution_allowed",
        basis=(
            "Synthetic test fixture: content authored by this project and "
            "released for redistribution."
        ),
        evidence_url="https://open.example.test/licence",
    )
    db.commit()
    return source


def _approved_document(
    db: Session,
    source: KnowledgeSource,
    reviewer: User,
    *,
    url: str = "https://open.example.test/coconut.html",
    payload: bytes = AGRONOMY_HTML,
):
    document = register_document(db, source=source, url=url)
    db.commit()
    extract_document_record(db, document=document, payload=payload)
    db.commit()
    review_document(db, document=document, approve=True, reviewer=reviewer)
    db.commit()
    return document


@pytest.fixture
def built(db: Session, reviewer_user: User, tmp_path: Path):
    source = _redistributable_source(db)
    _approved_document(db, source, reviewer_user)
    spec = PackageSpec(
        key="tn-agriculture",
        display_name="Tamil Nadu agriculture",
        version="1.0.0",
        language="en",
        region="Tamil Nadu, India",
    )
    return build_package(db, spec, output_dir=tmp_path / "packages")


# --- the file itself -------------------------------------------------------


class TestPackageFile:
    def test_a_real_sqlite_file_is_produced(self, built) -> None:
        assert built.path.is_file()
        assert built.byte_size > 0
        with open(built.path, "rb") as handle:
            # Every SQLite database begins with this header.
            assert handle.read(16) == b"SQLite format 3\x00"

    def test_the_file_opens_and_answers_queries(self, built) -> None:
        """The actual acceptance criterion: open it and query it."""
        connection = sqlite3.connect(f"file:{built.path}?mode=ro", uri=True)
        try:
            documents = connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            sections = connection.execute("SELECT COUNT(*) FROM sections").fetchone()[0]
            sources = connection.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
            assert documents == 1
            assert sections > 5
            assert sources == 1
        finally:
            connection.close()

    def test_a_compressed_copy_is_produced(self, built) -> None:
        assert built.compressed_path.is_file()
        assert built.compressed_size < built.byte_size
        with gzip.open(built.compressed_path, "rb") as handle:
            assert handle.read(16) == b"SQLite format 3\x00"

    def test_the_manifest_is_written_next_to_it(self, built) -> None:
        manifest_path = built.path.parent / "tn-agriculture-1.0.0.manifest.json"
        assert manifest_path.is_file()
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["package_key"] == "tn-agriculture"
        assert manifest["checksum_sha256"] == built.checksum_sha256

    def test_the_checksum_matches_the_bytes(self, built) -> None:
        import hashlib

        digest = hashlib.sha256(built.path.read_bytes()).hexdigest()
        assert digest == built.checksum_sha256

    def test_package_meta_carries_its_identity(self, built) -> None:
        connection = sqlite3.connect(built.path)
        try:
            meta = dict(connection.execute("SELECT key, value FROM package_meta"))
        finally:
            connection.close()
        assert meta["package_key"] == "tn-agriculture"
        assert meta["version"] == "1.0.0"
        assert meta["schema_version"] == PACKAGE_SCHEMA_VERSION
        assert meta["region"] == "Tamil Nadu, India"
        assert meta["document_count"] == "1"


# --- offline search --------------------------------------------------------


class TestOfflineSearch:
    def _search(self, path: Path, query: str) -> list[tuple]:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return connection.execute(
                "SELECT m.kind, s.text, d.title, sec.section_path"
                " FROM search"
                " JOIN search_map m ON m.rowid = search.rowid"
                " LEFT JOIN sections sec ON sec.id = m.section_id"
                " LEFT JOIN documents d ON d.id = m.document_id"
                " LEFT JOIN sections s ON s.id = m.section_id"
                " WHERE search MATCH ? ORDER BY rank LIMIT 10",
                (query,),
            ).fetchall()
        finally:
            connection.close()

    def test_full_text_search_finds_real_content(self, built) -> None:
        results = self._search(built.path, "potassium")
        assert results, "FTS returned nothing for a term that is in the document"
        assert any("Potassium" in (row[1] or "") for row in results)

    def test_search_results_carry_their_document_title(self, built) -> None:
        results = self._search(built.path, "fertiliser")
        assert results
        assert results[0][2] == "Coconut Nutrient Management"

    def test_search_results_carry_a_citable_section_path(self, built) -> None:
        results = self._search(built.path, "splits")
        assert results
        assert any(row[3] for row in results)

    def test_headings_are_not_indexed_as_search_targets(self, built) -> None:
        connection = sqlite3.connect(built.path)
        try:
            kinds = {
                row[0]
                for row in connection.execute(
                    "SELECT s.kind FROM search_map m JOIN sections s ON s.id = m.section_id"
                )
            }
        finally:
            connection.close()
        assert "heading" not in kinds

    def test_tamil_text_is_searchable(
        self, db: Session, reviewer_user: User, tmp_path: Path
    ) -> None:
        """unicode61 must tokenise Tamil, or regional search is useless."""
        source = _redistributable_source(db, "Tamil Source")
        _approved_document(
            db,
            source,
            reviewer_user,
            url="https://open.example.test/ta.html",
            payload=TAMIL_HTML,
        )
        result = build_package(
            db,
            PackageSpec(key="ta-pack", display_name="Tamil", version="1.0.0", language="ta"),
            output_dir=tmp_path / "ta",
        )
        results = self._search(result.path, "தென்னை")
        assert results, "Tamil query returned nothing"
        assert any("தென்னை" in (row[1] or "") for row in results)

    def test_a_term_that_is_absent_returns_nothing(self, built) -> None:
        assert self._search(built.path, "aquaculture") == []


# --- content fidelity ------------------------------------------------------


class TestContentFidelity:
    def test_tables_keep_their_grid_in_the_package(self, built) -> None:
        connection = sqlite3.connect(built.path)
        try:
            row = connection.execute(
                "SELECT table_data FROM sections WHERE kind = 'table'"
            ).fetchone()
        finally:
            connection.close()
        assert row is not None
        grid = json.loads(row[0])
        assert grid["headers"] == ["Nutrient", "Dose"]
        assert ["Nitrogen", "500 g/palm/year"] in grid["rows"]

    def test_every_document_carries_its_source_and_licence(self, built) -> None:
        """A farmer must be able to see who said this."""
        connection = sqlite3.connect(built.path)
        try:
            rows = connection.execute(
                "SELECT d.title, s.name, s.licence, s.attribution"
                " FROM documents d JOIN sources s ON s.id = d.source_id"
            ).fetchall()
        finally:
            connection.close()
        assert rows
        for _title, name, licence, attribution in rows:
            assert name
            assert licence
            assert attribution

    def test_categories_are_shipped(self, built) -> None:
        connection = sqlite3.connect(built.path)
        try:
            categories = [
                row[0] for row in connection.execute("SELECT category FROM categories")
            ]
        finally:
            connection.close()
        assert categories
        assert "soil_nutrients" in categories

    def test_species_and_vernacular_names_are_shipped(
        self, db: Session, reviewer_user: User, tmp_path: Path
    ) -> None:
        source = _redistributable_source(db)
        _approved_document(db, source, reviewer_user)
        species = Species(
            scientific_name="Cocos nucifera",
            accepted_name="Cocos nucifera",
            rank="species",
            kingdom="Plantae",
            family="Arecaceae",
            genus="Cocos",
            verification_status=VerificationStatus.EXPERT_VERIFIED,
        )
        db.add(species)
        db.flush()
        db.add(
            SpeciesName(
                species_id=species.id,
                language_code="ta",
                name="தென்னை",
                name_type="common",
                is_preferred=True,
            )
        )
        db.commit()

        result = build_package(
            db,
            PackageSpec(key="sp", display_name="Species", version="1.0.0"),
            output_dir=tmp_path / "sp",
        )
        connection = sqlite3.connect(result.path)
        try:
            assert connection.execute("SELECT COUNT(*) FROM species").fetchone()[0] == 1
            names = connection.execute(
                "SELECT language_code, name FROM species_names"
            ).fetchall()
        finally:
            connection.close()
        assert ("ta", "தென்னை") in names


# --- the redistribution gate -----------------------------------------------


class TestRedistributionGate:
    def test_a_discovery_only_source_contributes_nothing(
        self, db: Session, tnau_source: KnowledgeSource, tmp_path: Path
    ) -> None:
        """TNAU holds discovery permission; none of it may be redistributed."""
        record_permission(
            db,
            source=tnau_source,
            status="discovery_allowed",
            basis="Metadata-only audit.",
        )
        db.commit()
        register_document(db, source=tnau_source, url="https://agritech.tnau.ac.in/a.html")
        db.commit()

        result = build_package(
            db,
            PackageSpec(key="blocked", display_name="Blocked", version="1.0.0"),
            output_dir=tmp_path / "b",
        )
        assert result.is_empty
        assert result.manifest["counts"]["documents"] == 0

    def test_an_extraction_only_source_contributes_nothing(
        self, db: Session, reviewer_user: User, tnau_source: KnowledgeSource, tmp_path: Path
    ) -> None:
        """Permission to extract is not permission to redistribute."""
        record_permission(
            db,
            source=tnau_source,
            status="extraction_allowed",
            basis="Written permission to extract only (test fixture).",
        )
        db.commit()
        _approved_document(
            db, tnau_source, reviewer_user, url="https://agritech.tnau.ac.in/a.html"
        )

        result = build_package(
            db,
            PackageSpec(key="x", display_name="X", version="1.0.0"),
            output_dir=tmp_path / "x",
        )
        assert result.is_empty
        assert result.exclusions.documents_without_redistribution == 1
        assert any(
            "redistribute" in reason
            for reason in result.exclusions.sources_without_redistribution
        )

    def test_an_unapproved_document_is_excluded(
        self, db: Session, tmp_path: Path
    ) -> None:
        """Nothing unreviewed reaches a farmer."""
        source = _redistributable_source(db)
        document = register_document(db, source=source, url="https://open.example.test/a.html")
        db.commit()
        extract_document_record(db, document=document, payload=AGRONOMY_HTML)
        db.commit()
        assert document.status is DocumentStatus.EXTRACTED  # not approved

        result = build_package(
            db,
            PackageSpec(key="u", display_name="U", version="1.0.0"),
            output_dir=tmp_path / "u",
        )
        assert result.is_empty
        assert result.exclusions.documents_not_approved == 1

    def test_a_rejected_document_is_excluded(
        self, db: Session, reviewer_user: User, tmp_path: Path
    ) -> None:
        source = _redistributable_source(db)
        document = register_document(db, source=source, url="https://open.example.test/a.html")
        db.commit()
        extract_document_record(db, document=document, payload=AGRONOMY_HTML)
        db.commit()
        review_document(db, document=document, approve=False, reviewer=reviewer_user)
        db.commit()

        result = build_package(
            db,
            PackageSpec(key="r", display_name="R", version="1.0.0"),
            output_dir=tmp_path / "r",
        )
        assert result.is_empty

    def test_an_empty_package_explains_itself(
        self, db: Session, tnau_source: KnowledgeSource, tmp_path: Path
    ) -> None:
        """An empty package must never be mysterious."""
        record_permission(
            db, source=tnau_source, status="discovery_allowed", basis="Metadata only."
        )
        db.commit()
        register_document(db, source=tnau_source, url="https://agritech.tnau.ac.in/a.html")
        db.commit()
        result = build_package(
            db,
            PackageSpec(key="e", display_name="E", version="1.0.0"),
            output_dir=tmp_path / "e",
        )
        exclusions = result.manifest["exclusions"]
        assert exclusions["documents_not_approved"] >= 1
        assert result.manifest["notes"]

    def test_the_licence_manifest_lists_contributing_licences(self, built) -> None:
        assert built.manifest["licences"] == ["CC BY 4.0 (synthetic test fixture)"]
        assert built.manifest["sources"][0]["attribution"]


# --- filtering -------------------------------------------------------------


class TestFiltering:
    def test_a_category_filter_selects_matching_documents(
        self, db: Session, reviewer_user: User, tmp_path: Path
    ) -> None:
        source = _redistributable_source(db)
        _approved_document(db, source, reviewer_user)
        result = build_package(
            db,
            PackageSpec(
                key="nutrients",
                display_name="Soil and nutrients",
                version="1.0.0",
                categories=("soil_nutrients",),
            ),
            output_dir=tmp_path / "n",
        )
        assert result.manifest["counts"]["documents"] == 1

    def test_a_non_matching_category_filter_excludes_everything(
        self, db: Session, reviewer_user: User, tmp_path: Path
    ) -> None:
        source = _redistributable_source(db)
        _approved_document(db, source, reviewer_user)
        result = build_package(
            db,
            PackageSpec(
                key="fisheries",
                display_name="Fisheries",
                version="1.0.0",
                categories=("fisheries",),
            ),
            output_dir=tmp_path / "f",
        )
        assert result.is_empty
        assert result.exclusions.categories_filtered_out == 1

    def test_species_can_be_excluded(
        self, db: Session, reviewer_user: User, tmp_path: Path
    ) -> None:
        source = _redistributable_source(db)
        _approved_document(db, source, reviewer_user)
        db.add(
            Species(
                scientific_name="Oryza sativa",
                rank="species",
                verification_status=VerificationStatus.UNVERIFIED,
            )
        )
        db.commit()
        result = build_package(
            db,
            PackageSpec(
                key="nospecies", display_name="No species", version="1.0.0",
                include_species=False,
            ),
            output_dir=tmp_path / "ns",
        )
        connection = sqlite3.connect(result.path)
        try:
            assert connection.execute("SELECT COUNT(*) FROM species").fetchone()[0] == 0
        finally:
            connection.close()


# --- validation ------------------------------------------------------------


class TestValidation:
    def test_a_freshly_built_package_validates(self, built) -> None:
        result = validate_package(built.path, expected_sha256=built.checksum_sha256)
        assert result.ok, result.problems
        assert result.counts["documents"] == 1
        assert result.meta["schema_version"] == PACKAGE_SCHEMA_VERSION

    def test_a_wrong_checksum_is_detected(self, built) -> None:
        result = validate_package(built.path, expected_sha256="0" * 64)
        assert result.ok is False
        assert any("Checksum mismatch" in p for p in result.problems)

    def test_a_truncated_package_is_detected(self, built, tmp_path: Path) -> None:
        """A half-downloaded package must never be installed."""
        broken = tmp_path / "broken.sqlite"
        broken.write_bytes(built.path.read_bytes()[: built.byte_size // 2])
        result = validate_package(broken, expected_sha256=built.checksum_sha256)
        assert result.ok is False

    def test_a_missing_file_is_reported(self, tmp_path: Path) -> None:
        result = validate_package(tmp_path / "nope.sqlite")
        assert result.ok is False
        assert "does not exist" in result.problems[0]

    def test_validation_rejects_unapproved_content(
        self, built, tmp_path: Path
    ) -> None:
        """Defence in depth: the validator re-checks what the builder promised."""
        tampered = tmp_path / "tampered.sqlite"
        tampered.write_bytes(built.path.read_bytes())
        connection = sqlite3.connect(tampered)
        try:
            connection.execute(
                "UPDATE documents SET verification_status = 'unverified'"
            )
            connection.commit()
        finally:
            connection.close()
        result = validate_package(tampered)
        assert result.ok is False
        assert any("not approved" in p for p in result.problems)

    def test_validation_detects_an_orphaned_section(
        self, built, tmp_path: Path
    ) -> None:
        tampered = tmp_path / "orphan.sqlite"
        tampered.write_bytes(built.path.read_bytes())
        connection = sqlite3.connect(tampered)
        try:
            connection.execute("DELETE FROM documents")
            connection.commit()
        finally:
            connection.close()
        result = validate_package(tampered)
        assert result.ok is False
        assert any("missing document" in p for p in result.problems)


# --- versioning ------------------------------------------------------------


class TestVersioning:
    def test_two_versions_produce_separate_files(
        self, db: Session, reviewer_user: User, tmp_path: Path
    ) -> None:
        source = _redistributable_source(db)
        _approved_document(db, source, reviewer_user)
        out = tmp_path / "v"
        first = build_package(
            db, PackageSpec(key="p", display_name="P", version="1.0.0"), output_dir=out
        )
        second = build_package(
            db, PackageSpec(key="p", display_name="P", version="1.1.0"), output_dir=out
        )
        assert first.path != second.path
        assert first.path.is_file() and second.path.is_file()

    def test_adding_a_document_changes_the_checksum(
        self, db: Session, reviewer_user: User, tmp_path: Path
    ) -> None:
        """An incremental update must be detectable by checksum alone."""
        source = _redistributable_source(db)
        _approved_document(db, source, reviewer_user)
        out = tmp_path / "i"
        first = build_package(
            db, PackageSpec(key="p", display_name="P", version="1.0.0"), output_dir=out
        )
        _approved_document(
            db,
            source,
            reviewer_user,
            url="https://open.example.test/second.html",
            payload=AGRONOMY_HTML.replace(b"Coconut", b"Banana"),
        )
        second = build_package(
            db, PackageSpec(key="p", display_name="P", version="1.1.0"), output_dir=out
        )
        assert second.checksum_sha256 != first.checksum_sha256
        assert second.manifest["counts"]["documents"] == 2

    def test_rollback_is_possible_because_the_old_file_survives(
        self, db: Session, reviewer_user: User, tmp_path: Path
    ) -> None:
        source = _redistributable_source(db)
        _approved_document(db, source, reviewer_user)
        out = tmp_path / "rb"
        first = build_package(
            db, PackageSpec(key="p", display_name="P", version="1.0.0"), output_dir=out
        )
        build_package(
            db, PackageSpec(key="p", display_name="P", version="1.1.0"), output_dir=out
        )
        # The previous version is still a valid, installable package.
        assert validate_package(first.path, expected_sha256=first.checksum_sha256).ok


class TestUnreviewedClaimsAreNotShipped:
    """Approving a document must not publish its machine-extracted claims.

    The builder previously selected every claim belonging to an approved
    document. Approving one document would therefore have shipped all of its
    candidates to farmers verbatim -- including ones a reviewer had rejected --
    because approving a document says the extraction is faithful, not that its
    claims are true.
    """

    def _claim_on(self, db: Session, document, status):
        from app.database.models import (
            KnowledgeCategory,
            KnowledgeClaim,
            KnowledgeRecord,
        )

        record = KnowledgeRecord(
            title="Test record",
            category=KnowledgeCategory.AGRICULTURE,
            source_id=document.source_id,
            source_document_id=document.id,
            language="en",
        )
        db.add(record)
        db.flush()
        claim = KnowledgeClaim(
            record_id=record.id,
            claim_type="nutrient_requirement",
            statement=f"Apply 120 kg/ha nitrogen ({status.value}).",
            source_id=document.source_id,
            source_url=document.url,
            source_document_id=document.id,
            verification_status=status,
        )
        db.add(claim)
        db.flush()
        return claim

    def _claims_in(self, path: Path) -> list[str]:
        import sqlite3

        with sqlite3.connect(path) as connection:
            return [r[0] for r in connection.execute("SELECT statement FROM claims")]

    def test_a_machine_extracted_claim_does_not_reach_the_package(
        self, db: Session, reviewer_user: User, tmp_path: Path
    ) -> None:
        from app.database.models import VerificationStatus

        source = _redistributable_source(db)
        document = _approved_document(db, source, reviewer_user)
        self._claim_on(db, document, VerificationStatus.MACHINE_EXTRACTED)
        db.commit()

        built = build_package(
            db,
            PackageSpec(key="unreviewed", display_name="U", version="1.0.0"),
            output_dir=tmp_path / "p",
        )

        assert self._claims_in(built.path) == []

    def test_a_rejected_claim_does_not_reach_the_package(
        self, db: Session, reviewer_user: User, tmp_path: Path
    ) -> None:
        from app.database.models import VerificationStatus

        source = _redistributable_source(db)
        document = _approved_document(db, source, reviewer_user)
        self._claim_on(db, document, VerificationStatus.DISPUTED)
        db.commit()

        built = build_package(
            db,
            PackageSpec(key="rejected", display_name="R", version="1.0.0"),
            output_dir=tmp_path / "p",
        )

        assert self._claims_in(built.path) == []

    def test_a_human_reviewed_claim_does_reach_the_package(
        self, db: Session, reviewer_user: User, tmp_path: Path
    ) -> None:
        from app.database.models import VerificationStatus

        source = _redistributable_source(db)
        document = _approved_document(db, source, reviewer_user)
        self._claim_on(db, document, VerificationStatus.HUMAN_REVIEWED)
        db.commit()

        built = build_package(
            db,
            PackageSpec(key="reviewed", display_name="A", version="1.0.0"),
            output_dir=tmp_path / "p",
        )

        statements = self._claims_in(built.path)
        assert len(statements) == 1
        assert "human_reviewed" in statements[0]

    def test_an_expert_verified_claim_also_reaches_the_package(
        self, db: Session, reviewer_user: User, tmp_path: Path
    ) -> None:
        from app.database.models import VerificationStatus

        source = _redistributable_source(db)
        document = _approved_document(db, source, reviewer_user)
        self._claim_on(db, document, VerificationStatus.EXPERT_VERIFIED)
        db.commit()

        built = build_package(
            db,
            PackageSpec(key="expert", display_name="E", version="1.0.0"),
            output_dir=tmp_path / "p",
        )

        assert len(self._claims_in(built.path)) == 1
