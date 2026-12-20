# GrowGuide Android integration

How the farmer-facing Expo app consumes the Foundry knowledge infrastructure.

**App repository:** `S:\Agri-Guide\growguide-android`
**Package:** `com.suriya.growguide` · Expo SDK 58 · React Native 0.88.2 · React 19.3.0
**Relationship:** two independent repositories, joined by an HTTP contract. The app
is never moved into the Foundry repo and Foundry never imports app code.

---

## What was integrated

The app already did one thing well: a grower brings their own Claude or Gemini
API key and asks questions online. That is untouched. What it could not do was
work **offline**, and that is what this integration adds.

| Added | File |
|---|---|
| Package install / verify / query engine | `src/knowledge.js` |
| Offline search and pack management UI | `src/screens/Knowledge.js` |
| Navigation wiring (overlay, like Tools/Settings) | `App.js` |
| Entry point from Profile | `src/screens/Profile.js` |

Nothing was renamed, no framework was migrated, no screen was rewritten. The
knowledge screen is an **overlay**, reached from Profile, so it takes none of the
five tab slots a thumb can reach.

New native dependencies, installed with `npx expo install` so versions match the SDK:

```
expo-sqlite      ~58.0.19   reads the package database
expo-file-system ~58.0.18   downloads it and computes its SHA-256
```

> These are native modules. Expo Go does not include them, so the app now needs a
> development build (`npx expo run:android`) or an EAS build. That is a real
> consequence of offline support, not an optional step.

---

## The contract

Four read-only endpoints. **No authentication**, by design: a published package
contains only redistributable, human-approved content, and an APK must never
carry an administrative credential.

| Endpoint | Returns |
|---|---|
| `GET /api/v1/packages` | Catalogue of published packages with version, size, checksum, download URL |
| `GET /api/v1/packages/{key}/manifest` | Full manifest: counts, source manifest, licence manifest, compatibility |
| `GET /api/v1/packages/{key}/versions` | Version history, so the app knows what it can roll back to |
| `GET /api/v1/packages/{key}/download` | The SQLite file itself |

The download response carries the integrity data in headers so a client can verify
without a second request:

```
Content-Type:              application/vnd.sqlite3
X-Package-Version:         1.0.0
X-Package-Schema-Version:  1.0.0
X-Checksum-SHA256:         <sha256 of the body>
Cache-Control:             public, max-age=86400, immutable
```

A published version is immutable — republishing the same version number is refused
by the server — so the response may be cached hard. A new version is a new
version string, which the catalogue surfaces as `updateAvailable`.

### Server address

There is no single hosted Foundry instance, so the app asks for one. It is stored
with `AsyncStorage` (plain app storage), **not** SecureStore: a base URL is not a
secret. Set it in **Profile → Offline knowledge → Knowledge packs → Knowledge server**.

---

## Install flow, and why it is ordered this way

```
download to <key>.incoming.sqlite    never under the live name
  ↓
compare byte size to the manifest    cheap check first
  ↓
verify SHA-256 (file.digest)         rejects a truncated download
  ↓
open it and read package_meta        a valid checksum can still be unreadable
  ↓
check schema major version           refuse a package this build cannot parse
  ↓
move live file → <key>.previous      the rollback copy
  ↓
move incoming → <key>.sqlite         atomic swap
  ↓
record in the installed registry
```

A failure at **any** step leaves the previously installed package exactly where it
was. On a mobile connection a half-finished download is the normal case, not the
exception, and installing one would leave a grower with a corrupt database and no
route back.

`rollback(key)` restores `<key>.previous.sqlite`. It exists because a package can
install perfectly and still be wrong — no checksum detects bad content.

---

## Reading a package offline

Once installed, **nothing touches the network**. No API key, no credit, no signal.

```js
import { search, documentSections, offlineSummary } from './src/knowledge';

const hits = await search('potassium', { language: 'ta', limit: 20 });
// → [{ title, text, sectionPath, pageNumber, table,
//      sourceName, licence, attribution, isVerified, categories }]
```

Full-text search uses FTS5 with the `unicode61 remove_diacritics 2` tokenizer.
That matters: the default tokenizer does not segment Indic scripts, so Tamil
search would silently return nothing. Each query word becomes a prefix term, so
partial typing matches.

### Provenance is not optional

Every result carries `sourceName`, `licence`, `attribution` and `isVerified`. The
UI shows a **Reviewed** / **Unreviewed** badge on the result itself rather than
behind a tap, and an unreviewed record gets an explicit warning to confirm with a
local agricultural officer. An agricultural recommendation without its source is
not something anyone should act on.

---

## Package schema (v1.0.0)

The package schema is deliberately **not** the Foundry schema. Foundry's 43 tables
carry workflow state — jobs, permissions, audit, revisions — that a phone has no
use for. A package carries published knowledge plus provenance:

