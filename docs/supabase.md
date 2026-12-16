# Supabase cloud integration

Production infrastructure for GrowGuide Foundry. Region **ap-south-1 (Mumbai)**.

This integration is additive: the FastAPI backend, React dashboard, SQLAlchemy
ORM, Alembic migrations and the existing JWT authentication are unchanged.
Supabase supplies two things — the PostgreSQL database and private object
storage — and both are selected by environment variable.

## What is used, and what is not

| Supabase feature | Used | Why |
|---|---|---|
| PostgreSQL (Session Pooler) | Yes | The canonical database. |
| Storage (4 private buckets) | Yes | Object storage behind a modular adapter. |
| Supabase Auth | **No** | The platform already has JWT + bcrypt + four-role RBAC with an append-only audit trail tied to `users.id`. Adding a second identity system would duplicate authentication and split the audit trail. |
| Row Level Security policies | **No** (see below) | The backend is the only database client and connects as a single service role. Access control is enforced in the API's RBAC layer and the permission ledger. |
| Realtime / Edge Functions | No | Nothing needs them. |

## Database

The app connects through the **Session Pooler** on port **5432**:

```
DATABASE_URL=postgresql+psycopg://postgres.<project-ref>:<password>@aws-<n>-ap-south-1.pooler.supabase.com:5432/postgres
```

Use the session pooler, not the transaction pooler on 6543. SQLAlchemy's
connection pool and Alembic's migration transactions both rely on session-level
state (prepared statements, advisory locks, `SET` persistence) that the
transaction pooler does not keep.

`psycopg` 3 is already a dependency; no new package is required.

SQLite remains fully supported for local development and the test suite. The
ORM layer is dialect-aware (`app/database/types.py` maps `GUID` to native
`uuid` on PostgreSQL and `CHAR(36)` elsewhere, and `JSONBType` to `jsonb` or
`json`), so the same models and the same migrations run on both.

### Running migrations against Supabase

```bash
# 1. Point DATABASE_URL at the session pooler in .env
# 2. Confirm what will be applied
PYTHONPATH="backend;." .venv/Scripts/python -m alembic current
PYTHONPATH="backend;." .venv/Scripts/python -m alembic history

# 3. Apply
PYTHONPATH="backend;." .venv/Scripts/python -m app.cli init-db
```

Both existing migrations are additive — `CREATE TABLE`, `ADD COLUMN`,
`CREATE INDEX`, and a backfill that only fills new columns. Neither drops a
table or a column, so applying them cannot lose data. Take a Supabase backup
first regardless.

## Storage

Four buckets, all **private**, provisioned once in the Supabase dashboard:

| Bucket | Holds | Write requires | Size cap |
|---|---|---|---|
| `source-documents` | Retained HTML/PDF source documents | `extract_content` on the owning source | 50 MB |
| `agricultural-images` | Image binaries | A separate **image-level** grant | 10 MB |
| `knowledge-packages` | Built, validated, signed packages | `redistribute` on every contributing source | 50 MB |
| `ai-models` | Model artefacts and prompt assets | Nothing (platform-owned); admin role only | 50 MB |

The size caps above mirror the limits configured on the real buckets. The code
never declares a ceiling LOOSER than the bucket's own: that would let an upload
pass local validation and then be refused by Supabase, turning a clear 413 into
an opaque upstream error. `GET /api/v1/health/storage` compares the declared
ceilings against the live values and reports any drift under
`info.size_limit_drift`.

**The application never creates a bucket.** A missing bucket is reported as a
configuration error by the health check. This is deliberate: automatic creation
is how a misspelled bucket name ends up sitting next to the real one.

### Architecture

```
API route (app/api/v1/storage.py)       authenticated, RBAC-checked
        |
StorageService (app/storage/service.py) re-evaluates the permission ledger
        |
StorageBackend (app/storage/base.py)    interface
        |
  +-----+------+
  |            |
Local       Supabase     filesystem for dev/tests | REST over httpx
```

Nothing above `StorageBackend` knows which backend is active, so switching is
an environment change:

```bash
STORAGE_BACKEND=local      # filesystem under ./storage (default)
STORAGE_BACKEND=supabase   # the cloud buckets
```

### Security model

- **Backend-only.** The secret key lives in `SUPABASE_SECRET_KEY`, is loaded
  into a `SecretStr`, and is sent only in the `Authorization` and `apikey`
  headers of server-to-server requests. It is never returned by an API
  endpoint, never logged, never placed in a URL, and never reaches the
  dashboard bundle or an Android build. A test asserts the dashboard source
  contains no reference to it.
- **Private buckets, signed URLs.** A client receives either a short-lived
  signed URL for a single object (default 300s, max 3600s) or the bytes
  streamed through the authenticated API with `Cache-Control: no-store`. No
  bucket is ever made public; a bucket found public **fails** the health check.
