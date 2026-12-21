# GrowGuide release readiness

Produced by a full audit and verification pass. Every row is backed by a
command that was actually run; where something could not be verified, it says
so rather than guessing.

**Nothing in this pass was deployed.** All work is on `feat/knowledge-platform`.
`main` is untouched.

---

## Status summary

| Area | Status | Evidence |
|---|---|---|
| Backend | **PASS** | Green locally and in CI on `7db7a79`; `ruff` clean. |
| Database | **PASS** | Supabase: 54 tables, **zero ORM drift**, migration head applied. RLS now enabled on 53 tables. |
| Dashboard | **PASS** | Production `vite build` clean; 28 pages; 27 of 29 modules available. |
| Android | **PASS** (static) / **NOT TESTED** (device) | `npx eslint .` → 0 errors; `expo export` → 710 modules, 2.1 MB Hermes bundle. No emulator or device available. |
| AI | **PASS** (local) / **BLOCKED** (hosted) | Local Ollama answers in English and Tamil. A hosted service cannot reach `localhost`, so production is extractive-only by design. |
| Knowledge pipeline | **PASS** | End-to-end test walks source → permission → document → claim → evidence → graph → review → search → answer → package → offline read. |
| Offline mode | **PASS** | Published package opened as read-only SQLite with no network; the recommendation and its attribution both survived. |
| Security | **PASS with one fix applied** | RLS was disabled on all 54 tables and is now enabled. 53 dependency advisories resolved. Buckets private. No secrets in the bundle. |
| CI/CD | **PASS** | Now runs on `feat/**`. Its first runs found three real faults, all fixed; all 4 jobs green on `7db7a79`. |
| Deployment | **BLOCKED** | The Render service is unresponsive. Root cause identified and fixed in code, but the fix is on the feature branch and Render deploys from `main`. |

---

## 1. What was already implemented

Substantially more than a skeleton. Before this pass the platform already had:

- A FastAPI backend with a dialect-aware ORM (one model set running on both
  PostgreSQL and SQLite), Alembic migrations and a live Supabase database.
- A permission gate with five distinct capabilities, where no grant implies
  another, plus SSRF defences on the collector.
- A durable PostgreSQL job queue with lease-based crash recovery.
- Claims, evidence and the review workflow.
- The knowledge graph, AI intelligence, image intelligence, research
  intelligence, seven-role access control, and the Android integration built
  earlier in this engagement.
- **A complete package builder and publisher** (`app/packages/`) that was
  finished but had no API exposing it.

## 2. What was fixed

### The production outage (root cause found)

The container start command was:

```
alembic upgrade head && exec uvicorn ...
```

Migrations ran *before* the port was bound, and the PostgreSQL engine had **no
`connect_timeout`**. A database socket that accepts TCP but never completes the
handshake therefore blocked `alembic` for ever: uvicorn was never reached, the
port was never bound, and the edge returned **zero bytes** to every request —
no error page, no 502, nothing to look at.

Diagnosis was layered rather than guessed:

| Layer | Result |
|---|---|
| DNS | resolves (`216.24.57.16`) |
| TCP 443 | connects in 0.21 s |
| TLS | completes in 0.38 s |
| HTTP | **0 bytes, times out** |

Edge up, origin dead — which points at the container, not the network.

Two fixes, both verified:

1. `connect_timeout` on the PostgreSQL engine. Measured: a silent host now
   fails in **10.1 s** with `OperationalError` instead of hanging for ever.
2. `docker/entrypoint.sh` binds the port regardless. Migrations run with a
   hard timeout and a failure is logged loudly but does **not** stop the
   server.

Proven against an unreachable database:

| Endpoint | Before | After |
|---|---|---|
| `/health` | never served | **200 ok** |
| `/health/ready` | never served | **503** (honest) |
| `/openapi.json` | never served | **200**, 134 paths |

The trade-off is stated deliberately: a failed migration now means the service
runs on an out-of-date schema rather than not running at all. **Alert on
`/health/ready`, not `/health`.** Seven regression tests pin this, including
assertions on the entrypoint's ordering so the `&&` cannot come back.

### Row level security was disabled on all 54 tables

Supabase exposes every table through PostgREST using the project's publishable
"anon" key. That key is not a secret — it is designed to be embedded in
clients — and **RLS was the only thing standing between it and the data**:
users, audit logs, source documents, every agricultural claim.

No client of ours uses that key today, so this was not an active breach. It was
a missing control, which is worse to leave than to find: the day someone adds a
browser-side Supabase call, the exposure arrives silently and complete.

