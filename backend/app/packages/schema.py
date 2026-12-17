"""The offline knowledge package schema.

A package is a single SQLite file that the Android app opens directly with
``expo-sqlite``. Its schema is deliberately **not** the Foundry schema: the
server's 43 tables carry workflow state a farmer's phone has no use for
(jobs, permissions, audit, revisions). A package carries only published
knowledge plus the provenance needed to show where an answer came from.

Design constraints, all driven by the phone:

* **One file, no migrations on device.** ``schema_version`` is checked on
  install; an incompatible package is rejected rather than half-read.
* **FTS5 with the unicode61 tokenizer**, so Tamil and other Indic scripts
  tokenise correctly. ``remove_diacritics 2`` keeps Indic combining marks
  meaningful while still folding Latin accents.
* **Every record keeps its source.** A farmer must be able to see which
  institution said this, under what licence, and whether a human verified it.
  A package without provenance would make the app unable to tell a verified
  extension recommendation from an unreviewed AI guess.
* **No write tables.** The package is read-only on device; user state lives in
  the app's own storage, so a package can be replaced wholesale on update.
"""
from __future__ import annotations

#: Bumped on any breaking change to the tables below. The Android installer
#: refuses a package whose major version it does not implement.
PACKAGE_SCHEMA_VERSION = "1.0.0"

#: Minimum app schema support required to read a 1.x package.
MIN_APP_SCHEMA = "1.0.0"

# --- DDL -------------------------------------------------------------------

SCHEMA_SQL = """
-- Package identity and integrity. Exactly one row.
CREATE TABLE package_meta (
    key           TEXT PRIMARY KEY,
    value         TEXT
);

-- Contributing sources, with the licence that permits redistribution.
CREATE TABLE sources (
    id                TEXT PRIMARY KEY,
    name              TEXT NOT NULL,
    organisation      TEXT,
    url               TEXT,
    licence           TEXT,
    licence_url       TEXT,
    attribution       TEXT,
    permission_status TEXT NOT NULL,
    region            TEXT,
    country           TEXT
);

-- One row per published document.
CREATE TABLE documents (
    id                  TEXT PRIMARY KEY,
    source_id           TEXT NOT NULL REFERENCES sources(id),
    title               TEXT,
    url                 TEXT NOT NULL,
    author              TEXT,
    publication_date    TEXT,
    language            TEXT,
    page_count          INTEGER,
    content_hash        TEXT,
    -- 'approved' only: nothing unreviewed is shipped to a farmer.
    verification_status TEXT NOT NULL,
    reviewed_at         TEXT,
    extraction_quality  REAL
);

CREATE INDEX idx_documents_source   ON documents(source_id);
CREATE INDEX idx_documents_language ON documents(language);

-- Citable blocks. This is what search returns and what the app displays.
CREATE TABLE sections (
    id             TEXT PRIMARY KEY,
    document_id    TEXT NOT NULL REFERENCES documents(id),
    ordinal        INTEGER NOT NULL,
    kind           TEXT NOT NULL,
    heading_level  INTEGER,
    page_number    INTEGER,
    section_path   TEXT,
    language       TEXT,
    text           TEXT NOT NULL,
    -- JSON {headers, rows} for table sections; the grid is never flattened.
    table_data     TEXT
);

CREATE INDEX idx_sections_document ON sections(document_id, ordinal);
CREATE INDEX idx_sections_kind     ON sections(kind);

-- Agricultural categories, multi-label.
CREATE TABLE categories (
    document_id TEXT NOT NULL REFERENCES documents(id),
    category    TEXT NOT NULL,
    confidence  REAL NOT NULL,
    is_primary  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (document_id, category)
);

CREATE INDEX idx_categories_category ON categories(category);

-- Species catalogue, when the package includes taxonomy.
CREATE TABLE species (
    id                  TEXT PRIMARY KEY,
    scientific_name     TEXT NOT NULL,
    accepted_name       TEXT,
    rank                TEXT,
    kingdom             TEXT,
    family              TEXT,
    genus               TEXT,
    verification_status TEXT NOT NULL,
    source_id           TEXT REFERENCES sources(id)
);

CREATE INDEX idx_species_scientific ON species(scientific_name);
CREATE INDEX idx_species_family     ON species(family);

-- Vernacular names, which is how a farmer actually searches.
CREATE TABLE species_names (
    species_id    TEXT NOT NULL REFERENCES species(id),
    language_code TEXT NOT NULL,
    name          TEXT NOT NULL,
    name_type     TEXT,
    is_preferred  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (species_id, language_code, name)
);

CREATE INDEX idx_species_names_name ON species_names(name);
CREATE INDEX idx_species_names_lang ON species_names(language_code);

-- Atomic agricultural claims with their applicability conditions.
-- Two claims differing on crop, region, season or stage are BOTH kept: they
-- are differently scoped, not contradictory.
CREATE TABLE claims (
    id                  TEXT PRIMARY KEY,
    document_id         TEXT REFERENCES documents(id),
    section_id          TEXT REFERENCES sections(id),
    claim_type          TEXT NOT NULL,
    statement           TEXT NOT NULL,
    crop_name           TEXT,
    variety_name        TEXT,
    region              TEXT,
    season              TEXT,
    growth_stage        TEXT,
    soil_type           TEXT,
    value_numeric       REAL,
    value_min           REAL,
    value_max           REAL,
    original_value_text TEXT,
    original_unit       TEXT,
    evidence_class      TEXT,
    verification_status TEXT NOT NULL,
    page_number         INTEGER,
    section_reference   TEXT
);

CREATE INDEX idx_claims_crop     ON claims(crop_name);
CREATE INDEX idx_claims_region   ON claims(region);
CREATE INDEX idx_claims_type     ON claims(claim_type);
CREATE INDEX idx_claims_document ON claims(document_id);

-- Knowledge graph edges, for "related knowledge" navigation.
CREATE TABLE relationships (
    id                  TEXT PRIMARY KEY,
    subject_type        TEXT NOT NULL,
    subject_id          TEXT NOT NULL,
    predicate           TEXT NOT NULL,
    object_type         TEXT NOT NULL,
    object_id           TEXT NOT NULL,
    confidence          REAL,
    region              TEXT,
    verification_status TEXT,
    document_id         TEXT REFERENCES documents(id)
);

CREATE INDEX idx_rel_subject ON relationships(subject_type, subject_id);
CREATE INDEX idx_rel_object  ON relationships(object_type, object_id);

-- Translations, with the original always preserved alongside.
CREATE TABLE translations (
    id             TEXT PRIMARY KEY,
    entity_type    TEXT NOT NULL,
    entity_id      TEXT NOT NULL,
    field_name     TEXT NOT NULL,
    language_code  TEXT NOT NULL,
    original_text  TEXT NOT NULL,
    translated_text TEXT NOT NULL,
    -- 'machine' | 'human_reviewed' | 'approved': the app must be able to warn
    -- that a dosage was machine-translated.
    status         TEXT NOT NULL,
    method         TEXT
);

CREATE INDEX idx_translations_entity ON translations(entity_type, entity_id, language_code);

-- Image metadata. Binaries are NOT shipped in a knowledge package.
CREATE TABLE images (
    id          TEXT PRIMARY KEY,
    document_id TEXT REFERENCES documents(id),
    species_id  TEXT REFERENCES species(id),
    url         TEXT,
    alt_text    TEXT,
    caption     TEXT,
    licence     TEXT,
    attribution TEXT
);
"""

