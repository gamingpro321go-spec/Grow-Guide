# Deployment

## The architecture, and why Vercel is only part of it

GrowGuide has three runtime pieces with different hosting needs:

| Piece | Host | Why |
|---|---|---|
| React + Vite dashboard | **Vercel** | A static SPA bundle. Vercel is a good fit. |
| FastAPI API + durable workers | **A container host** (Fly.io, Render, Railway) | Needs a long-lived process, outbound crawling, and workers that survive restarts. |
| PostgreSQL + private object storage | **Supabase** (`ap-south-1`) | Already provisioned and in use. |

> Vercel's Python runtime is serverless and request-scoped. It cannot run the
> ingestion workers, which must hold state across restarts, honour per-host
> crawl delays, and resume interrupted jobs. **Deploying only to Vercel gives
> you a dashboard that cannot ingest anything.** Treat the dashboard and the
> backend as two deployments.

```
Browser ──► Vercel (dashboard SPA)
                │  HTTPS + JWT
                ▼
          Container host ──► Supabase PostgreSQL
          FastAPI + worker ──► Supabase private storage
```

## 1. Supabase (already provisioned)

Project `eeygmntqxuhfynbjgann`, PostgreSQL 17.12, region `ap-south-1`. Four
**private** buckets: `source-documents`, `agricultural-images`,
`knowledge-packages`, `ai-models`.

Verify before each deployment:

```bash
PYTHONPATH="backend;." python -m app.cli check-cloud   # expect: all checks passed
```

Buckets must stay private. The Android app and the dashboard never talk to
PostgreSQL or storage directly — only to FastAPI.

## 2. Backend

Apply migrations first, from a machine that can reach Supabase:

```bash
PYTHONPATH="backend;." python -m alembic upgrade head
```

Then run two processes against the same image:

```bash
# API
uvicorn app.main:app --host 0.0.0.0 --port 8000

# Worker (separate process; do not run inline in production)
celery -A app.workers.celery_app.celery_app worker --loglevel=info -Q foundry
```

Set `JOBS_RUN_INLINE=false` in production so the API never performs crawls on a
request thread.

Health endpoints for the platform's probes:

| Path | Use |
|---|---|
| `/health` | liveness — process is up |
| `/health/ready` | readiness — database and storage reachable |
| `/api/v1/health/detailed` | diagnostics (authenticated) |

A container host is required because the worker must survive restarts and
resume in-flight jobs.

## 3. Dashboard on Vercel

`vercel.json` at the repository root already configures this:

- build: `cd apps/dashboard && npm ci && npm run build`
- output: `apps/dashboard/dist`
- SPA rewrite so deep links resolve to `index.html`
- security headers (`nosniff`, `DENY`, `no-referrer`)

Steps:

1. Import the GitHub repository into Vercel.
2. Leave framework detection off — `vercel.json` drives the build.
3. Set `VITE_API_BASE_URL` to the backend's public URL.
4. Deploy.

Then add the Vercel domain to the backend's `CORS_ORIGINS`, or the dashboard
will load and every API call will fail.

### What must never reach the bundle

The dashboard holds exactly one credential: the signed-in user's own session
token. No Supabase key, database URL or provider API key belongs in a `VITE_*`
variable — anything prefixed `VITE_` is compiled into public JavaScript. CI
fails the build if a secret-shaped string appears in `dist/`.

## 4. Environment variables

Names only; values belong in the host's secret store.

### Backend (container host)

| Variable | Required | Notes |
|---|---|---|
| `DATABASE_URL` | yes | Supabase pooler connection string |
| `SECRET_KEY` | yes | JWT signing key; rotate per environment |
| `SUPABASE_URL` | yes | project URL |
| `SUPABASE_SECRET_KEY` | yes | server-side only, never shipped to a client |
| `STORAGE_BACKEND` | yes | `supabase` |
| `CORS_ORIGINS` | yes | must include the Vercel domain |
| `ENVIRONMENT` | yes | `production` |
| `JOBS_RUN_INLINE` | yes | `false` |
| `REDIS_URL` | if Celery | broker for the worker |
| `ANTHROPIC_API_KEY` | optional | AI extraction; absent = feature reports unavailable |
| `GOOGLE_API_KEY` | optional | alternative provider |
| `PACKAGE_SIGNING_PRIVATE_KEY_PATH` | optional | offline package signing |

In production the app refuses to start if `SECRET_KEY` is left at its
development default.

### Dashboard (Vercel)

| Variable | Required | Notes |
|---|---|---|
| `VITE_API_BASE_URL` | yes | public backend URL. **The only one.** |

## 5. Backups

`pg_dump` is not required. The platform ships a verified logical dump:

```bash
python -m app.cli backup  /path/to/dump-$(date +%F)
python -m app.cli verify-backup /path/to/dump-$(date +%F)   # expect: verified
```

Restore into an empty database migrated to the dump's recorded revision.
Restore refuses a non-empty target and a revision mismatch. Take a dump before
every migration.

## 6. Pre-production checklist

- [ ] `check-cloud` passes; all four buckets private
- [ ] `alembic upgrade head` applied; zero ORM drift
- [ ] A verified backup exists from *before* the deployment
- [ ] `SECRET_KEY` is a fresh production value
- [ ] `ENVIRONMENT=production`, `JOBS_RUN_INLINE=false`
- [ ] `CORS_ORIGINS` contains the Vercel domain and nothing wildcard
- [ ] Worker process running and reachable in monitoring
- [ ] `/health/ready` returns `ready`
- [ ] Dashboard bundle contains no secret-shaped string (CI enforces)
- [ ] No `.env`, keystore or `credentials/` tracked in git (CI enforces)
- [ ] Admin password set and known to an operator
- [ ] Source permissions reviewed — no source collecting beyond its grant

## 7. Android release

The release keystore lives at `credentials/` in the Android working copy and is
**deliberately excluded from git**. Losing it means never being able to update
the published app; leaking it lets someone sign as you. Keep it backed up
outside the repository and in EAS.

```bash
cd android
npx expo run:android          # development build
eas build --platform android  # release build
```

Expo Go does not support all required native modules; use a development build.
