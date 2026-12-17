# GrowGuide build checkpoint

Resume point for the master build directive. Nothing marked **Done** needs
rebuilding. Everything here was verified by execution, not by inspection.

**Verified at this checkpoint**

| Check | Result |
|---|---|
| Backend test suite | **639 passed** |
| Ruff | clean |
| Dashboard production build | succeeds (51 modules) |
| Android lint (`npx eslint .`) | 0 errors, 1 pre-existing warning |
| Supabase PostgreSQL | 17.12 via session pooler, **43 tables**, ORM match exact |
| Supabase Storage | 4 private buckets verified |
| Alembic | 3 migrations, head `9efaed70f5bb` |

**Repositories**

| Project | Path | Branch |
|---|---|---|
| Foundry | `S:\Grow-Guide-Foundary\growguide-knowledge` | `feat/knowledge-platform` (3 commits) |
| Android | `S:\Agri-Guide\growguide-android` | `master` — ⚠ `src/` is **untracked** |

> **Android git risk.** The entire `src/` tree, `eas.json`, `eslint.config.js`,
> `package-lock.json` and `README.md` are untracked. There is no history to
> recover from if those files are lost. Committing them is recommended and was
> deliberately left to the owner rather than done automatically.

---

## Completion gates

| Gate | Status |
|---|---|
| 1 — Source and extraction pipeline | **PARTIAL** |
| 2 — AI processing and taxonomy | **NOT STARTED** (AI) / **BLOCKED** (taxonomy) |
| 3 — Evidence verification and knowledge graph | **NOT STARTED** |
| 4 — Search, multilingual, image intelligence | **PARTIAL** |
| 5 — Offline knowledge packages | **COMPLETE** server-side; **PARTIAL** on device |
| 6 — Dashboard and Android integration | **PARTIAL** |

### Gate 1 — PARTIAL

Done: source registration and permission ledger; discovery (website, sitemap,
link, PDF, document) with dedup, crawl limits, retries, error reporting;
extraction of **11 formats / 17 media types**; document registration with
permission validation; original + cleaned text persisted separately; sections
with page/heading-path citations; multi-label classification; versioned
re-extraction; approve/reject/archive review; full audit trail.

Missing: RSS discovery; scheduled discovery; source health monitoring; durable
job queue (still FastAPI background tasks); Documents dashboard page; document
and extraction REST endpoints; downloading a document from its source URL (the
pipeline accepts bytes, the fetch-and-store step is not wired).

### Gate 2 — NOT STARTED / BLOCKED

No AI provider abstraction exists. Taxonomy schema is migrated and the package
format ships species and vernacular names, but **0 species rows exist** and no
importer is written. Blocked on a licensed authority dataset — species must not
be fabricated to reach 35,000.

### Gate 3 — NOT STARTED

`knowledge_claims` carries complete provenance and applicability conditions, and
the package format ships claims and graph edges. No claim extraction, conflict
detection or graph service is written.

### Gate 4 — PARTIAL

Done: script detection for 10 Indian languages; Unicode-safe NFC storage;
FTS5 + `unicode61` search **inside packages**, proven with Tamil queries;
image metadata extracted from HTML/PDF/DOCX without binaries; image permission
gate enforced.

Missing: server-side PostgreSQL full-text search API; translation services;
vision model abstraction; embeddings and similarity search.

### Gate 5 — COMPLETE server-side, PARTIAL on device

Verified end to end: build → validate → store in the private bucket → publish →
download over HTTP → verify SHA-256 → open as SQLite → run FTS queries in
English *and* Tamil → roll back to a retained earlier artefact.

Enforced: only human-approved documents from sources holding recorded
redistribution permission; an empty package reports exactly why; a truncated or
tampered package is rejected; republishing a version number is refused.

Device-side install has not been executed — see Gate 6.

### Gate 6 — PARTIAL

Dashboard: 10 real pages against live APIs; 17 honest placeholders. The 30
modules the directive lists are not all built.

Android: the real app was found, inspected and extended **additively** —
`src/knowledge.js` (install/verify/search/rollback) and
`src/screens/Knowledge.js` (offline search UI), wired as an overlay from
Profile. Lints clean. **Not executed on a device**: no Android toolchain here,
and `expo-sqlite` requires a development build. Treat as written, not proven.

---

## External blockers

| Blocker | Consequence |
|---|---|
| **No source holds redistribution permission** | Real packages cannot be built. Verified with a clearly-labelled synthetic source. |
| **TNAU is discovery-only** | No TNAU content may be extracted. Enforced and tested. A human must read its disclaimer and record a basis. |
| No `ANTHROPIC_API_KEY` / `GOOGLE_API_KEY` | Gate 2 AI work cannot be verified live. |
| No licensed taxonomy dataset (GBIF/POWO) | Species catalogue stays at 0. |
| No Tesseract binary | Scanned PDFs flagged, never read. |
| No Android build toolchain | Device-side install unproven. |
| Redis not running | Durable job queue not in use. |

---

## Next, in dependency order

1. **Wire document fetching.** `extract_document_record` takes bytes; connect it
   to `SafeHttpClient` so a permitted document is fetched, stored in
   `source-documents`, then extracted. Completes Gate 1's data path.
2. **Documents + extraction REST API and dashboard page.** The pipeline is
   invisible until this exists.
3. **Durable jobs.** Replace background tasks with Celery against the configured
   Redis. Required by Gate 1 and §16.
4. **AI provider abstraction** over httpx — Claude/Gemini/local adapters, prompt
   and model versioning, structured-output validation, cost tracking. Gate 2.
5. **Claim extraction + verification workflow.** Gate 3.
6. **Server-side search API** (PostgreSQL FTS). Gate 4.
7. **Run the Android app on a device** and work the acceptance list in
   `docs/android-integration.md`. Gate 6.
8. **Remaining dashboard modules.**

---

## Subsystem map

```
backend/app/
  collectors/     discovery, robots, sitemap, SSRF-safe HTTP, URL canonicalisation,
                  versioned section classification
  extractors/     11 formats, quality scoring, pluggable OCR (no engine bundled)
  knowledge/      classification.py — 20 categories, versioned rules
  processing/     documents.py — permission-gated lifecycle
  packages/       schema.py, builder.py, publisher.py — offline SQLite packages
  storage/        modular adapter: local + Supabase, bucket policies
  services/       audit (append-only), sources, discovery_jobs, health
  api/v1/         auth, sources, ingestion, overview, storage, packages
```

Still empty scaffolds: `app/review/`, `app/taxonomy/`, `app/publishing/`.
