# Master build directive — progress checkpoint

Tracks the comprehensive build against `MASTER BUILD DIRECTIVE` §1–26. Work
resumes from this file: nothing recorded as **Done** needs rebuilding.

**Last updated:** after Workstream 1 (document extraction).
**Suite at this checkpoint:** 545 tests passing, Ruff clean, dashboard builds.

---

## Honest status by directive section

| § | Area | Status | Notes |
|---|---|---|---|
| 2 | Repository inspection | **Done** | 41-table schema, working sources/permissions/discovery/storage/auth/audit |
| 3 | Source discovery and ingestion | **Partial** | Website/sitemap/link/PDF discovery, dedup, crawl limits, error reporting all working from Milestone 2. **Missing:** RSS discovery, discovery scheduling, source health monitoring, extended source-type/reliability/contact fields |
| 4 | Document extraction engine | **Done** | See below |
| 5 | AI knowledge processing | **Not started** | Models (`model_registry`, `knowledge_records`) exist; no provider abstraction, no job queue |
| 6 | Taxonomy database | **Schema only** | `species`, `species_names`, `taxonomic_synonyms`, `taxonomic_relationships` migrated and queryable; `app/taxonomy/` is an empty scaffold; 0 rows |
| 7 | Knowledge database | **Schema only** | Crop/soil/nutrient/pest/disease/livestock/fisheries/forestry tables migrated; no services |
| 8 | Knowledge graph | **Not started** | No relationship-edge table yet |
| 9 | Evidence and verification | **Schema only** | `knowledge_claims` carries full provenance (source, page, section, units, evidence class, verification status, revision history); no comparison/conflict-detection services |
| 10 | Multilingual engine | **Partial** | Script detection for 10 Indian languages working and tested; `translations` table migrated; no translation services |
| 11 | Image intelligence | **Partial** | Image metadata extracted from HTML/PDF/DOCX without binaries; `image_assets` table migrated; permission gate enforced on the images bucket. No classification or embeddings |
| 12 | Search and retrieval | **Not started** | No FTS indexes, no search API |
| 13 | Research management | **Schema only** | `research_studies` migrated; reference extraction working |
| 14 | Knowledge quality | **Partial** | Extraction quality scoring done; duplicate/unit/consistency checks not built |
| 15 | Knowledge packages | **Not started** | `knowledge_packages`, `package_versions` migrated; `/api/v1/packages` returns an honest empty list |
| 16 | Backend API | **Partial** | Auth, users, sources, discovery, jobs, pages, inventory, audit, settings, storage, health. **Missing:** documents, extraction, AI, taxonomy, crops, soil, nutrients, pests, diseases, livestock, fisheries, research, evidence, graph, search, images, analytics |
| 17 | Admin dashboard | **Partial** | 8 real pages (Overview, Data Sources, Source Detail, Inventory, Collector, Jobs, Job Detail, URL History, Audit Logs, Settings + infrastructure health). 17 honest placeholders |
| 18 | Job management | **Partial** | Inline FastAPI background tasks; Celery + Redis configured but no durable queue in use. Directive explicitly requires moving off in-memory tasks |
| 19 | Android integration | **Not started** | No contract document, no package endpoints beyond the empty list |
| 20 | Security | **Done** (for built surface) | SSRF guard, domain allowlist, redirect revalidation, RBAC, append-only audit, SecretStr, private buckets, signed URLs, key/MIME/size validation, rate limiting, XXE disabled |
| 21 | Performance | **Partial** | Indexes on all FK/filter columns, pagination everywhere, pooled Postgres with pre-ping. No caching layer, no search indexes |
| 22 | Testing | **Partial** | 545 tests over the built surface |
| 23 | Documentation | **Partial** | architecture, permissions, api, operations, supabase, decisions, android-integration (stub), extraction (this checkpoint) |

---

## Workstream 1 — Document extraction engine (§4) · DONE

### Modules

```
backend/app/extractors/
  base.py        contract, blocks/tables/images, normalisation, script detection
  html.py        HTML + XHTML, main-content detection, citation metadata
  pdf.py         pypdf catalogue + pdfminer layout; heading and table recovery
  office.py      DOCX via body-XML walk (preserves paragraph/table order)
  tabular.py     CSV (delimiter sniffing) and XLSX (one table per sheet)
  structured.py  JSON (incl. JSON Lines), XML (XXE-safe), plain text, Markdown
  ocr.py         pluggable OCR interface; NullOcrEngine active
  quality.py     weighted extraction quality score with stated reasons
  __init__.py    registry, media-type resolution, OCR orchestration
```

### Formats supported

HTML, XHTML, PDF, DOCX, XLSX, CSV/TSV, TXT, Markdown, JSON, JSON Lines, XML —
17 media types. Resolution order: declared media type → filename extension →
magic bytes, with a mismatch recorded on the document.

### Extracted per document

Title, authors, publisher, publication date, language + per-script character
counts, page count, headings with depth, paragraphs, list items, tables with
headers and rows intact, captions, references, links, image metadata, page
numbers, section paths (`Cultivation > Irrigation`), raw text, cleaned text,
SHA-256 content hash, issue list, quality score.