- **Least privilege per bucket.** Each bucket declares the permission
  capability required to write source-derived material into it, plus an exact
  allowed MIME set and a size ceiling, all enforced before any byte is sent.
- **Permission gate is not bypassable.** Every write of source material goes
  through `StorageService.put_source_object`, which calls the same
  `check_capability` the rest of the platform uses. A refusal is audited as
  `storage.blocked`. The permission-free path (`put_platform_object`) raises if
  pointed at a source-derived bucket.
- **Key safety.** Object keys are validated against traversal, absolute paths,
  backslashes, control characters and over-long names before reaching either
  backend; the local backend additionally re-checks the resolved path stays
  inside its bucket directory.

### Why no Row Level Security policies

Supabase RLS governs clients that connect to PostgreSQL directly with a user
JWT. In this architecture no such client exists: the browser talks only to the
FastAPI backend, which holds the single database credential. The equivalent
controls are:

- **Who may call what** — the existing four-role RBAC (`require_admin`,
  `require_reviewer`, `require_subject_matter_expert`, `require_any_user`).
- **What may be stored** — the source permission ledger, re-evaluated on every
  write.
- **Who did it** — the append-only audit trail.

If a direct-from-client path is ever introduced, RLS becomes necessary and the
service-role key must not be what the client holds.

## Verifying the integration

```bash
# Database + storage + configuration, in one command. Exits non-zero on failure.
PYTHONPATH="backend;." .venv/Scripts/python -m app.cli check-cloud
```

Or over HTTP:

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /health` | none | Liveness. Service, version, dialect. |
| `GET /health/ready` | none | Readiness. Terse `ok`/`unavailable` only — no hosts, buckets or credentials. |
| `GET /api/v1/health/database` | yes | Real `SELECT 1` round-trip, latency, redacted URL, whether the pooler is in use. |
| `GET /api/v1/health/storage` | yes | Bucket-by-bucket verification: exists, private, limits. |
| `GET /api/v1/health/detailed` | yes | All of the above plus the configuration report. |
| `GET /api/v1/config/check` | yes | Which environment variables are set. **Never returns a secret value.** |
| `GET /api/v1/storage/buckets` | yes | Declared bucket policies alongside their live state. |

## Storage API

| Endpoint | Auth | Purpose |
|---|---|---|
| `POST /api/v1/storage/sources/{id}/objects` | admin | Upload for a source. Permission-gated; 403 + audited if refused. |
| `GET /api/v1/storage/objects/{bucket}/{key}` | any user | Stream an object through the API. |
| `POST /api/v1/storage/objects/{bucket}/{key}/signed-url` | admin | Mint a short-lived single-object URL. |
| `GET /api/v1/storage/sources/{id}/objects` | any user | List one source's objects in one bucket. |

Keys are namespaced `sources/{source_id}/{kind}/{name}`, so one source's
material can be listed, audited or removed without touching another's.

## Provider quirks worth knowing

**Supabase reports a logical 404 as HTTP 400.** A missing object returns:

```json
{"statusCode":"404","error":"not_found","message":"Object not found","code":"NoSuchKey"}
```

with an HTTP status of **400**, and a missing bucket returns the same shape with
`code: "NoSuchBucket"`. Mapping on the HTTP status alone therefore turns every
missing object into a generic failure, which reaches API clients as a 502
instead of a 404. `SupabaseStorageBackend._error_code` reads the body for the
real status; only `statusCode` and `code` are used, and the provider's
free-text `message` is never echoed to a client, because it can carry internal
path context. Regression tests cover both shapes.

**The pooler host is region-and-instance specific.** This project's is
`aws-1-ap-south-1.pooler.supabase.com`, not the `aws-0-...` form that appears
in much of Supabase's documentation. Copy the exact URI from the dashboard.

## Operational notes

- **The Frankfurt project is untouched.** Nothing in this repository references
  it, and no command here can delete a Supabase project.
- **Firebase is untouched.** There is no Firebase reference in the codebase.
- **TNAU stays blocked.** TNAU holds `discovery_allowed` only, so
  `source-documents` rejects every TNAU upload. Tests assert this.
- Rotate `SUPABASE_SECRET_KEY` in the Supabase dashboard and update `.env`;
  nothing caches it beyond process lifetime except the storage client, which is
  rebuilt by `reset_storage_cache()` or a restart.
- The **publishable** key is not used by this backend. It exists for
  client-side Supabase SDKs, and this platform has none: the dashboard talks
  only to the FastAPI API, which holds the single storage credential.
- The test suite is hermetic. `tests/conftest.py` clears `SUPABASE_URL` and
  `SUPABASE_SECRET_KEY` and forces the local filesystem backend for every test,
  so a developer's real credentials cannot change how the suite behaves or let
  it write to the cloud project.