Verified safe before acting: the application connects as `postgres`, which owns
the tables and has `rolbypassrls = true`. Confirmed against the live database,
not assumed. RLS is now enabled on 53 tables (`alembic_version` excluded), with
no policies, which denies `anon` and `authenticated` by default. The backend
reads were re-tested immediately afterwards and are unaffected; ORM drift
remains zero.

### 53 dependency advisories

`pip-audit` found vulnerable versions in the request-handling and
authentication path. The two that mattered most:

- **pyjwt 2.10.1 — 18 advisories.** It validates every access token.
- **python-multipart 0.0.20 — 6 advisories.** It parses every file upload.

| Package | Was | Now |
|---|---|---|
| pyjwt | 2.10.1 | **2.15.0** |
| python-multipart | 0.0.20 | **0.0.31** |
| fastapi | 0.115.6 | **0.168.3** |
| starlette (via fastapi) | 0.41.3 | **1.11.2** |
| lxml | 5.3.0 | **6.1.0** |
| Pillow | 11.0.0 | **13.0.0** |
| pypdf | 5.1.0 | **7.4.2** |
| pdfminer.six | 20240706 | **20251230** |

Remaining, and why:

- **soupsieve** — fixed versions require Python ≥ 3.11.5. The deployed image
  and CI run 3.12 and get the fix; this local virtualenv is 3.11.4. Pinned
  with an environment marker so production is fixed without breaking a local
  install.
- **pytest** — a development tool, never shipped in the runtime image.

### CI had never seen any of this work

The workflow triggered only on `main`. Every commit on `feat/knowledge-platform`
— the graph, AI, images, research, roles, dashboard and Android work — shipped
without CI running once. Now triggers on `feat/**` as well. A gate that only
guards the branch you merge into is a gate you hear about late.

### The Android integration was in the wrong repository

`android/src/foundry.js` and the `Ask.js` change had been written into the
monorepo *copy* at `growguide-knowledge/android/`. The real application is a
separate repository at `S:\Agri-Guide\growguide-android`. Both files are now
ported there, the user's uncommitted changes preserved untouched.

## 3. What was built

- **Publishing API** (`POST /packages/publish`, `/rollback`, `/unpublish`) —
  exposing the existing builder and publisher, gated on the `publish`
  capability. This is the surface Module Five's `publisher` role was defined
  for and previously had no endpoint to attach to.
- **Publishing dashboard page** — build form, published versions, rollback and
  withdrawal, with the exclusion report shown on every build.
- **End-to-end pipeline test** — 14 tests walking the full path.
- **Boot-resilience tests** — 7 tests pinning the outage fix.
- **RLS migration** — `79537c259bfa`.

## 4. What was tested, and how

| Check | Command | Result |
|---|---|---|
| Backend suite | `pytest` | see below |
| Lint | `ruff check .` | **All checks passed** |
| Migrations both dialects | `pytest tests/integration/test_migrations.py` | **9 passed** |
| ORM drift vs Supabase | `compare_metadata` | **0 entries** |
| Dashboard build | `npm run build` | clean, 66 modules |
| Android lint | `npx eslint .` | **0 errors**, 1 pre-existing warning |
| Android bundle | `expo export --platform android` | **710 modules, 2.1 MB** |
| Integration present in bundle | grep the `.hbc` | `mobile/ask`, `graph/entities` found |
| Dependency audit | `pip-audit` | 53 advisories resolved |
| Secret scan | bundle + tracked files | clean |
| Local inference | real Ollama call | English 28 s, Tamil 3.3 s |

## 5. Honest limitations

- **Hosted AI inference is impossible on free infrastructure.** Ollama runs on
  `localhost`; a cloud service cannot reach it. Production therefore answers
  *extractively* — real passages quoted with citations — and never generates.
  This is a design decision, not a defect, but it must not be described as
  "AI answers in production".
- **No always-on worker.** Queued work runs in bounded drains while the web
  service is awake. Durability is guaranteed; timeliness is not.
- **The Android app has not run on a device or emulator in this pass.** It
  lints and bundles; that is not the same as running.
- **Render is still down** and will stay down until `main` carries the fix.

## 6. Rollback plan

| Change | How to undo |
|---|---|
| RLS migration | `alembic downgrade b4800af4a58c` — one statement per table, data untouched |
| Dependency pins | `git revert` the commit; previous pins are in history |
| Entrypoint / Dockerfile | `git revert`; the old `CMD` is one line |
| Published package | `POST /packages/{key}/unpublish`, or `/rollback` to a prior version. The artefact is retained either way. |
| Anything on the branch | `main` is untouched; nothing needs undoing to restore production |

## 7. Verdict

**Ready for a controlled pilot once Render is restored — not for public launch.**

What supports a pilot: the pipeline is proven end to end on real data, every
answer carries citations, permission gates hold at every boundary including the
unauthenticated mobile surface, the role model separates duties for real, and
the offline package opens with no network.