### Deliberate design positions

- **Raw text is kept separate from cleaned text.** Cleaning is NFC + control
  stripping + de-hyphenation + whitespace collapse. NFC not NFKC, so `½` and
  `m²` survive — they are units.
- **Tables keep their grid.** Flattening an agronomic table to prose destroys
  the value↔header↔unit pairing.
- **A scanned PDF is never reported as empty.** It is flagged
  `is_scanned`/`needs_ocr` with an explicit reason.
- **OCR output is never silently substituted.** Unavailable or
  below-confidence output leaves the document unread and routed to review.
- **XML parses with entities, DTD loading and network access disabled**, and
  the DTD declaration is not retained.

### Known limitations

1. **No OCR engine in this deployment.** Tesseract binary absent. Scanned
   documents extract to zero text and are correctly flagged. See
   `requirements-extraction.txt` for enabling it.
2. **PDF table recovery is heuristic** (column-gap geometry) and always marked
   `is_partial`. PDFs carry no table markup.
3. **PDF heading detection needs font-size variation.** A uniformly-typeset PDF
   falls back to textual signals (numbered/ALL-CAPS lines).
4. **No DOC (legacy binary), ODT, RTF or PPTX.** Adding one is a new
   `DocumentExtractor` subclass plus a registry entry.
5. **Devanagari is reported as `hi`** — it is shared with Marathi, Nepali and
   Sanskrit. `AMBIGUOUS_SCRIPTS` records the ambiguity.
6. **Extraction is not yet wired to the database.** `extract_document()` is a
   pure function over bytes; the `SourceDocument` lifecycle, the permission-gated
   pipeline and the API are Workstream 2.

### Tests — 101, all passing

`tests/extraction/test_extractors.py` covers registry resolution and
mislabelled payloads, magic-byte sniffing, DOCX/XLSX disambiguation, HTML
(metadata, headings, sections, lists, tables, images, references, chrome
removal, entity-encoded Tamil, broken encodings, empty pages), PDF (metadata,
text, headings, geometric tables, page numbers, references), scanned PDF
(flagging, no fabricated text, OCR reported unavailable), DOCX (styles, lists,
tables, Tamil, body order), XLSX (per-sheet tables, float noise, empty
workbooks), CSV (delimiters, numeric first row), JSON (paths, JSON Lines,
invalid input), XML (paths, attributes, **XXE blocked**), plain text
(setext/Markdown headings, Tamil), normalisation (hyphenation, spaces,
fractions, NFC, control characters), language detection across 7 Indian
scripts, quality scoring, and provenance (hash stability, raw/cleaned
separation, JSON-serialisable metadata).

Fixtures in `tests/fixtures/documents.py` are generated in-process — including
a hand-built standards-conforming PDF writer — so no third-party document is
bundled or reproduced.

---

## Next workstreams, in dependency order

**2. Document lifecycle + permission-gated pipeline.** Extend `SourceDocument`
with the 10-state status enum, add `document_sections` and
`document_categories`, add the extraction job type, wire `extract_document()`
behind `check_capability(EXTRACT_CONTENT)`, store originals in the
`source-documents` bucket, add the documents/extraction APIs and the Documents
dashboard page. **TNAU stays discovery-only throughout.**

**3. Agricultural classification.** 20-category hierarchical multi-label
classifier, versioned rule table (the pattern already proven by
`app/collectors/sections.py`).

**4. AI processing.** Provider abstraction over httpx (no vendor SDK),
Claude/Gemini/local adapters, durable job queue, prompt and model version
tracking, structured-output validation, cost tracking. **Blocked for live
verification:** no `ANTHROPIC_API_KEY` or `GOOGLE_API_KEY` configured.

**5. Claims, evidence and verification.** Claim extraction into the existing
provenance-complete `knowledge_claims`, conflict detection that preserves
differently-scoped claims, review workflow.

**6. Taxonomy services.** Name normalisation, synonym reconciliation,
multilingual names, external-authority import. **Needs an authority dataset**
(GBIF/POWO) — none is bundled, and species must not be fabricated.

**7. Search.** PostgreSQL FTS with multilingual configurations, filters,
source-aware ranking.

**8. Knowledge packages + Android contract.** SQLite generation, manifests,
checksums, incremental updates, versioned download endpoints.

**9. Durable job infrastructure.** Replace in-memory background tasks with
Celery against the configured Redis.

**10. Remaining dashboard sections and documentation.**

---

## External dependencies that block live verification

| Capability | Blocker |
|---|---|
| OCR of scanned documents | Tesseract binary + `tam`/`eng` packs not installed |
| Scanned-PDF OCR | No rasteriser (PyMuPDF or pdf2image + poppler) |
| AI processing | No `ANTHROPIC_API_KEY` / `GOOGLE_API_KEY` |
| TNAU content extraction | **Permission not granted** — discovery-only. A human must read the portal's disclaimer (the audit located it) and record a legal basis |
| Taxonomy population | No licensed taxonomic authority dataset present |
| Durable job queue | Redis configured but not running locally |