```
package_meta    identity, version, counts, licences
sources         name, organisation, licence, licence_url, attribution
documents       title, url, language, verification_status, reviewed_at
sections        ordinal, kind, heading_level, page_number, section_path, text, table_data
categories      multi-label agricultural categories with confidence
species         scientific name, rank, family, genus, verification_status
species_names   vernacular names by language — how a grower actually searches
claims          atomic claims WITH their applicability conditions
relationships   knowledge-graph edges
translations    original text alongside the translation, with its status
images          metadata and attribution only; binaries are never shipped
search          FTS5 contentless index
search_map      FTS rowid → record
```

Two design points worth keeping:

- **Tables keep their grid** in `sections.table_data` as `{headers, rows}`. A dose
  schedule flattened into prose loses the value-to-header pairing that makes it
  usable, and the app renders it back as a grid.
- **Claims keep their conditions** (crop, variety, region, season, growth stage,
  soil). Two claims that differ on any of these are differently scoped, not
  contradictory, and both ship.

---

## Security

- **No Supabase credential, service-role key, or database password exists anywhere
  in the app.** The app's only secret is the grower's own AI API key, which
  predates this work and stays in SecureStore.
- The storage bucket stays private. Bytes are streamed through the API, so
  unpublishing a version actually stops serving it rather than hoping nobody kept
  a bucket URL.
- Packages are read-only on device. User state lives in the app's own storage, so
  a package can be replaced wholesale on update.
- The app never connects to PostgreSQL.

---

## Status

| Capability | State |
|---|---|
| Catalogue, manifest, versions, download endpoints | **Working**, tested |
| Build → publish → download → verify → open → query | **Working**, tested end to end |
| SHA-256 integrity, truncation rejection | **Working**, tested |
| Version history and rollback | **Working**, tested server-side |
| `src/knowledge.js` install/search/rollback engine | **Written, lints clean, NOT yet run on a device** |
| `src/screens/Knowledge.js` UI | **Written, lints clean, NOT yet run on a device** |
| Tamil + English offline search | **Working** in the package (proven by server-side FTS tests) |

### What is not yet verified

The Android code has **not been executed**. It needs a development build on a
device or emulator, which this environment has no Android toolchain for. Until
somebody runs it, treat `src/knowledge.js` and `src/screens/Knowledge.js` as
written-and-linted, not proven.

To verify:

```powershell
cd S:\Agri-Guide\growguide-android
npx expo run:android          # development build; Expo Go cannot load expo-sqlite
# then: Profile -> Offline knowledge -> set the server address -> Check the server
```

Acceptance checks to run on the device, in order:

1. Set the server address; **Check the server** lists the published packs.
2. Install one; the progress shows `downloading` then `verifying`.
3. Turn on flight mode. Search still returns results.
4. Search in Tamil; results come back.
5. Tap a result; the source, licence and Reviewed/Unreviewed badge are shown.
6. Publish `1.1.0` on the server; the pack shows **Update**.
7. Install it, then **Go back to previous version**; `1.0.0` returns.
8. Corrupt a download (stop mid-transfer); the install is refused and the previous
   pack still works.

## Live queries (added in Module Seven)

Alongside offline packages, the app can query a Foundry server directly through
three unauthenticated endpoints. `android/src/foundry.js` is the client; it
holds no credential of any kind.

| Endpoint | Returns |
|---|---|
| `POST /api/v1/mobile/ask` | A grounded answer with its citations, or an explicit "nothing collected covers this". |
| `GET /api/v1/mobile/graph/entities` | Verified graph entities, searchable by name and type. |
| `GET /api/v1/mobile/graph/entities/{id}/related` | Verified relationships, each with its applicability conditions. |

### Why these are safe to serve without authentication

Two gates, both narrower than the equivalent administration endpoints:

1. **Only sources with a recorded redistribution grant contribute.**
   `extract_content` permits the platform to process a source internally.
   Sending that text to an app installed on someone's phone is redistribution
   and needs its own grant. These endpoints use
   `retrieval.redistributable_source_ids()`, not `permitted_source_ids()`.
2. **Only human-verified graph facts are returned.** Machine-extracted
   candidates are excluded entirely.

An APK therefore never carries an administrative credential, and cannot reach
anything a reviewer has not cleared.

### What the app must not flatten

`mode` distinguishes three outcomes and the UI has to keep them apart:

* `grounded` -- a model rephrased the cited passages.
* `extractive` -- the passages are quoted verbatim; no model was involved.
  This is the normal production case, because a hosted API server cannot reach
  a locally hosted model.
* `no_answer` -- nothing relevant was found, and nothing was invented.

A relationship's `conditions` must be shown with the fact. A nitrogen rate
recorded for one region and season is not a universal recommendation, and
dropping the conditions for brevity is how scoped knowledge becomes bad advice.

### The free path

`Ask` previously sent a grower with no provider API key to Settings and
answered nothing. It now routes the question to the knowledge server instead,
when one is configured. Coverage is narrower than a commercial model's, and
every answer carries its sources -- which for someone about to apply a chemical
is the trade worth making.

A photo cannot be used on this path: the server has no image model, and the app
says so explicitly rather than dropping the image silently.
