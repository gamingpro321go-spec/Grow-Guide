# GrowGuide user manual

Written for someone who has not seen the code. It explains what GrowGuide is,
how to run it, and — just as importantly — what it will refuse to do and why.

No password, key or connection string appears anywhere in this document. Where
one is needed, the manual names the variable and leaves the value to you.

---

## 1. What GrowGuide does

GrowGuide collects agricultural guidance from sources that have **given
permission**, checks it, and makes it available to farmers — including on a
phone with no signal.

The part that makes it unusual is what it refuses to do:

- It will not answer from a model's general knowledge. If nothing relevant has
  been collected, it says so. A plausible-sounding fertiliser rate with no
  source behind it is the most dangerous thing a system like this can produce.
- It will not treat a machine's output as verified. Every extraction is a
  *candidate* until a person records a decision.
- It will not resolve a contradiction for you. If two sources disagree under
  the same conditions, both are kept and flagged.
- It will not use a source it has no recorded permission for, however public
  that source is.

## 2. The three parts and how they talk

```
   ┌────────────────┐        ┌──────────────────┐        ┌──────────────┐
   │   Dashboard    │  HTTPS │     Foundry      │  SQL   │   Supabase   │
   │  (React/Vite)  │───────▶│    (FastAPI)     │───────▶│  PostgreSQL  │
   │  on Vercel     │        │   on Render      │        │  + Storage   │
   └────────────────┘        └────────┬─────────┘        └──────────────┘
                                      │ HTTPS (no credential)
                                      ▼
                             ┌──────────────────┐
                             │  Android app     │
                             │  (Expo / RN)     │
                             │  + SQLite offline│
                             └──────────────────┘
```

- **Foundry** is the backend. Everything privileged happens here.
- **Dashboard** is for staff: registering sources, reviewing knowledge,
  publishing. It holds nothing but the signed-in user's own session token.
- **Android** is for farmers. It never connects to Supabase and never carries
  an administrator credential. It reads published packages and a small set of
  deliberately public endpoints.

## 2a. Where the code lives

Two repositories, deliberately separate. The backend and dashboard ship
together because they are versioned together; the app ships on its own cadence
through an app store, so coupling it to a backend release would make every API
tweak an app release.

| Project | Repository | Branch |
|---|---|---|
| Foundry (backend + dashboard) | <https://github.com/gamingpro321go-spec/Grow-Guide> | `main` |
| Android app | <https://github.com/gamingpro321go-spec/Grow-Guide-App> | `master` |

Local checkouts:

| Project | Path |
|---|---|
| Foundry | `S:\Grow-Guide-Foundary\growguide-knowledge` |
| Android | `S:\Agri-Guide\growguide-android` |

The app talks to Foundry over the public `/api/v1/mobile/*` endpoints and holds
no credential, which is why the two can be released independently without
anything breaking.

## 3. Running Foundry locally

```bash
cd S:\Grow-Guide-Foundary\growguide-knowledge
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt -r requirements-extraction.txt -r requirements-dev.txt
```

Install **both** `requirements.txt` and `requirements-extraction.txt`. The
extraction stack is not optional despite its filename: `app/extractors/office.py`
imports `python-docx` at module level, so the application will not import
without it.

Then:

```bash
.venv\Scripts\python -m alembic upgrade head
.venv\Scripts\python -m uvicorn app.main:app --reload --port 8000
```

Open <http://127.0.0.1:8000/docs> for the interactive API.

## 4. Environment configuration

Create `.env` in the repository root. **Never commit it** — it is gitignored,
and a CI job fails the build if credential-shaped strings appear in the tree.

| Variable | What it is |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string (Supabase pooler) |
| `SECRET_KEY` | Signing key for access tokens. Long and random. |
| `SUPABASE_URL` | Your Supabase project URL |
| `SUPABASE_SECRET_KEY` | Supabase service key. Server-side only, never sent to a browser. |
| `ENVIRONMENT` | `development`, `test` or `production` |
| `STORAGE_BACKEND` | `local` or `supabase` |
| `CORS_ORIGINS` | JSON array, e.g. `["https://grow-guide-mauve.vercel.app"]` |
| `JOBS_RUN_INLINE` | `true` when there is no separate worker |
| `OLLAMA_BASE_URL` | Default `http://localhost:11434` |
| `OLLAMA_MODEL` | Default `llama3.2` |
| `DATABASE_CONNECT_TIMEOUT_SECONDS` | Default `10`. Do not remove this. |

