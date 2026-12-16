# GrowGuide Android integration

The existing `growguide-android` application (Expo / React Native,
JavaScript, `com.suriya.growguide`) is **not modified by this repository**.
This document specifies the contract between the two.

> Status: the distribution API contract is live and the read endpoints return
> real data. Package generation is Milestone 5 and the sync client is
> Milestone 6, so no artefact can be downloaded yet — `/download` returns 404
> rather than a placeholder.

## Non-negotiables

1. The app **never** connects to PostgreSQL.
2. No administrative API key, database credential or signing private key is
   shipped in the APK. The app carries only the **public** verification key.
3. The app never writes to the Foundry; the distribution API is read-only
   except for `POST /sync/acknowledge`.
4. The existing Claude/Gemini provider abstraction stays independent of the
   knowledge synchronisation engine. Package sync must not depend on it, and it
   must not depend on package sync.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/packages` | packages with a published version |
| GET | `/api/v1/packages/latest` | latest published version per package |
| GET | `/api/v1/packages/{id}/manifest` | signed manifest |
| GET | `/api/v1/packages/{id}/download` | SQLite artefact |
| GET | `/api/v1/sync/changes` | incremental change feed |
| POST | `/api/v1/sync/acknowledge` | report an applied package version |

## Manifest

```json
{
  "package_id": "tn-agriculture",
  "display_name": "Tamil Nadu Agriculture",
  "version": "1.4.0",
  "schema_version": "1.0.0",
  "language": "ta",
  "region": "Tamil Nadu, India",
  "category": "agriculture",
  "created_at": "2026-03-01T06:12:00Z",
  "published_at": "2026-03-01T07:00:00Z",
  "record_count": 4812,
  "claim_count": 19344,
  "byte_size": 11534336,
  "checksum_sha256": "…",
  "signature": "…",
  "signature_algorithm": "ed25519",
  "signing_key_id": "foundry-2026-01",
  "compatibility": { "min_app_version": "1.3.0", "schema_version": "1.0.0" },
  "source_manifest": { "…": "per-source attribution" },
  "licence_manifest": { "…": "per-source licence terms" },
  "download_url": "/api/v1/packages/tn-agriculture/download"
}
```

`source_manifest` and `licence_manifest` ship with every package so each claim
remains traceable to its origin on the device, offline.

## Planned packages

`core.sqlite`, `english.sqlite`, `tamil.sqlite`, `tn-agriculture.sqlite`,
`coconut-knowledge.sqlite`, `livestock-knowledge.sqlite`.

## Install sequence the app must follow

1. `GET /packages/latest`; compare `version` against the installed version.
2. If newer, check `compatibility.min_app_version` and `schema_version` against
   the build. **Stop** if incompatible — never install a package the app cannot
   read.
3. Download to **temporary** storage, not over the active database.
4. Verify the SHA-256 checksum. Mismatch → discard.
5. Verify the signature against the public key in the build. Failure → discard
   and report. An unverified package is never installed, whatever the checksum.
6. Open the SQLite file read-only and run integrity checks:
   `PRAGMA integrity_check`, expected tables present, `schema_version` row
   matches the manifest, FTS5 index queryable.
7. **Atomically activate**: move the verified file into place in one operation
   and switch the active handle. Never mutate the live database in place.
8. Retain the previous version for rollback until the new one has served at
   least one successful query.
9. `POST /sync/acknowledge` with the applied version.
10. On any post-activation failure, roll back to the retained version.

## Offline search

Packages ship SQLite FTS5 so the app searches locally with no network. Expo
SQLite is appropriate; a native module should be introduced only where Expo
genuinely cannot do the job, preserving the existing architecture.

## Integration tests to write in Milestone 6

- package download and checksum verification;
- signature verification, including a deliberately corrupted signature;
- schema-compatibility refusal;
- installation into temporary storage then atomic activation;
- rollback after a simulated post-activation failure;
- full-text search in airplane mode.
