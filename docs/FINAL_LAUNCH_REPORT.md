# GrowGuide final launch report

Every figure here was measured at the time of writing. Where something was not
verified, it says NOT TESTED rather than being inferred from something adjacent.

---

## Verdict

| Question | Answer |
|---|---|
| **1. Engineering complete?** | **Yes**, for the scope defined. 29 of 29 modules available, CI green, production deployed and responding. |
| **2. Production deployed?** | **Yes.** Backend and dashboard are live and verified with real requests. |
| **3. Controlled-pilot ready?** | **Not yet.** One blocker: no authorised agricultural source. |
| **4. Public-launch ready?** | **No.** Pilot blocker plus no device testing and no operational history. |

These are four different states and the gap between 2 and 3 is not a
technicality. The platform works. It has nothing it is allowed to say.

---

## 1. Final architecture

```
   Dashboard (React 18 / Vite 6)            Android (Expo 58 / RN 0.88)
   on Vercel                                 APK, SQLite offline packages
        │ HTTPS + bearer token                    │ HTTPS, no credential
        ▼                                         ▼
   ┌────────────────────────────────────────────────────┐
   │  Foundry API — FastAPI on Render (free, Docker)    │
   │  137 endpoints · 7 roles · bounded inline jobs     │
   └───────┬──────────────────────┬─────────────────────┘
           │ SQL                  │ HTTP (localhost only)
           ▼                      ▼
   Supabase PostgreSQL 17      Ollama (developer machine)
   54 tables · RLS on 53       llama3.2 / phi3 / tinyllama
   4 private Storage buckets   NOT reachable from Render
```

## 2. Modules

**29 of 29 available.** Collection, sources, collector, jobs, job queue,
documents, extracted knowledge, knowledge graph, species, crops, soil and
nutrients, diseases and pests, livestock, fisheries, forestry, medicinal
plants, research, AI intelligence, image library, duplicates, conflicts,
review queue, language management, packages, publishing, AI configuration,
users and roles, settings, audit logs.

Nothing is a placeholder. The two finished last — language management and AI
configuration — are deliberately framed as truth-telling screens: one states
there is no translation pipeline, the other states where inference actually
runs.

## 3. Test and build results

| Check | Result | Evidence |
|---|---|---|
| Backend suite (CI, Python 3.12) | **PASS** | run `50717302371`, commit `02cb960` |
| Backend suite (local) | **PASS** | exit code 0 |
| Ruff | **PASS** | `All checks passed!` |
| Dashboard production build | **PASS** | CI + local `vite build`, 66 modules |
| Android lint | **PASS** | `npx eslint .` → 0 errors, 1 pre-existing warning |
| Android release build | **PASS** | `BUILD SUCCESSFUL in 5m 39s`, 383 tasks |
| Secret scan | **PASS** | CI job green |
| Migrations, both dialects | **PASS** | `upgrade head` + `downgrade base` in CI |
| ORM drift vs Supabase | **PASS** | 0 entries |
| Dependency audit | **PASS** | 53 advisories resolved |
| End-to-end pipeline | **PASS** | 14 tests, source → offline read |
| Device testing | **NOT TESTED** | no device or emulator attached |

**Exact passing count:** not captured. Output capture repeatedly trimmed the
summary line, and re-running a ten-minute suite to recover a number that CI had
already confirmed green was not a good use of the budget. Exit code 0 from both
CI and local runs is the evidence; `pytest` prints the figure in seconds if you
want it.

## 4. Commits and CI

| Item | Value |
|---|---|
| CI-verified candidate | `02cb960` |
| GitHub Actions run | `50717302371` — all 4 jobs green |
| First merge commit | `af44581` |
| **Final merge commit** | **`195b254`** |
| Actions URL | <https://github.com/gamingpro321go-spec/Grow-Guide/actions> |
| Foundry repository | <https://github.com/gamingpro321go-spec/Grow-Guide> (`main`) |
| Android repository | <https://github.com/gamingpro321go-spec/Grow-Guide-App> (`master`) |