`.env.example` lists them with blank values.

### Running the dashboard locally

```bash
cd apps\dashboard
npm ci
npm run dev
```

It proxies `/api` to port 8000, so no extra configuration is needed. In
production it needs `VITE_API_BASE_URL` pointing at the backend. That value is
public by definition — **never put a secret in a `VITE_*` variable**, because
everything prefixed that way is compiled into the browser bundle.

## 5. Signing in

Open the dashboard and go to `/login`:

- Local: <http://localhost:5173/login>
- Production: <https://grow-guide-mauve.vercel.app/login>

Sign in with an administrator email and password. If no administrator exists
yet, create the first one with the project's admin bootstrap and **set the
password yourself**; it is never generated into a file that gets committed.

Forgotten administrator password? Reset it from the Users screen using another
administrator account. If there is only one administrator and its password is
lost, the password must be reset directly in the database — which is why the
platform refuses to deactivate or demote the last remaining administrator.

## 6. Users and roles

**Users and Roles** in the sidebar. Seven roles, separating *different kinds of
act* rather than levels of seniority:

| Role | Can do | Deliberately cannot |
|---|---|---|
| Administrator | accounts, roles, configuration, collection, review, publishing | **high-risk review** |
| Data collector | register sources, run collection | grant permission, approve, publish |
| Permission officer | record source permissions and their legal basis | **collect** |
| Reviewer | approve ordinary knowledge | publish, high-risk review |
| Subject-matter reviewer | ordinary **and** veterinary/agro-chemical approval | publish, administer |
| Publisher | release packages | **approve what it releases** |
| Viewer | read | everything else |

Two separations matter most:

- A **collector cannot record permission**. Whoever wants the data is not the
  person who decides it may be taken.
- An **administrator cannot approve veterinary or agro-chemical
  recommendations**. A system administrator is not a veterinary authority, and
  the one approval where a wrong answer injures an animal or a person is the one
  an administrator cannot grant themselves.

Promoting someone to subject-matter reviewer requires recording a professional
qualification first. Every role change needs a stated reason, which is audited.

## 7. Registering an agricultural source

**Data Sources → Add a source.** You need the collector role.

Fill in the name, base URL, organisation, category, region and languages. A new
source always starts at `pending`, which grants **nothing** — registering a
source confers no rights at all.

## 8. Recording permission

**Data Sources → the source → Permissions.** You need the permission officer
role (or administrator).

Choose the status that matches what you actually have in writing:

| Status | Permits |
|---|---|
| `pending` | nothing |
| `discovery_allowed` | listing URLs and metadata only |
| `extraction_allowed` | storing and processing the content internally |
| `derivative_use_allowed` | deriving new material from it |
| `redistribution_allowed` | putting it in a package on someone's phone |

**None of these implies another.** Each is a separate grant, and each needs a
recorded legal basis: a licence, a written permission, or a statutory
exception. "The website is public" is not permission.

> **TNAU Agritech is `discovery_allowed` only.** Until written permission is
> recorded, its content must not be downloaded, extracted, retained,
> transformed or redistributed. The platform enforces this, and you should not
> try to work around it.

## 9. Ingesting documents

1. **Website Collector** — run a discovery audit. This reads robots.txt, finds
   sitemaps and lists URLs. It retains no content.
2. **Data Sources → the source → Submit URLs** — paste URLs or a CSV.
3. **Register documents** — creates a document row per known URL.
4. **Documents → Ingest** — fetches, stores and extracts. **Refused with a 403
   unless the source records `extraction_allowed` with a legal basis.** The
   check runs before any network request.

## 10. Processing and reviewing knowledge

