"""Offline knowledge package generation.

Builds a single SQLite file the Android app opens directly. The build is
driven entirely by what is actually in the database -- there is no sample
content and no placeholder row.

What may be included
--------------------
Only material that is **both**:

1. from a source holding :data:`Capability.REDISTRIBUTE` with a recorded legal
   basis, and
2. human-approved (``DocumentStatus.APPROVED``).

Anything else is excluded and *counted* in the build report, so an empty
package is explained rather than mysterious. A package built from a database
with no redistributable approved content is therefore empty by design, and the
report says exactly why.

Integrity
---------
Every package carries a SHA-256 of its own bytes, computed after the file is
finalised and stored alongside it in the manifest rather than inside it (a hash
cannot cover itself). The Android installer verifies the hash before the
package replaces a working one.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import shutil
import sqlite3
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collectors.permissions import Capability
from app.database.models import (
    DocumentCategory,
    DocumentSection,
    DocumentStatus,
    KnowledgeClaim,
    KnowledgeSource,
    SourceDocument,
    Species,
    SpeciesName,
    Translation,
)
from app.knowledge.evidence import HUMAN_VERIFIED
from app.packages.schema import (
    EXPECTED_TABLES,
    FTS_SQL,
    PACKAGE_SCHEMA_VERSION,
    SCHEMA_SQL,
)
from app.services.sources import check_capability


@dataclass
class PackageSpec:
    """What to put in a package."""

    key: str
    display_name: str
    version: str
    language: str = "en"
    region: str | None = None
    #: Agricultural category values to include. Empty means every category.
    categories: tuple[str, ...] = ()
    #: Restrict to these source ids. Empty means every permitted source.
    source_ids: tuple[uuid.UUID, ...] = ()
    include_species: bool = True
    include_claims: bool = True
    description: str | None = None


@dataclass
class ExclusionReport:
    """Why content did not make it in. An empty package must be explainable."""

    documents_not_approved: int = 0
    documents_without_redistribution: int = 0
    sources_without_redistribution: list[str] = field(default_factory=list)
    categories_filtered_out: int = 0

    def as_dict(self) -> dict:
        return {
            "documents_not_approved": self.documents_not_approved,
            "documents_without_redistribution": self.documents_without_redistribution,
            "sources_without_redistribution": self.sources_without_redistribution,
            "categories_filtered_out": self.categories_filtered_out,
        }


@dataclass
class BuildResult:
    """Outcome of one package build."""

    path: Path
    manifest: dict
    exclusions: ExclusionReport
    checksum_sha256: str
    byte_size: int
    compressed_path: Path | None = None
    compressed_size: int | None = None

    @property
    def record_count(self) -> int:
        return int(self.manifest["counts"]["documents"])

    @property
    def is_empty(self) -> bool:
        return self.record_count == 0


def build_package(
    db: Session,
    spec: PackageSpec,
    *,
    output_dir: Path,
    compress: bool = True,
) -> BuildResult:
    """Build one offline package and return its manifest and checksum."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{spec.key}-{spec.version}.sqlite"
    target = output_dir / filename

    exclusions = ExclusionReport()
    documents, sources = _select_content(db, spec, exclusions)

    # Built into a temporary file and moved into place, so an interrupted build
    # never leaves a half-written package where a reader could find it.
    with tempfile.TemporaryDirectory(prefix="ggpkg-") as workdir:
        staging = Path(workdir) / filename
        connection = sqlite3.connect(staging)
        try:
            connection.executescript(SCHEMA_SQL)
            connection.executescript(FTS_SQL)
            counts = _populate(db, connection, spec, documents, sources)
            manifest = _write_meta(connection, spec, counts, exclusions)
            connection.commit()
            # VACUUM compacts the file; ANALYZE lets the phone's query planner
            # use the indexes rather than scanning.
            connection.execute("ANALYZE")
            connection.execute("VACUUM")
            connection.commit()
        finally:
            connection.close()
        shutil.move(str(staging), str(target))

    checksum = _sha256_file(target)
    byte_size = target.stat().st_size
    manifest["checksum_sha256"] = checksum
    manifest["byte_size"] = byte_size

    compressed_path: Path | None = None
    compressed_size: int | None = None
    if compress:
        compressed_path = target.with_suffix(".sqlite.gz")
        with open(target, "rb") as raw, gzip.open(compressed_path, "wb", compresslevel=9) as out:
            shutil.copyfileobj(raw, out)
        compressed_size = compressed_path.stat().st_size
        manifest["compressed_sha256"] = _sha256_file(compressed_path)
        manifest["compressed_size"] = compressed_size

    (output_dir / f"{spec.key}-{spec.version}.manifest.json").write_text(
        json.dumps(manifest, indent=2, default=str), encoding="utf-8"
    )

    return BuildResult(
        path=target,
        manifest=manifest,
        exclusions=exclusions,
        checksum_sha256=checksum,
        byte_size=byte_size,
        compressed_path=compressed_path,
        compressed_size=compressed_size,
    )