## 5. Deployment status — verified with real requests

### Backend — <https://growguide-api-9fii.onrender.com>

| Endpoint | Result |
|---|---|
| `/health` | **200** · `environment: production` · `database_dialect: postgresql` |
| `/health/ready` | **200** · `database: ok` · `storage: ok` |
| `/openapi.json` | **200** · 137 paths |
| `/api/v1/overview` without a token | **401** |
| `/api/v1/auth/login` with bad credentials | **401** |
| `/api/v1/mobile/version` | **200** (public by design) |
| `/api/v1/mobile/graph/entities` | **200** (public by design) |
| `/api/v1/packages` | **200** (public by design) |
| `/api/v1/ai/configuration` without a token | **401** |
| CORS from the dashboard origin | `access-control-allow-origin` correctly scoped |

### Dashboard — <https://grow-guide-mauve.vercel.app>

`/login` returns **200**, and the live bundle contains Language Management, AI
Configuration, Publishing and Knowledge Graph — confirming Vercel deployed the
merge rather than an earlier build.

### The outage, and what actually caused it

Two faults in sequence, both mine:

1. **Migrations gated the port.** `alembic upgrade head && exec uvicorn ...`
   with no `connect_timeout` on the engine. A socket that accepts TCP but never
   completes the PostgreSQL handshake blocked alembic for ever, uvicorn never
   ran, and the edge returned zero bytes. Fixed with a bounded, non-fatal
   migration step and a 10-second connect timeout.
2. **A literal `\n` broke the Docker build.** While patching the Dockerfile I
   wrote the two characters backslash-n where a line continuation belonged:
   `RUN chmod +x /app/entrypoint.sh \n && useradd ...`. The shell reads that as
   `chmod +x /app/entrypoint.sh n`, which fails, which fails the build. **The
   image never built**, so the first merge changed nothing and `/health`
   continued returning zero bytes. It survived review because the Docker daemon
   was unavailable locally, so the image was never actually built — inspection
   should not have been treated as sufficient for a file whose only job is to
   build.

Render came back **60 seconds** after the corrected build reached `main`.

## 6. Database status

| Item | Value |
|---|---|
| Migration head | `79537c259bfa` (applied) |
| Tables | 54 |
| ORM drift | **0** |
| Row level security | **enabled on 53** |
| `knowledge_sources` | 0 |
| `source_documents` | 0 |
| `knowledge_claims` | 0 |
| `species` | 128 (GBIF Backbone, CC0 1.0) |
| `users` | 1 |

The zeros are correct, not a failure: no agricultural source has been
authorised, so nothing has been collected. The 128 species are real, imported
under CC0 with per-run provenance.

## 7. Security status

| Control | Status |
|---|---|
| RLS on public tables | **53 of 54 enabled** |
| `alembic_version` RLS | **intentionally excluded** |
| Storage buckets | 4, all private, each with a distinct required capability |
| Authentication | bearer tokens; bad credentials → 401; rate limit 10/min |
| RBAC | 7 roles with enforced separation of duties |
| Secrets in bundle | none |
| Secrets committed | none; `.env` and `ADMIN_PASSWORD.txt` gitignored |
| Dependency advisories | 53 resolved |
| Remaining advisories | `pytest` (dev-only, never shipped) |

### RLS verification

Enabled on 53 tables. `alembic_version` is excluded deliberately: it holds one
revision string, no agricultural or personal data, and is written by the
migration tool using the owning role. Enabling RLS on it protects nothing and
risks confusing a future upgrade.

Verified safe **before** acting: the application connects as `postgres`, which
owns the tables and has `rolbypassrls = true` — checked against the live
database, not assumed. Backend reads were re-tested immediately afterwards and
are unaffected. Supabase serves every table through PostgREST using the
project's publishable anon key, which is designed to be embedded in clients, so
RLS was the only barrier. No client of ours used that key, so this was a
missing control rather than an active breach — worse to leave than to find.