# FTS5 over the searchable text. ``content=''`` makes it a contentless index:
# the text lives once in `sections`, and the index stores only the terms, which
# roughly halves the package size.
FTS_SQL = """
CREATE VIRTUAL TABLE search USING fts5(
    text,
    title,
    section_path,
    crop,
    -- unicode61 tokenises Indic scripts correctly; remove_diacritics 2 folds
    -- Latin accents without destroying Indic combining marks.
    tokenize = 'unicode61 remove_diacritics 2',
    content = ''
);

-- Maps an FTS rowid back to what it indexed. A contentless FTS5 table cannot
-- store columns itself, so the mapping lives here.
CREATE TABLE search_map (
    rowid       INTEGER PRIMARY KEY,
    kind        TEXT NOT NULL,
    record_id   TEXT NOT NULL,
    document_id TEXT,
    section_id  TEXT,
    species_id  TEXT
);

CREATE INDEX idx_search_map_record ON search_map(kind, record_id);
"""

#: Tables a reader may expect to exist, used by the integrity check.
EXPECTED_TABLES: tuple[str, ...] = (
    "package_meta",
    "sources",
    "documents",
    "sections",
    "categories",
    "species",
    "species_names",
    "claims",
    "relationships",
    "translations",
    "images",
    "search",
    "search_map",
)


__all__ = [
    "EXPECTED_TABLES",
    "FTS_SQL",
    "MIN_APP_SCHEMA",
    "PACKAGE_SCHEMA_VERSION",
    "SCHEMA_SQL",
]