# --- selection -------------------------------------------------------------


def _select_content(
    db: Session, spec: PackageSpec, exclusions: ExclusionReport
) -> tuple[list[SourceDocument], dict[uuid.UUID, KnowledgeSource]]:
    """Pick the documents that may legally and legitimately ship.

    Two independent filters, both required. Redistribution permission is
    evaluated per source against the live ledger, not read from a cached flag.
    """
    conditions = [SourceDocument.is_current.is_(True)]
    if spec.source_ids:
        conditions.append(SourceDocument.source_id.in_(spec.source_ids))

    candidates = list(db.scalars(select(SourceDocument).where(*conditions)))

    permitted_sources: dict[uuid.UUID, KnowledgeSource] = {}
    refused_sources: set[uuid.UUID] = set()
    selected: list[SourceDocument] = []

    for document in candidates:
        if document.status is not DocumentStatus.APPROVED:
            exclusions.documents_not_approved += 1
            continue

        source_id = document.source_id
        if source_id in refused_sources:
            exclusions.documents_without_redistribution += 1
            continue
        if source_id not in permitted_sources:
            source = db.get(KnowledgeSource, source_id)
            if source is None:
                exclusions.documents_without_redistribution += 1
                continue
            decision = check_capability(db, source, Capability.REDISTRIBUTE)
            if not decision.allowed:
                refused_sources.add(source_id)
                exclusions.sources_without_redistribution.append(
                    f"{source.name}: {decision.reason}"
                )
                exclusions.documents_without_redistribution += 1
                continue
            permitted_sources[source_id] = source

        if spec.categories:
            assigned = {
                row.category.value
                for row in db.scalars(
                    select(DocumentCategory).where(
                        DocumentCategory.document_id == document.id
                    )
                )
            }
            if not assigned & set(spec.categories):
                exclusions.categories_filtered_out += 1
                continue

        selected.append(document)

    # Drop sources that contributed nothing after filtering.
    used = {d.source_id for d in selected}
    return selected, {k: v for k, v in permitted_sources.items() if k in used}


# --- population ------------------------------------------------------------