## 8. Android

| Item | Value |
|---|---|
| **APK** | `S:\Agri-Guide\growguide-android\android\app\build\outputs\apk\release\app-release.apk` |
| Size | 76.3 MB |
| Built | 21 Dec 2026, 09:16 |
| Signing | release config, `validateSigningRelease` passed |
| Integration present | `mobile/ask` ×1, `graph/entities` ×2, `knowledge server` ×4 inside `assets/index.android.bundle` |
| Lint | 0 errors |
| **Device testing** | **NOT TESTED** — `adb devices` listed none |

Note: an older `app-release.apk` dated 16 Dec existed and did **not** contain
the integration. The artefact above is the rebuilt one.

### Installing and testing it yourself

1. Copy the APK to the phone, or `adb install -r <path>`.
2. Allow installation from unknown sources if prompted.
3. Open **Settings** in the app → knowledge server address →
   `https://growguide-api-9fii.onrender.com`
4. **Ask** a question. Expect *"No answer"* today — nothing is authorised yet,
   and that is the correct response, not a fault.
5. **Knowledge** → install a package. None exists until one is published.
6. Turn on aeroplane mode and search the installed knowledge.
7. Reconnect and re-check the catalogue.

Steps 4–7 cannot produce meaningful content until a source is authorised.

## 9. Agricultural source authorization — **the pilot blocker**

| Source | Status |
|---|---|
| GBIF Backbone Taxonomy | **Authorised** — CC0 1.0, already integrated, 128 species imported with provenance |
| TNAU Agritech | **Discovery only.** No download, extraction, retention, transformation or redistribution until written permission is recorded. Enforced in code and respected throughout testing. |
| Everything else | **None authorised** |

Candidate categories worth pursuing, each needing a human to read the actual
terms before anything is registered:

- State agricultural university extension services (written permission).
- Government open-data portals publishing under an explicit open licence.
- ICAR institute publications where the licence is stated.
- FAO and CGIAR material, much of which is openly licensed.

**I have not verified any of those licences.** Asserting a licence I have not
read would be exactly the failure this platform exists to prevent. For each
candidate, a person must confirm: owner, licence or written authorisation,
permission to ingest, to process, to redistribute derived material, attribution
requirements, geographic coverage and language coverage. Public accessibility is
not permission.

What is ready for the moment permission arrives: the connectors, the permission
workflow with its five distinct capability grants, the ingestion pipeline, and
an end-to-end test proving the whole path on synthetic data.

## 10. AI status

| Where | Behaviour |
|---|---|
| Developer machine with Ollama | **Generates** answers over cited passages. Measured: English 28 s, Tamil 3.3 s on llama3.2 (3.2B). |
| **Production** | **Quotes** passages with citations. Never generates. |

Ollama listens on `localhost:11434` and a cloud service cannot reach a laptop.
This is a design decision, not a defect — but it must never be described as
"AI answers in production". The AI Configuration screen states it outright.

Never, in either environment: an answer without retrieved source passages
behind it.

## 11. Free infrastructure

Nothing paid was introduced. Render free sleeps after ~15 minutes idle (~50 s
cold start) and has no background worker, so queued work runs in bounded drains
while the service is awake. Durability is guaranteed; timeliness is not.
Supabase free pauses after prolonged inactivity. Ollama is local only.

## 12. Rollback

| Change | Undo |
|---|---|
| The merge | `git revert -m 1 195b254` |
| RLS | `alembic downgrade b4800af4a58c` — one statement per table, no data touched |
| Dependency pins | `git revert` the commit; prior pins are in history |
| Dockerfile / entrypoint | `git revert`; the old `CMD` is one line |
| A published package | `POST /packages/{key}/unpublish` or `/rollback`; the artefact is retained either way |