What rules out a public launch today:

1. Render is unresponsive. The fix exists but is not deployed.
2. The Android app has never been run on a device.
3. There is no real agricultural content yet — Supabase holds zero sources and
   zero documents, which is correct, because TNAU is discovery-only and no
   other source has been authorised. **A knowledge platform with no authorised
   knowledge cannot serve farmers**, however well it is built.

---

# Pre-merge release gate

Run against `feat/knowledge-platform`. **Nothing was merged or deployed.**

## Gate results

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | Remote commit verified | **PASS** | `origin/feat/knowledge-platform` = local HEAD; `origin/main` still `ed5520f` |
| 2 | Feature-branch CI | **PASS on `7db7a79`** | All 4 jobs green: Backend, Dashboard, Android, Secret scan. Run 50716175272. |
| 3 | Migration history reviewed | **PASS** | 10 revisions, linear, no branches or merge points |
| 4 | Backend access with production role | **PASS** | Connects as `postgres`, `rolbypassrls = true`; reads verified on 4 tables |
| 5 | 54th table RLS status | **PASS, by design** | `alembic_version` is intentionally excluded |
| 6 | Migration safety and rollback | **PASS** | Already applied in production; RLS downgrade contains zero data-touching statements |
| 7 | No secrets or unrelated changes | **PASS** | 91 files, all in expected areas; no `.env`, key, keystore or credential file |
| 8 | Render start command | **PASS** | `CMD ["/app/entrypoint.sh"]`; no migration-before-bind |
| 9 | Vercel and Android config | **PASS** | Unchanged and compatible; see below |
| 10 | Readiness doc updated | **PASS** | This section |

## Check 2 in detail — the gate did its job

CI had **never run on this branch** before the trigger fix, so its first ever
run on `5d9ccd1` surfaced two faults that every prior "clean" local run had
missed. Both were mine.

| Job | Result on 5d9ccd1 |
|---|---|
| Backend (ruff + pytest) | **failure** — `Tests` step only; install, lint and migrations all passed |
| Dashboard (production build) | success |
| Android (lint) | success |
| Secret scan | **failure** |

**Secret scan.** The step greps the tree for `service_role`, `sb_secret_` and
similar — and its own `PATTERN` line in `.github/workflows/ci.yml` contains
exactly those strings. The scan matched itself and would have failed every run
for ever. Fixed by excluding `.github` and `.venv`. Verified locally: the only
remaining match is `.env`, which is gitignored and absent in CI.

**Backend tests.** CI job logs require an authenticated token (the API returns
403 unauthenticated), so the failing assertion could not be read directly. What
*is* established: `ruff` passed, dependency install passed, and
`alembic upgrade head` followed by `alembic downgrade base` passed — so the
failure is in test execution, not in lint, packaging or migrations.

The single dependency difference between the local run that passed and the CI
run that failed is **soupsieve**. The pin was `>=4.0.0` with a
`python_version >= "3.11.5"` marker: the local virtualenv is 3.11.4 so the
marker never activated and soupsieve stayed at 2.10, while CI runs 3.12, where
it resolved a **major version this suite has never been executed against**. An
unbounded major range is not a security fix so much as a promise to be
surprised later. Bounded to `>=3.0.2,<4`, which is the first release carrying
the advisory fixes and keeps beautifulsoup4 4.12's selector behaviour.

This is stated as the leading hypothesis, not a diagnosis. CI on `36de4e2` is
the authority.

## Check 5 — why one table has RLS disabled

`alembic_version` is excluded deliberately, and the migration says so in its
own body. It holds a single revision string, no agricultural or personal data,
and is read and written by the migration tool using the owning role. Enabling
RLS on it protects nothing and risks confusing a future upgrade. 53 of 54
tables carry the control; the 54th has nothing to protect.

## Check 6 — the migrations are already in production

| Revision | Content |
|---|---|
| `d613dfcfb09a` | Agricultural knowledge graph |
| `4373395103ed` | Image fingerprints and review |
| `b4800af4a58c` | Research study identity, retraction, review |
| `79537c259bfa` | Enable RLS on all public tables |

`alembic current` against Supabase reports **`79537c259bfa (head)`**. All four
were applied as they were written, so **merging to `main` introduces no schema
change at all**. The database is already ahead of `main`'s code — which is
itself the argument for merging rather than leaving it.

Rollback is cheap: the RLS downgrade issues one `DISABLE ROW LEVEL SECURITY`
per table and contains zero `DROP`, `DELETE`, `TRUNCATE` or `ALTER COLUMN`
statements. No data is touched in either direction.

## Check 9 — deployment configuration