def _populate(
    db: Session,
    connection: sqlite3.Connection,
    spec: PackageSpec,
    documents: list[SourceDocument],
    sources: dict[uuid.UUID, KnowledgeSource],
) -> dict[str, int]:
    """Copy the selected records into the package."""
    counts = dict.fromkeys(
        (
            "sources",
            "documents",
            "sections",
            "categories",
            "species",
            "species_names",
            "claims",
            "translations",
            "images",
            "relationships",
            "search_rows",
        ),
        0,
    )

    for source in sources.values():
        connection.execute(
            "INSERT INTO sources (id, name, organisation, url, licence, licence_url,"
            " attribution, permission_status, region, country)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                str(source.id),
                source.name,
                source.organisation,
                source.base_url,
                source.licence,
                source.licence_url,
                source.attribution_text,
                source.permission_status.value,
                source.region,
                source.country,
            ),
        )
        counts["sources"] += 1

    fts_rows: list[tuple[str, str, str, str, str, str, str | None, str | None]] = []
    document_ids = [d.id for d in documents]

    for document in documents:
        connection.execute(
            "INSERT INTO documents (id, source_id, title, url, author,"
            " publication_date, language, page_count, content_hash,"
            " verification_status, reviewed_at, extraction_quality)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                str(document.id),
                str(document.source_id),
                document.title,
                document.url,
                document.author,
                document.publication_date.isoformat() if document.publication_date else None,
                document.language,
                document.page_count,
                document.content_sha256,
                # Only approved documents reach this point, which is what the
                # app shows as "verified".
                "approved",
                document.reviewed_at.isoformat() if document.reviewed_at else None,
                document.extraction_quality,
            ),
        )
        counts["documents"] += 1

        for section in db.scalars(
            select(DocumentSection)
            .where(DocumentSection.document_id == document.id)
            .order_by(DocumentSection.ordinal)
        ):
            connection.execute(
                "INSERT INTO sections (id, document_id, ordinal, kind, heading_level,"
                " page_number, section_path, language, text, table_data)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    str(section.id),
                    str(document.id),
                    section.ordinal,
                    section.kind,
                    section.heading_level,
                    section.page_number,
                    section.section_path,
                    section.language,
                    section.text,
                    json.dumps(section.table_data) if section.table_data else None,
                ),
            )
            counts["sections"] += 1
            # Headings alone are poor search targets; the body text is what a
            # farmer's query should match.
            if section.kind != "heading" and section.text.strip():
                fts_rows.append(
                    (
                        "section",
                        str(section.id),
                        section.text,
                        document.title or "",
                        section.section_path or "",
                        "",
                        str(document.id),
                        str(section.id),
                    )
                )

        for category in db.scalars(
            select(DocumentCategory).where(DocumentCategory.document_id == document.id)
        ):
            connection.execute(
                "INSERT INTO categories (document_id, category, confidence, is_primary)"
                " VALUES (?,?,?,?)",
                (
                    str(document.id),
                    category.category.value,
                    category.confidence,
                    1 if category.is_primary else 0,
                ),
            )
            counts["categories"] += 1

    if spec.include_claims and document_ids:
        # Only claims a person has signed off. Selecting every claim belonging
        # to an approved document would ship the machine's candidates verbatim
        # -- including ones a reviewer rejected -- because approving a document
        # says the extraction is faithful, not that its claims are true.
        for claim in db.scalars(
            select(KnowledgeClaim).where(
                KnowledgeClaim.source_document_id.in_(document_ids),
                KnowledgeClaim.verification_status.in_(tuple(HUMAN_VERIFIED)),
            )
        ):
            connection.execute(
                "INSERT INTO claims (id, document_id, section_id, claim_type, statement,"
                " crop_name, variety_name, region, season, growth_stage, soil_type,"
                " value_numeric, value_min, value_max, original_value_text,"
                " original_unit, evidence_class, verification_status, page_number,"
                " section_reference) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    str(claim.id),
                    str(claim.source_document_id) if claim.source_document_id else None,
                    None,
                    claim.claim_type,
                    claim.statement,
                    claim.crop_name,
                    claim.variety_name,
                    claim.region,
                    claim.season,
                    claim.growth_stage,
                    claim.soil_type,
                    claim.value_numeric,
                    claim.value_min,
                    claim.value_max,
                    claim.original_value_text,
                    claim.original_unit,
                    claim.evidence_class.value,
                    claim.verification_status.value,
                    claim.page_number,
                    claim.section_reference,
                ),
            )
            counts["claims"] += 1
            fts_rows.append(
                (
                    "claim",
                    str(claim.id),
                    claim.statement,
                    claim.claim_type,
                    claim.section_reference or "",
                    claim.crop_name or "",
                    str(claim.source_document_id) if claim.source_document_id else None,
                    None,
                )
            )

    if spec.include_species:
        for species in db.scalars(select(Species)):
            connection.execute(
                "INSERT INTO species (id, scientific_name, accepted_name, rank,"
                " kingdom, family, genus, verification_status, source_id)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    str(species.id),
                    species.scientific_name,
                    species.accepted_name,
                    species.rank,
                    species.kingdom,
                    species.family,
                    species.genus,
                    species.verification_status.value,
                    None,
                ),
            )
            counts["species"] += 1
            names = list(
                db.scalars(select(SpeciesName).where(SpeciesName.species_id == species.id))
            )
            for name in names:
                connection.execute(
                    "INSERT OR IGNORE INTO species_names (species_id, language_code,"
                    " name, name_type, is_preferred) VALUES (?,?,?,?,?)",
                    (
                        str(species.id),
                        name.language_code,
                        name.name,
                        name.name_type,
                        1 if name.is_preferred else 0,
                    ),
                )
                counts["species_names"] += 1
            # A farmer searches the vernacular name, so it is indexed next to
            # the scientific one rather than only beneath it.
            vernacular = " ".join(n.name for n in names)
            fts_rows.append(
                (
                    "species",
                    str(species.id),
                    f"{species.scientific_name} {vernacular}".strip(),
                    species.scientific_name,
                    species.family or "",
                    "",
                    None,
                    None,
                )
            )

    if document_ids:
        for translation in db.scalars(
            select(Translation).where(Translation.entity_id.in_(document_ids))
        ):
            connection.execute(
                "INSERT INTO translations (id, entity_type, entity_id, field_name,"
                " language_code, original_text, translated_text, status, method)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    str(translation.id),
                    translation.entity_type,
                    str(translation.entity_id),
                    translation.field_name,
                    translation.language_code,
                    translation.original_text,
                    translation.translated_text,
                    translation.status.value,
                    translation.translation_method,
                ),
            )
            counts["translations"] += 1

    # FTS last, so the index is built once over the final content.
    for kind, record_id, text, title, section_path, crop, doc_id, section_id in fts_rows:
        cursor = connection.execute(
            "INSERT INTO search_map (kind, record_id, document_id, section_id, species_id)"
            " VALUES (?,?,?,?,?)",
            (
                kind,
                record_id,
                doc_id,
                section_id,
                record_id if kind == "species" else None,
            ),
        )
        connection.execute(
            "INSERT INTO search (rowid, text, title, section_path, crop)"
            " VALUES (?,?,?,?,?)",
            (cursor.lastrowid, text, title, section_path, crop),
        )
        counts["search_rows"] += 1

    return counts