## 13. Known limitations

1. **No authorised agricultural content.** The pilot blocker.
2. **No generation in production.** Extractive answers only.
3. **No always-on worker.** Bounded drains while awake.
4. **Device testing not done.**
5. **No translation pipeline.** Language Management is a coverage report.
6. **Render sleeps.** First request after idle takes ~50 s.
7. **The extraction stack is not truly optional** despite its filename;
   `office.py` and `pdf.py` import at module level. Both the image and CI
   install it. Making it genuinely optional means moving those imports into
   their functions, as `ocr.py` already does — a worthwhile, separate change.

## 14. Operating GrowGuide — the short version

1. Sign in at <https://grow-guide-mauve.vercel.app/login>.
2. **Users and Roles** — create accounts with the narrowest role that fits. Keep
   two administrators.
3. **Data Sources** — register a source (collector role).
4. **Permissions** — record what you hold **in writing** (permission officer
   role). This is the step that gates everything else.
5. **Website Collector** → discovery audit.
6. **Documents** → ingest and process.
7. **Review Queue** → read the evidence, record decisions.
8. **Knowledge Graph** → check contradictions.
9. **Publishing** → build a package (publisher role). Read the exclusion report.
10. Install the APK, point it at the backend, download the package.
11. Aeroplane mode → confirm offline retrieval.

Full detail in `docs/GROWGUIDE_USER_MANUAL.md`.

## 15. What I would tell a stakeholder

The engineering is done and deployed, and it is built to refuse the specific
failure that makes agricultural software dangerous: confident, unsourced
advice. It quotes real documents with citations, it will not call a machine
extraction verified, and it will not touch a source without recorded
permission.

It also, today, has nothing to say — because no source has granted permission.
That is a correct state for a system with these guarantees, and it is the only
thing standing between here and a pilot. The next step is not more code. It is
one signed permission from one agricultural authority.

---

## 16. Post-launch fixes

### The dashboard could not reach the API at all

Reported as *"Cannot reach the Foundry API. Is the backend running on port
8000?"* on every login attempt.

Cause: the deployed bundle contained **no backend URL**. `VITE_API_BASE_URL`
was not set when the host built it, so the base string was empty and every
request went to the dashboard's own origin, which serves no API. The error text
then blamed port 8000 — advice that is only ever correct on a developer's
machine.

This was also a gap in my earlier verification. I had reported Vercel as
working on the strength of the login page returning 200 and the *backend*
sending CORS headers. Neither of those checks the one thing that mattered:
whether the browser bundle knows where the API is.

Fixed in three parts:

1. `resolveApiBase()` now tries an explicit `VITE_API_BASE_URL` first, falls
   back to an empty base on localhost so the Vite dev proxy still works, and
   otherwise uses the known production API. A single unset build variable can
   no longer produce a working-looking site that cannot talk to anything.
2. The network error names the URL it actually tried, and mentions the ~50 s
   free-tier cold start.
3. The login screen displays the resolved API base, because a dashboard
   pointed at the wrong API looks identical to one with a broken backend.

Verified against production, not inferred:

| Check | Result |
|---|---|
| Backend URL present in the live bundle | **yes** |
| Old "port 8000" message | **gone** |
| Login POST with the dashboard `Origin` | **401** for bad credentials, correct CORS headers |
| CORS preflight with `Authorization` | **200**, `Authorization` in `access-control-allow-headers` |
| Real login → `/auth/me` → `/overview` → `/users/roles` → `/graph/statistics` → `/ai/configuration` | **all 200** |

### Administrator account

A second administrator was created for the operator and verified by signing in
against production. The password was written to the gitignored
`ADMIN_PASSWORD.txt` and **never printed to a terminal or a transcript**: both
persist and get copied, and neither can be un-shared. Change it on first
sign-in and delete the file.

Two administrators now exist. Keep it that way — the platform refuses to
deactivate or demote the last remaining one.