- **Documents** — status, extracted sections, OCR needs, failures.
- **Extracted Knowledge** — claims with their original wording and units.
  Claims with no evidence are highlighted, because an unsupported claim that
  looks like every other row is how unsourced advice reaches a package.
- **Review Queue** — a claim with its evidence, revisions and publication
  readiness together.

Values are stored exactly as the source wrote them. "120 kg/ha" stays
"120 kg/ha" — nothing is converted or rounded, because a rounded dose is a
wrong dose.

## 11. Approving claims

In the **Review Queue**, open a claim, read the evidence, and record a
decision. A claim is publishable only when **all** of these hold:

1. Active supporting evidence exists.
2. At least one piece is human-verified.
3. The claim itself is human-reviewed.
4. No open conflict.

A model's confidence score is recorded but **never** counts as verification.

## 12. The knowledge graph

**Knowledge Graph.** Crops, soils, nutrients, pests, diseases and treatments,
and the relationships between them.

- Every relationship cites the document or claim it came from. One without
  provenance is refused outright.
- Conditions matter: a nitrogen rate recorded for one region and season is
  shown with those conditions, and must not be applied outside them.
- **Contradictions** lists genuine conflicts — same subject, same relationship,
  same conditions, different values. Differing region or season is *not* a
  conflict; both are kept as separately scoped knowledge.
- Merging two entities never deletes one. The merged row keeps a pointer so old
  references still resolve.

The domain screens — Crop Database, Soil and Nutrients, Diseases and Pests,
Livestock, Fisheries, Forestry, Medicinal Plants — are filtered views of this
graph, not separate tables.

## 13. Publishing a package

**Publishing → Build a package.** You need the publisher role.

Give it a key (lowercase, stable across versions), a display name and a
version. The build:

1. Selects approved documents from sources with **recorded redistribution
   permission**.
2. Builds a SQLite file.
3. Validates it against its own checksum.
4. Stores it and marks the version published.

Every build reports what it **excluded** and why. An empty package is refused,
because an empty package installed on a phone looks exactly like a broken one.

**Withdrawing is not deleting.** A withdrawn version stays in storage for the
audit trail and simply stops being served. Rolling back does not rebuild
anything either — the earlier artefact is still there.

## 14. Using the Android app

Install the APK (see the launch report for its location), then open it.

**Settings → knowledge server address**: enter the backend URL, e.g.
`https://growguide-api-9fii.onrender.com`. No login or key is required — the
endpoints the app uses are deliberately public and serve only redistributable,
human-verified material.

## 15. Downloading offline knowledge

**Knowledge → Available packages.** Tap a package to install it. The app:

1. Downloads the file.
2. Verifies its SHA-256 **before** replacing anything.
3. Checks the schema version it declares.

A download that fails verification is discarded and the previous package stays
exactly where it was. A half-finished download on a dropped mobile connection
is the normal case, and installing one would leave a corrupt database with no
way back.

## 16. Asking questions and reading citations

Type a question in **Ask**. You will get one of three things, and the app
distinguishes them:

| Result | Meaning |
|---|---|
| **Generated from cited passages** | A model rephrased the sources. Each statement carries a `[1]` citation. |
| **Quoted from sources** | The passages are reproduced verbatim. No model was involved. |
| **No answer** | Nothing relevant was collected. **Nothing was invented.** |

"Quoted from sources" is the normal result in production, and it is a good
answer — a quoted extension recommendation with its source is more use than a
paraphrase.

Citations appear beneath the answer. Every answer also carries a notice that it
has not been verified by a reviewer and is not approved agricultural advice.

If you attach a photo while using the knowledge server, the app tells you the
photo was not used — the server has no image model, and silently dropping it
would be worse.

## 17. Monitoring jobs

**Job Queue** shows queued, running, failed and dead-lettered work, plus live
workers.

Read the blue panel at the top first: on free hosting there is **no background
worker**. Queued work runs only while the service is awake, in bounded drains
of a few jobs at a time. Nothing is lost — the queue is database rows — but
**no job is guaranteed to run within any particular time**.

- **Drain now** takes a bounded batch immediately.
- **Run recovery sweep** reclaims jobs whose worker died.