def _write_meta(
    connection: sqlite3.Connection,
    spec: PackageSpec,
    counts: dict[str, int],
    exclusions: ExclusionReport,
) -> dict:
    """Write package_meta and return the manifest."""
    source_manifest = [
        {
            "id": row[0],
            "name": row[1],
            "organisation": row[2],
            "url": row[3],
            "licence": row[4],
            "licence_url": row[5],
            "attribution": row[6],
            "permission_status": row[7],
        }
        for row in connection.execute(
            "SELECT id, name, organisation, url, licence, licence_url, attribution,"
            " permission_status FROM sources"
        )
    ]
    licence_manifest = sorted(
        {entry["licence"] for entry in source_manifest if entry["licence"]}
    )

    manifest = {
        "package_key": spec.key,
        "display_name": spec.display_name,
        "version": spec.version,
        "schema_version": PACKAGE_SCHEMA_VERSION,
        "language": spec.language,
        "region": spec.region,
        "categories": list(spec.categories),
        "description": spec.description,
        "created_at": datetime.now(UTC).isoformat(),
        "counts": counts,
        "sources": source_manifest,
        "licences": licence_manifest,
        "exclusions": exclusions.as_dict(),
        "notes": [
            "Only human-approved documents from sources holding recorded "
            "redistribution permission are included.",
            "Image binaries are never shipped in a knowledge package; only "
            "image metadata and attribution.",
        ],
    }

    rows = {
        "package_key": spec.key,
        "display_name": spec.display_name,
        "version": spec.version,
        "schema_version": PACKAGE_SCHEMA_VERSION,
        "language": spec.language,
        "region": spec.region or "",
        "created_at": manifest["created_at"],
        "document_count": str(counts["documents"]),
        "section_count": str(counts["sections"]),
        "species_count": str(counts["species"]),
        "claim_count": str(counts["claims"]),
        "source_count": str(counts["sources"]),
        "licences": json.dumps(licence_manifest),
        "categories": json.dumps(list(spec.categories)),
    }
    connection.executemany(
        "INSERT INTO package_meta (key, value) VALUES (?,?)", list(rows.items())
    )
    return manifest


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --- validation ------------------------------------------------------------


