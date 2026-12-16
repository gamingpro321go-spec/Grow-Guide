# Architecture

## Shape of the system

A single FastAPI application, one PostgreSQL database, one React dashboard and
an optional Celery worker. Deliberately not microservices: the pipeline is a
sequence of stages over one dataset, and splitting it would multiply the number
of places a permission check could be missed.

```
Administrator
      │
      ▼
React dashboard (Vite + Tailwind, JavaScript)
      │  JSON over HTTP; holds only the signed-in user's session token
      ▼
FastAPI  ── auth / RBAC ── permission gate ── SSRF guard ── rate limiting
      │
      ├── collectors   robots, sitemaps, URL canonicalisation, discovery
      ├── extractors   HTML, PDF, tables, OCR            (Milestone 3)
      ├── processing   AI structuring, dedup, conflicts  (Milestone 4)
      ├── review       human verification                (Milestone 4)
      └── publishing   SQLite/FTS5 packages, signing     (Milestone 5)
      │
      ▼
PostgreSQL  (canonical source of truth, 40 tables)
      │
      ▼
SQLite knowledge packages  ──signed, checksummed──►  GrowGuide Android
```

The Android application never connects to PostgreSQL. It consumes signed,
versioned SQLite packages over the read-only distribution API.

## Collection path

Exactly one code path reaches the network: `SafeHttpClient.fetch`. It:

1. normalises the URL and rejects non-HTTP(S) schemes and embedded credentials;
2. checks the host against the allowlist derived from **registered sources**,
   which a job cannot widen;
3. resolves the host and refuses loopback, private, link-local, multicast,
   reserved and cloud-metadata addresses — including IPv4-mapped and 6to4 IPv6
   forms, which catches DNS rebinding;
4. follows redirects manually, re-validating every hop from scratch;
5. streams the body with a hard size cap, aborting an oversized response;
6. applies a politeness delay, raised to the robots.txt crawl-delay when the
   site asks for more.

Authentication, paywalls and anti-bot protections are never bypassed.

## Discovery stages

1. **robots.txt** — fetched and parsed into groups, allow/disallow rules with
   `*` and `$` support, and crawl-delay. The report states explicitly that
   robots.txt is not a copyright licence.
2. **Sitemaps** — declared locations first, then conventional ones; sitemap
   indexes are followed, gzip and plain-text variants handled. XML is parsed
   with entity resolution and network access disabled (XXE defence).
3. **Breadth-first metadata walk** — seeds from the base URL and sitemap
   entries, bounded by crawl depth and a URL cap. Each URL is canonicalised,
   scope-checked, robots-checked, then fetched for metadata only. Bodies are
   parsed in memory for links and discarded.
4. **Classification and reporting** — section classification, external-domain
   cataloguing, policy-document flagging, error collection, permission gaps.

## Data model

`KnowledgeClaim` is the provenance-bearing unit of the platform. Every claim
carries its source, source URL, document, page number, section reference,
quoted excerpt, publication date, language, original unit, normalised unit,
evidence class, verification status, reviewer and revision history. Source
attribution is non-nullable, which is asserted by a migration test.

Design choices that matter:

- **Stable UUID primary keys everywhere.** A scientific name is never a key:
  accepted names are revised, homonyms exist across kingdoms, and synonyms must
  resolve to something stable.
- **Original and normalised values side by side.** `dose_original_text` next to
  `dose_normalised`, `yield_original_text` next to `yield_value` + `yield_unit`.
  Normalisation never destroys the published wording.
- **Model output is quarantined.** `KnowledgeRecord.original_text` holds the
  verbatim source extract; `structured_payload` holds the model's candidate.
  They are separate columns and the candidate is never published directly.
- **Applicability conditions are first-class.** Crop, variety, region, season,
  soil, climate and growth stage are indexed columns on `KnowledgeClaim`, so two
  claims that differ on any of them are recognised as differently scoped rather
  than contradictory.
- **Research is kept apart.** `research_studies` carries methodology,
  limitations and an evidence class, separate from extension recommendations.
- **Traditional and evidence-backed uses never merge.** `medicinal_plants`
  stores them in two different columns.

## PostgreSQL and SQLite together

PostgreSQL is canonical and uses native `uuid` and `jsonb`. The same models run
on SQLite so the platform is testable and locally runnable without a server:
`app/database/types.py` degrades `GUID` to `CHAR(36)` and `JSONBType` to `JSON`
outside PostgreSQL. Alembic uses batch mode on SQLite, so one migration set
works on both. A test asserts the migrated schema matches the ORM metadata
exactly.

On SQLite the engine enables foreign keys, WAL and a 30-second busy timeout —
none are defaults, and without WAL a long crawl transaction blocks API reads.

## Background work

Celery with Redis is the production path. When `JOBS_RUN_INLINE=true`, the API
executes jobs via FastAPI background tasks instead, so a single-node deployment
works without Redis. Both call the same `execute_discovery_job`, so queued and
inline execution behave identically. Worker prefetch is 1 because crawling is
rate-limited rather than parallel.

## Trust boundaries

| Input | Treatment |
|---|---|
| Third-party HTML | Untrusted. Parsed in a `try`; parse failures recorded, never fatal. |
| Sitemap XML | Untrusted. No entity resolution, no network, bounded tree. |
| PDFs (Milestone 3) | Untrusted. Size-capped, MIME-validated, parsed out of process where possible. |
| AI output | A candidate, never knowledge. Schema-validated, then human-reviewed. |
| Dashboard requests | Authenticated, role-checked, schema-validated, rate-limited. |

## Secrets

Nothing secret reaches the browser or an APK. `GET /api/v1/settings` returns
only whether a key is configured, never its value — asserted by a test that
greps the response for the test secret.
