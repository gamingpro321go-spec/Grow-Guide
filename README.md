# GrowGuide Foundry

Agricultural knowledge acquisition, processing, verification and distribution
platform. The Foundry builds the independently managed, scientifically
traceable knowledge database that powers the GrowGuide Android application.

This repository is **separate from** the `growguide-android` application and
does not modify it.

**Current state: Milestones 1 and 2 are implemented, tested and running.**
Content extraction (Milestone 3) onward is specified and scaffolded but not
yet built — see [Status](#status) for the exact line.

---

## The one rule that shapes everything

> Public accessibility is not permission to republish.
> robots.txt governs crawling, not copyright.

Every capability — metadata discovery, content extraction, derivative use,
redistribution, image download — must be granted **separately**, with a
recorded legal basis. None implies another. The permission gate
(`backend/app/collectors/permissions.py`) is the single place this is decided,
and no code path bypasses it.

With the TNAU portal registered today, the platform reports:

| Capability | State |
|---|---|
| `discover_metadata` | allowed (metadata-only audit, robots-respecting) |
| `extract_content` | **blocked** |
| `derivative_use` | **blocked** |
| `redistribute` | **blocked** |
| `download_images` | **blocked** (always needs a separate image-level grant) |

---

## Quick start

### Option A — local, no Docker (what this checkout is running)

Requires Python 3.11+ (3.12 is the target) and Node 20+.

```bash
cd growguide-knowledge

# 1. Backend environment
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt   # Windows
# source .venv/bin/activate && pip install -r requirements-dev.txt   # macOS/Linux

# 2. Configuration
cp .env.example .env
# Set SECRET_KEY. For a no-PostgreSQL start, set:
#   DATABASE_URL=sqlite:///./storage/foundry.db

# 3. Database
PYTHONPATH="backend;." .venv/Scripts/python -m alembic upgrade head

# 4. Administrator account
PYTHONPATH="backend;." .venv/Scripts/python -m app.cli create-admin \
    --email admin@growguide.local --password 'Foundry-Admin-2026!' --role admin

# 5. API
PYTHONPATH="backend;." .venv/Scripts/python -m uvicorn app.main:app --port 8000

# 6. Dashboard (second terminal)
cd apps/dashboard && npm install && npm run dev
```

Open <http://localhost:5173> and sign in. API docs: <http://localhost:8000/docs>.

> On macOS/Linux use `PYTHONPATH="backend:."` (colon separator).

Verify database and storage connectivity at any time:

```bash
PYTHONPATH="backend;." .venv/Scripts/python -m app.cli check-cloud
```

### Option A2 — local backend against Supabase cloud (ap-south-1)

The same checkout talks to the Supabase project by changing two variables.
Nothing in the application code changes.

```bash
# In .env:
#   DATABASE_URL=postgresql+psycopg://postgres.<ref>:<password>@aws-0-ap-south-1.pooler.supabase.com:5432/postgres
#   STORAGE_BACKEND=supabase
#   SUPABASE_URL=https://<ref>.supabase.co
#   SUPABASE_SECRET_KEY=<service-role key>

PYTHONPATH="backend;." .venv/Scripts/python -m app.cli check-cloud   # verify first
PYTHONPATH="backend;." .venv/Scripts/python -m alembic upgrade head  # then migrate
```

Use the **Session Pooler on port 5432**, not the transaction pooler on 6543.
See [docs/supabase.md](docs/supabase.md) for the full integration, including
why Supabase Auth and RLS are deliberately not used.

### Option B — Docker Compose (PostgreSQL + Redis + Celery)

```bash
cp .env.example .env            # set SECRET_KEY
docker compose up --build
docker compose exec api python -m app.cli init-db
docker compose exec api python -m app.cli create-admin \
    --email admin@example.org --password '<strong password>' --role admin
```

Dashboard on <http://localhost:5173>, API on <http://localhost:8000>.

---

## The Milestone 2 demonstration

Register the TNAU Agritech portal and run a discovery-only audit:

```bash
# Register the source. Permission starts at 'pending' -- everything is blocked.
python -m app.cli register-tnau

# Attempting discovery now is refused by the gate, and the refusal is audited:
python -m app.cli discover tnau-agritech-portal
#   BLOCKED: Status 'pending' does not grant 'discover_metadata'.

# Record a discovery grant WITH a basis.
python -m app.cli record-permission tnau-agritech-portal \
    --status discovery_allowed \
    --basis "Metadata-only audit honouring robots.txt and crawl-delay; stores URL metadata only, retains no content. Asserts no copyright permission." \
    --evidence-url "https://agritech.tnau.ac.in/robots.txt"

# Run the audit.
python -m app.cli discover tnau-agritech-portal \
    --reference GG-INGEST-TNAU-001 --depth 1 --max-urls 30
```

The same flow is available in the dashboard: **Website Collector** →
**Data Sources** → source page (record permission, start audit) →
**Ingestion Jobs** → job report → **inventory report**.

### Verified output from a real run against `agritech.tnau.ac.in`

```
Job GG-INGEST-TNAU-001 -> completed
  urls_discovered: 30      internal_urls: 30     external_urls: 0
  urls_with_metadata: 30   robots_disallowed: 0  documents_detected: 2
  sections: 26             errors: 0
  content_retained: False
robots.txt: HTTP 200, 17 user-agent groups (site-ripper bots disallowed),
            0 sitemaps declared
sitemaps:   sitemap.xml, sitemap_index.xml, sitemap-index.xml,
            sitemap.xml.gz -> all HTTP 404
sections:   agriculture, horticulture, forestry, fishery, animal_husbandry,
            crop_protection, crop_improvement, agricultural_engineering,
            seed_certification, org_farm, sericulture, ta (Tamil), ...
policy docs flagged for a human to read:
            /about_us/abt_us.html, /contact.html
documents retained: 0        image binaries retained: 0
```

The audit records **URL metadata only** — canonical URL, HTTP status, content
type, size, last-modified, title, detected language and a section
classification. Page bodies are parsed in memory for links and discarded.

---

## Repository layout

```
growguide-knowledge/
├─ apps/dashboard/           React + Vite + Tailwind administration dashboard
├─ backend/app/
│  ├─ api/v1/                auth, sources, ingestion, overview, packages
│  ├─ auth/                  password hashing, JWT, role-based access control
│  ├─ collectors/            urls, safety (SSRF), permissions, robots,
│  │                         sitemap, http_client, discovery
│  ├─ database/models/       40 tables across taxonomy, agronomy, plant health,
│  │                         animal, knowledge, review, publishing
│  ├─ services/              source registry, discovery jobs, audit log
│  ├─ workers/               Celery app and tasks
│  └─ cli.py                 operational CLI
├─ connectors/tnau/          TNAU portal connector (discovery only)
├─ configs/sources/          source registration templates
├─ migrations/               Alembic
├─ tests/                    unit · integration · security · ingestion
├─ docker/                   Dockerfiles and nginx config
├─ docs/                     architecture, permissions, API, decisions
└─ docker-compose.yml
```

---

## Tests

```bash
.venv/Scripts/python -m pytest                 # all 196
.venv/Scripts/python -m pytest tests/security   # SSRF, authz, rate limiting
```

**196 tests pass.** Coverage by area:

| Suite | Tests | What it proves |
|---|---|---|
| `tests/unit/test_urls.py` | 44 | URL canonicalisation, domain reasoning, scope, section classification |
| `tests/unit/test_permission_gate.py` | 24 | no permission implies another; expiry; evidence requirement |
| `tests/unit/test_robots_and_sitemap.py` | 21 | robots rules, wildcards, sitemap/index/gzip, XXE rejection |
| `tests/security/test_ssrf.py` | 27 | private IPs, DNS rebinding, IPv6-mapped, redirect re-validation |
| `tests/security/test_api_hardening.py` | 24 | rate limiting, password policy, input validation, authz |
| `tests/integration/test_api_sources.py` | 22 | auth, RBAC, registry, permission ledger |
| `tests/integration/test_api_discovery.py` | 15 | full TNAU flow, inventory, no-retention guarantee |
| `tests/integration/test_migrations.py` | 6 | Alembic matches the ORM; provenance columns exist |
| `tests/ingestion/test_discovery.py` | 13 | discovery against a fully mocked portal |

Network tests use `respx`, so the suite is deterministic and makes no real
outbound requests.

---

## Status

### Done and verified

**Milestone 1 — foundation**
- Monorepo, environment-driven configuration, no secrets in source control.
- 40-table PostgreSQL schema with Alembic migrations; dialect-aware types so
  the same models run on SQLite for local development.
- Stable UUID primary keys everywhere; a scientific name is never a key.
- Source registry with an append-only permission ledger.
- JWT authentication, bcrypt password hashing, four-role RBAC.
- Append-only audit log of every administrative action.
- Dashboard shell with all 24 navigation areas.

**Milestone 2 — discovery-only auditing**
- robots.txt fetch and parsing (groups, wildcards, `$`, crawl-delay).
- Sitemap discovery: declared, conventional, index, gzip and plain-text.
- URL canonicalisation, deduplication and SHA-256 identity.
- Scope enforcement: single page, selected section, domain discovery.
- Section classification and external-domain cataloguing (as candidates only).
- SSRF protection, domain allowlisting, per-hop redirect re-validation,
  size caps, MIME validation, politeness delay, rate limiting.
- Structured discovery report and a database-derived inventory report.
- Permission gate blocking collection, with the refusal audited.

### Not built yet (specified and scaffolded)

| Milestone | Work |
|---|---|
| 3 | Permission-gated HTML/PDF/table extraction, OCR (English + Tamil), image metadata |
| 4 | Claude/Gemini structuring, Pydantic validation, dedup, conflict detection, human review |
| 5 | SQLite/FTS5 packages, manifests, checksums, signatures |
| 6 | Android package sync, offline retrieval, rollback, integration tests |

The dashboard reports this honestly: `GET /api/v1/overview` returns a
per-module implementation state, and screens for unbuilt areas show their real
(zero) row counts and preconditions rather than sample data.

### Needs something external before it can work

| Capability | What is required |
|---|---|
| Content extraction from TNAU | A human must read the portal's disclaimer/terms (the audit located them) and record a legal basis. The integration is built; the permission is not granted. |
| AI structuring | `ANTHROPIC_API_KEY` / `GOOGLE_API_KEY` in the server environment. |
| Supabase cloud (database + storage) | `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY` and `STORAGE_BACKEND=supabase`. The adapter, bucket policies, health checks and tests are built; the credentials are supplied per deployment. |
| S3 / Cloudflare R2 storage | `S3_*` variables plus `pip install -r requirements-storage.txt`. Unused; Supabase Storage is the configured backend. |
| Package signing | A signing keypair at `PACKAGE_SIGNING_*_KEY_PATH`. |
| OCR | Tesseract with `tam` and `eng` packs (already in the backend image). |

No external service is claimed to be connected. Each integration exposes its
interface and reports whether it is configured via `GET /api/v1/settings`.

---

## Repository layout (monorepo)

```
backend/            FastAPI application, SQLAlchemy models, services
apps/dashboard/     React + Vite administration dashboard
android/            GrowGuide Expo app (com.suriya.growguide)
migrations/         Alembic
tests/              unit · integration · security · ingestion · packages · storage
docs/               architecture, permissions, API, deployment, operator runbook
.github/workflows/  CI (ruff, pytest, dashboard build, android lint, secret scan)
vercel.json         dashboard deployment configuration
```

The Android app is integrated here as a directory. Its original standalone
repository remains on disk with its own history, and the release keystore is
deliberately **not** in this repository — see
[docs/deployment.md](docs/deployment.md).

## Hosting

Vercel hosts the **dashboard only**. FastAPI and the ingestion workers need a
container host (Fly.io, Render, Railway) because the workers must survive
restarts and honour per-host crawl delays. Supabase provides PostgreSQL and
private object storage. Full details and the pre-production checklist are in
[docs/deployment.md](docs/deployment.md).

## Returning with source URLs

[docs/operator-runbook.md](docs/operator-runbook.md) is the step-by-step
procedure: register a source, paste or upload a URL list, record the
permission with its legal basis, preview exactly what would be collected, then
fetch, extract and review.

---

## Documentation

- [docs/architecture.md](docs/architecture.md) — components and data flow
- [docs/permissions.md](docs/permissions.md) — the permission model in full
- [docs/api.md](docs/api.md) — endpoint reference
- [docs/android-integration.md](docs/android-integration.md) — package distribution contract
- [docs/decisions.md](docs/decisions.md) — technical decisions and why
- [docs/operations.md](docs/operations.md) — running, migrating, troubleshooting
- [docs/supabase.md](docs/supabase.md) — Supabase database and storage integration

---

## Security notes

- Source documents, HTML, PDFs and model output are all treated as untrusted.
- Every outbound request passes the SSRF guard and the domain allowlist derived
  from registered sources; redirects are re-validated per hop.
- Sitemap XML is parsed with entity resolution and network access disabled.
- No API key, database credential or signing key is readable by the dashboard
  bundle or shippable in an APK; the Android app never touches PostgreSQL.
- All four Supabase storage buckets are private. Uploads and downloads are
  backend-only: a client gets either a short-lived signed URL for one object or
  bytes streamed through the authenticated API, never a storage credential. A
  bucket found public fails the health check.
- Every write of source-derived material re-evaluates the source permission
  ledger first, so object storage cannot become a side door around the gate.
- Authentication, paywalls and anti-bot protections are never bypassed.