For continuous processing, run `python -m app.workers.runner` on any machine
that stays awake. It consumes the same queue and costs nothing.

## 18. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Dashboard shows "Cannot reach the Foundry API at ..." | The message now names the URL it tried. Check that URL is the backend. On free hosting the first request after idle takes ~50 s, so try once more. The login screen shows which API the bundle is pointed at. |
| `/health` returns 200 but `/health/ready` returns 503 | The API is up, the **database is not**. Check Supabase is awake and `DATABASE_URL` is correct. This is the endpoint to alert on. |
| Login returns 429 | Rate limit — 10 attempts a minute. Wait and retry. |
| Ingestion returns 403 | The source lacks `extraction_allowed` **with a recorded legal basis**. |
| Publishing returns 409 "empty package" | No approved document from a source with redistribution permission. |
| Answers always say "no answer" | Nothing collected yet, or no source has redistribution permission. |
| AI always says "Quoted from sources" | Expected in production: the server cannot reach a local model. |
| Jobs stay queued | No worker. Use **Drain now** or run the worker locally. |
| App says a package failed verification | The download was corrupt. Retry; the old package is untouched. |

## 19. Backups

```bash
.venv\Scripts\python -m app.services.backup create --output backups\
.venv\Scripts\python -m app.services.backup verify backups\<file>
```

Restore refuses a non-empty target and a migration-revision mismatch, so it
cannot silently overwrite a live database or load a dump into a schema that
does not match.

## 20. Deploying updates

1. Work on a branch, open a pull request.
2. CI must pass: backend tests, Ruff, dashboard build, Android lint, secret
   scan.
3. Merge to `main`.
4. Render and Vercel deploy from `main` automatically.
5. Check `/health`, then `/health/ready`.

Migrations run at container start with a **timeout**, and a failure is logged
without stopping the server, so a schema problem degrades the service instead
of making it vanish.

## 21. What works without internet

On the phone, once a package is installed:

- Searching the installed knowledge.
- Reading documents, sections, claims and species.
- Seeing attribution and provenance.

All of it is local SQLite. No network, no account.

## 22. What needs internet

- The dashboard, entirely.
- Listing and downloading packages.
- Asking a question through the knowledge server.
- Collection, ingestion and publishing.

## 23. What needs your computer and Ollama

**Answer generation.** Ollama runs on `localhost:11434`, and a cloud service
cannot reach your laptop. So:

| Where | Behaviour |
|---|---|
| Your machine, Ollama running | Generates answers over cited passages |
| Production | **Quotes** passages with citations. Never generates. |

Check **AI Configuration** — it states where inference actually runs. Local
generation took roughly 20–28 seconds per answer on a 3B model, which is fine
for review and too slow for an interactive request.

## 24. Free infrastructure limitations

| Service | Limitation |
|---|---|
| Render (free) | Sleeps after ~15 min idle; first request then takes ~50 s. No background worker. |
| Supabase (free) | Pauses after prolonged inactivity; storage and row quotas apply. |
| Vercel (free) | Fine for this dashboard. |
| Ollama | Local only. Not reachable from production. |
| GitHub Actions | Free-tier minutes cap. |

No paid tier is required, and nothing in the platform will quietly create a
billable resource.

## 25. Responsibilities

### Administrator

- Create accounts and assign the **narrowest** role that fits.
- Keep at least two administrators. The platform refuses to remove the last one.
- Never grant yourself subject-matter reviewer to clear your own backlog.
- Watch `/health/ready`, not `/health`.
- Take backups before migrations.
- Never weaken row level security or disable a test to make a feature work.

### Publisher

- Before each release, confirm every contributing source records
  `redistribution_allowed` **with a legal basis**.
- Read the exclusion report. A package much smaller than expected usually means
  a permission is missing, not that the content is absent.
- Keep attribution intact — it travels inside the package and must be shown
  wherever the content is displayed.
- Withdraw rather than delete when a licence position changes.
- Remember that publishing puts knowledge on a stranger's phone. It is the one
  irreversible-feeling act here, and the reason approving and releasing are
  separate roles.