@dataclass
class ValidationResult:
    ok: bool
    problems: list[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    counts: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "problems": self.problems,
            "meta": self.meta,
            "counts": self.counts,
        }


def validate_package(path: Path, *, expected_sha256: str | None = None) -> ValidationResult:
    """Open a built package and check it is actually usable.

    Run against the finished file rather than the build process, because the
    thing the phone opens is the file. Checks the checksum, the schema version,
    that every expected table exists, that the FTS index answers a query, and
    that nothing unapproved slipped in.
    """
    problems: list[str] = []
    path = Path(path)
    if not path.is_file():
        return ValidationResult(ok=False, problems=[f"{path} does not exist"])

    if expected_sha256:
        actual = _sha256_file(path)
        if actual != expected_sha256:
            problems.append(
                f"Checksum mismatch: expected {expected_sha256[:16]}..., "
                f"got {actual[:16]}..."
            )

    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        problems.append(f"Package could not be opened: {exc}")
        return ValidationResult(ok=False, problems=problems)

    meta: dict = {}
    counts: dict = {}
    try:
        # A truncated or corrupt download is the single most likely failure on
        # a mobile connection, and it surfaces here as a DatabaseError from the
        # very first read. It must be REPORTED, not raised: the installer's
        # whole job is to reject a bad package without crashing.
        integrity = connection.execute("PRAGMA quick_check").fetchone()
        if integrity and integrity[0] != "ok":
            problems.append(f"SQLite integrity check failed: {integrity[0]}")

        present = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','view')"
            )
        }
        for table in EXPECTED_TABLES:
            if table not in present:
                problems.append(f"Missing table: {table}")

        if "package_meta" in present:
            meta = dict(connection.execute("SELECT key, value FROM package_meta"))
            schema_version = meta.get("schema_version")
            if schema_version != PACKAGE_SCHEMA_VERSION:
                problems.append(
                    f"Schema version {schema_version!r} is not "
                    f"{PACKAGE_SCHEMA_VERSION!r}"
                )

        for table in ("sources", "documents", "sections", "categories", "species", "claims"):
            if table in present:
                counts[table] = connection.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]

        # Referential integrity: SQLite does not enforce FKs unless asked.
        if {"documents", "sources"} <= present:
            orphans = connection.execute(
                "SELECT COUNT(*) FROM documents d"
                " LEFT JOIN sources s ON s.id = d.source_id WHERE s.id IS NULL"
            ).fetchone()[0]
            if orphans:
                problems.append(f"{orphans} document(s) reference a missing source")
        if {"sections", "documents"} <= present:
            orphans = connection.execute(
                "SELECT COUNT(*) FROM sections x"
                " LEFT JOIN documents d ON d.id = x.document_id WHERE d.id IS NULL"
            ).fetchone()[0]
            if orphans:
                problems.append(f"{orphans} section(s) reference a missing document")

        # Nothing unapproved may ship.
        if "documents" in present:
            unapproved = connection.execute(
                "SELECT COUNT(*) FROM documents WHERE verification_status <> 'approved'"
            ).fetchone()[0]
            if unapproved:
                problems.append(f"{unapproved} document(s) are not approved")

        # The FTS index must actually answer a query.
        if "search" in present and counts.get("sections", 0):
            try:
                connection.execute(
                    "SELECT rowid FROM search WHERE search MATCH 'a' LIMIT 1"
                ).fetchall()
            except sqlite3.Error as exc:
                problems.append(f"Full-text index is not queryable: {exc}")
    except sqlite3.DatabaseError as exc:
        # Reached when the file is not a readable SQLite database at all --
        # a truncated download, a corrupted write, or an HTML error page saved
        # under a .sqlite name. Reported so the installer keeps the package it
        # already has.
        problems.append(f"Package is not a readable SQLite database: {exc}")
    finally:
        connection.close()

    return ValidationResult(ok=not problems, problems=problems, meta=meta, counts=counts)


__all__ = [
    "BuildResult",
    "ExclusionReport",
    "PackageSpec",
    "ValidationResult",
    "build_package",
    "validate_package",
]