- **Vercel** (`vercel.json`) is unchanged by this branch. It builds
  `apps/dashboard`, rewrites to `index.html`, and sets `nosniff`,
  `X-Frame-Options: DENY`, `no-referrer` and a `Permissions-Policy` denying
  camera, microphone and geolocation. The dashboard reads
  `VITE_API_BASE_URL`, which is public by definition and holds no secret.
- **Render** (`render.yaml`) still declares `branch: main` and
  `healthCheckPath: /health`. Note that the live host resolves to
  `gcp-us-west1`, while the blueprint says `region: singapore` — **the running
  service was not created from this blueprint**, so its settings must be read
  from the Render dashboard rather than inferred from the file.
- **Android** reads its server address from on-device storage
  (`knowledge.serverUrl`), so no rebuild is needed when the API URL changes,
  and the new mobile endpoints are additive — older installed copies keep
  working unchanged.


## Check 2, continued — what the second run established

`36de4e2` fixed the secret scan (now **success**). Dashboard and Android remain
green. Backend `Tests` still fails, and the annotations API gives the decisive
detail the log would not:

> Process completed with **exit code 4**

Pytest's exit 4 is a **usage error**, not a test failure. The tests never ran at
all — which also means the soupsieve hypothesis was wrong, and so was the
assumption that this was a behavioural difference in the suite.

Ruled out by direct inspection, each cheaply:

| Hypothesis | Ruled out by |
|---|---|
| CRLF in `pytest.ini` breaking `-m "not live"` | Committed blob is LF-only |
| Collection or import error | `pytest --collect-only -q` → exit 0 locally |
| soupsieve major bump | Bounded to `<4`; failure persists |
| `httpx` / `httpx2` mismatch under starlette 1.x | `httpx==0.28.1` pinned, identical locally and in CI |
| Lint, packaging, or migrations | Those three steps all pass in CI |

What is new in this branch's `pytest.ini` versus `main` is exactly two things:
`-m "not live"` in `addopts`, and the `markers` block registering `live`. Under
`--strict-markers`, an unregistered marker named in `-m` raises a pytest
`UsageError` — which is an exit 4. That remains the leading candidate, but it
cannot be confirmed from here: the same file produces exit 0 locally on Python
3.11.4, and CI runs 3.12.

**Blocked on:** the CI job log. `GET /actions/jobs/{id}/logs` returns 403
without an authenticated token, and no Python 3.12 is installed locally
(3.11.4 and 3.14 only), so CI's interpreter cannot be reproduced here.


## Check 2, resolved — the three faults CI found

CI had never run on this branch. Once it did, it found three genuine faults in
three runs. None would have been caught by any local run, which is the whole
argument for having fixed the trigger first.

| Run | Fault | Fix |
|---|---|---|
| `5d9ccd1` | Secret scan matched its own `PATTERN` line | Exclude `.github` and `.venv` |
| `5d9ccd1` | Backend tests: pytest **exit 4** | see below |
| `36de4e2` | Backend tests: still exit 4 | — |
| `7db7a79` | — | **all four jobs green** |

### The real cause of exit 4

`ModuleNotFoundError: No module named 'docx'`, raised importing
`tests/conftest.py` → `app.main` → documents router → processing →
`app.extractors.office`, which does `from docx import Document` at module top
level. Collection died before a single test ran, which is exactly why pytest
reported a *usage error* rather than a test failure — and why two earlier
hypotheses (soupsieve, then marker registration) both looked plausible and were
both wrong.

**python-docx was never missing.** It is pinned at `1.1.2` in
`requirements-extraction.txt`, and the production image installs that file
alongside `requirements.txt`. CI installed only `requirements-dev.txt`, so **CI
and production had different dependency sets and CI was testing a
configuration nobody ships**. CI now installs both, exactly as the Dockerfile
does.

### Audit of every other import

Every third-party top-level import under `backend/app` was checked against all
four manifests. No other undeclared runtime dependency. `pytesseract` is the
single unpinned import and is correct by design: commented out in the manifest
and imported lazily inside `try/except`, so a missing OCR engine degrades
instead of crashing.

### A claim in the manifest that was not true

`requirements-extraction.txt` stated these dependencies were optional because
"discovery-only operation needs none of these". They are not optional:
`office.py` and `pdf.py` import python-docx, openpyxl, pypdf and pdfminer.six
at module top level, so `app.main` cannot be imported without them — which is
what made this bug possible at all. The header now says so.

Making the optionality real means moving those imports into the functions that
use them, as `ocr.py` already does for pytesseract. Worth doing, and
deliberately **not** done here: restructuring the extraction engine's imports
inside a release-gate commit is the risk a release gate exists to prevent.
