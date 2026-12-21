# Completion progress

Persistent checkpoint. Updated after each milestone so a later session resumes
instead of rebuilding.

## Verified baseline (start of this session)

| Metric | Value |
|---|---|
| Branch / HEAD | `feat/knowledge-platform` / `ed5520f` |
| Remote | `gamingpro321go-spec/Grow-Guide` (verified, unchanged) |
| Backend tests | 952 passing, exit 0 |
| API routes | 95 |
| DB tables | 50, zero ORM drift |
| Migration head | `56d4db9c984a` (applied == head) |
| Dashboard pages | 19 |
| Ruff | clean |
| Backup | verified, 146 rows |

## Zero-cost dependency assessment

Run before building anything, per the financial constraint.

| Need | Free resource used | Limitation | Fallback when unavailable |
|---|---|---|---|
| Database | Existing Supabase PostgreSQL 17.12 | free tier; pauses when idle | app reports DB unreachable via `/health/ready` |
| Object storage | Existing Supabase buckets (private) | free tier quota | upload refused with a clear error |
| Graph | PostgreSQL relational tables | none — no graph DB introduced | n/a |
| Search | PostgreSQL full-text (`postgres_fts`) | no semantic vectors without an extension | lexical search, which is already live |
| **LLM** | **Ollama on localhost:11434** — `llama3.2:3.2B`, `phi3:3.8B`, `tinyllama:1B`, all already installed | **local only; NOT reachable from Render** | deterministic retrieval + evidence summary, never a fabricated answer |
| OCR | Tesseract (in the backend image) | engine present, binding optional | documents routed to human review, never silently emptied |
| Image processing | Pillow + imagehash (open source) | no pretrained classifier bundled | perceptual hashing, dedupe, metadata, human review |
| Jobs | PostgreSQL-backed queue | Render free web service **sleeps when idle** | jobs persist; bounded in-process consumer drains on request/startup |
| CI | GitHub Actions free quota | minutes cap | local `pytest` + `ruff` remain the gate |

**No paid dependency is introduced anywhere.** Nothing requires a purchased key.

## Module status

| # | Module | State |
|---|---|---|
| 0 | Baseline + backup | **done** |
| 1 | Knowledge graph | **done** |
| 2 | AI intelligence (local-first) | **done** |
| 3 | Image intelligence | **done** |
| 4 | Research intelligence | **done** |
| 5 | Admin / users / roles | **done** |
| 6 | Dashboard completion | **done** |
| 7 | Main-app integration | **done** |
| 8 | Free worker execution model | **done** |

## Log

- **Baseline verified**: all reported figures independently re-measured and
  confirmed; backup taken and verified before any change.
- **Ollama discovered running locally** with three installed models. This moves
  the AI module from "blocked on a paid key" to buildable, with the explicit
  caveat that the production host cannot reach it and must degrade to
  deterministic retrieval.

## Module One -- Agricultural knowledge graph (complete)

| Metric | Before | After |
|---|---|---|
| Backend tests | 952 | **1029** (exit 0) |
| API routes | 95 | **110** |
| DB tables | 50 | **54** |
| Migration head | `56d4db9c984a` | `d613dfcfb09a` (applied == head, zero drift) |
| Dashboard pages | 19 | **20** |

### What was built

- `backend/app/database/models/graph.py` -- `GraphEntity`, `GraphRelationship`,
  `GraphEvent`. Relational, inside the existing PostgreSQL database: no graph
  engine was introduced, so there is nothing new to pay for and the graph stays
  in the same transaction and the same backup as the knowledge it describes.
- `backend/app/knowledge/graph.py` -- normalisation, upsert/dedupe, merge,
  review, relationships with mandatory provenance, retirement, traversal,
  contradiction detection and statistics.
- `backend/app/api/v1/graph.py` -- 13 endpoints, reviewer-gated for writes.
- `apps/dashboard/src/pages/KnowledgeGraph.jsx` -- the explorer: search,
  entity detail, an SVG neighbourhood diagram, provenance table, merge, review,
  contradictions and composition breakdowns.
- `tests/knowledge/test_graph_service.py` (48) and
  `tests/integration/test_graph_api.py` (29).

### Decisions worth remembering

- **An edge is a claim about the world, so it is evidence-bearing.** A
  relationship without a claim, evidence record or source document is refused.
  `unattributed_relationships` is reported on the dashboard so a regression
  shows up instead of passing silently.
- **Contradictions are detected, never resolved.** Two edges conflict only when
  they share a subject, a relationship type *and* the same qualifiers. Differing
  region, season or growth stage means differently scoped knowledge and both are
  kept -- silently preferring one would be the most damaging thing this module
  could do to a farmer.
- **Nothing is deleted.** Merged entities keep their row with `merged_into_id`
  set so old references resolve; retired relationships keep their row and the
  reason.
- **Machine extraction is not verification.** An entity or edge created by `ai`,
  `rules` or `import` starts `machine_extracted`; only a recorded human decision
  reaches `human_reviewed`/`expert_verified`. Model confidence is stored but is
  diagnostic only.
- **No seeded data.** The explorer renders an honest empty state. Supabase
  currently holds zero sources and zero documents, which is correct while TNAU
  is discovery-only.

### Bugs this module's tests caught

1. **Tamil names were being destroyed.** `[^\w\s-]` looks like a reasonable
   punctuation strip, but `\w` does not match Tamil vowel signs (`Mc`) or the
   virama (`Mn`), so `நெல்` normalised to `ந ல`. Replaced with a Unicode
   category filter that drops only punctuation and symbols, keeping marks.
2. **Migration portability.** Autogenerate emitted `sa.text('now()')` four
   times, which is a syntax error on SQLite. Patched to `sa.func.now()`; the
   existing guard test covers it.
3. **A fragile condition filter** in entity search inspected rendered SQL
   strings to separate filters from the text match. Restructured so the alias
   pass reuses the real filter list.
4. **Doubled whitespace in display names.** `strip()` left `"Oryza  sativa"` as
   the stored label. Added `tidy_name` for the display form, separate from the
   dedupe key.

### Verification performed

- `pytest`: **1029 passed, exit 0**. `ruff check .`: clean.
- Migration `d613dfcfb09a` applied to live Supabase; 54 tables, **zero ORM
  drift**.
- Dashboard `vite build`: clean, 58 modules. Bundle scanned for secrets: the
  only match is the field name `supabase_secret_key_configured`, a boolean
  flag, not a value.
- **PostgreSQL compatibility smoke, executed inside a transaction and rolled
  back** so no data was fabricated: dedupe, Tamil alias round-trip, JSONB
  identifiers, two-hop traversal, contradiction detection, and the
  differently-scoped case all behaved as on SQLite. Verified afterwards that
  the live tables were still empty.

## Module Two -- AI intelligence, zero cost (complete)

| Metric | After Module One | After Module Two |
|---|---|---|
| Backend tests | 1029 | **1092** (+2 live, deselected by default) |
| API routes | 110 | **114** |
| Dashboard pages | 20 | **21** |
| Paid dependencies added | 0 | **0** |

### What was built

- `backend/app/ai/providers.py` -- provider abstraction over a locally hosted
  Ollama model, plus `UnavailableProvider`. A failed probe is reported as a
  *degraded state*, never an error, and is never cached (a model that has just
  come up is picked up immediately; a success is cached briefly).
- `backend/app/ai/retrieval.py` -- TF-IDF retrieval over stored document
  sections. No network, no model, no paid vector database. Permission is
  applied **before** scoring, so a discovery-only source cannot leak into an
  answer however relevant its text is.
- `backend/app/ai/answers.py` -- grounded QA with exactly three outcomes.
- `backend/app/ai/extraction.py` -- a deterministic vocabulary/quantity pass
  plus an optional model pass, both producing reviewable candidates.
- `backend/app/api/v1/ai.py` -- 4 endpoints.
- `apps/dashboard/src/pages/AiIntelligence.jsx` -- availability, ask,
  retrieval-only and document intelligence.
- 48 unit tests, 15 API tests, and 2 `live`-marked tests that run against the
  real local model (`pytest -m live`).

### Decisions worth remembering

- **Three outcomes, never four.** `grounded` (model rephrased cited passages),
  `extractive` (passages quoted verbatim because no model was reachable), or
  `no_answer`. There is no path where the model fills a gap from its own
  training -- generation is only reached when passages already exist.
- **No model is a supported state, not a fault.** Render cannot reach a
  developer's localhost, so production runs extractive. A quoted extension
  recommendation with a citation is more use to a farmer than a paraphrase.
- **An uncited answer is downgraded.** If the model returns prose with no `[n]`
  citation, it cannot be checked, so the passages are quoted instead.
- **Quantities are copied, never converted.** "120 kg/ha" stays "120 kg/ha".
- **Proposing and writing are separate.** Extraction returns candidates;
  writing is an explicit opt-in, and written rows land `machine_extracted`
  with the document as provenance.
- **Nothing can be billed.** With no key set, the hosted providers return an
  `UnavailableProvider` that never attempts a request. Pinned by a test.

### Bugs found by running the real model, not a mock

1. **The refusal check discarded good answers.** llama3.2 answered correctly
   with `[1]` citations and then added "Insufficient evidence for the exact
   calendar dates" -- and a plain substring test for the sentinel threw the
   whole answer away. Refusal now requires the model to have cited nothing, or
   the reply to be essentially nothing but the sentinel.
2. **The retrieval score floor was wrong.** An absolute cutoff silently dropped
   the correct long passage, because length normalisation makes a 40-word
   paragraph matching three terms score below a 15-word one matching four.
   Replaced with a relative floor (25% of the best passage) plus a
   minimum-matched-terms rule so a single incidental word is still rejected.
3. **`str.format` on a template containing JSON braces** raised
   `KeyError: '"subject"'` on every model-pass call.
4. **Fragile permission check.** `"extract_content" in granted_capabilities(...)`
   happens to work because `Capability` is a `str` enum. Verified empirically,
   then replaced with the explicit enum member so it does not depend on that.

### Measured behaviour

- Local `llama3.2` (3.2B, Q4_K_M): a grounded two-passage answer took **~20-23
  seconds**. Usable for operator review, too slow for an interactive farmer
  request, which is another reason the Android app consumes published packages
  rather than calling this live.
- Live checks confirmed the model copies `120 kg/ha` verbatim, cites `[1]`, and
  refuses a cotton question when only paddy passages are supplied.

## Module Three -- Image intelligence (complete)

| Metric | After Module Two | After Module Three |
|---|---|---|
| Backend tests | 1092 | **1154** |
| API routes | 114 | **123** |
| Dashboard pages | 21 | **22** |
| Migration head | `d613dfcfb09a` | `4373395103ed` (applied, zero drift) |
| New dependencies | -- | **none** |

### What was built

- `backend/app/images/hashing.py` -- difference hash and average hash on
  Pillow alone. `imagehash` would have pulled in numpy and scipy, neither of
  which is installed, so they are implemented directly: ~20 lines, no install
  on the deployment host, fully testable.
- `backend/app/images/service.py` -- registration, analysis, duplicate
  proposals, review, search, statistics.
- `backend/app/api/v1/images.py` -- 9 endpoints.
- `apps/dashboard/src/pages/ImageLibrary.jsx` -- library, duplicate candidates
  and a retention-permission panel.
- `ImageAsset` extended with the fingerprint, review and duplicate fields.
- 41 service/hashing tests, 21 API tests.

### Decisions worth remembering

- **Recording that an image exists is discovery; keeping the file is not.** A
  URL, caption and alt text are metadata about a page. The binary needs a
  separate image-level grant *with a recorded legal basis*, and even
  `redistribution_allowed` for the text does not carry it -- the copyright in a
  photograph is usually held by someone other than the site publishing it.
- **Fingerprinting is a measurement, not a copy.** `store_binary=false`
  records dimensions, format and hashes without retaining the file, so an
  image can be deduplicated without being kept.
- **No classifier is bundled.** Nothing is auto-labelled. A "92% confident
  this is blast" output from an unverified model is exactly what this platform
  exists to avoid.
- **Duplicates are proposed, never merged.** A confirmed duplicate keeps its
  row with `duplicate_of_id` set.
- **Thumbnails are not rendered from the source URL.** Doing so would make the
  operator's browser fetch the picture from the source site on every page
  view -- traffic that source never agreed to, from the very screen used to
  decide whether the material may be used at all.

### Bugs found while building this

1. **Featureless images poisoned deduplication.** Running real images through
   the hash showed a solid colour produces `0000000000000000`, so every blank
   placeholder, spacer and "image not available" tile would be proposed as a
   duplicate of every other one. Added a structure check; such rows fall back
   to exact `sha256` matching only.
2. **Two implementations of one permission decision.** The image service
   evaluated the permission status against its own `extra` flag, which was
   *weaker* than the storage gate: it ignored the recorded legal basis and the
   grant expiry, so it reported retention as permitted and was then refused at
   the point of writing. It now delegates to the same `check_capability` the
   storage layer uses, and the flag key matches the canonical
   `image_level_permission`.
3. **The migration ran on PostgreSQL and failed on SQLite.** Autogenerate
   emitted bare `create_foreign_key` and `alter_column`, which SQLite refuses.
   Rewritten with `batch_alter_table`; the existing migration guard test caught
   it.
4. **Route ordering.** `/images/duplicates/candidates` was declared after
   `/images/{image_id}`, so it would have been swallowed by the UUID path and
   returned 422. Reordered, with a test pinning it.
5. **NOT NULL columns with no server default** would have failed on any
   deployment whose `image_assets` table already held rows. Defaults added for
   the backfill, then dropped.

### Measured behaviour

- The same photograph resized to 65% and re-saved as JPEG quality 70 hashes to
  a Hamming distance of **0**; two different photographs differ by **28**. The
  threshold of 10 sits comfortably between them, and both figures come from
  real encode/resize round trips in the test suite, not assertion.

## Module Four -- Research intelligence (complete)

| Metric | After Module Three | After Module Four |
|---|---|---|
| Backend tests | 1154 | **1221** |
| API routes | 123 | **135** |
| Dashboard pages | 22 | **23** |
| Migration head | `4373395103ed` | `b4800af4a58c` (applied, zero drift) |

### What was built

- `backend/app/research/doi.py` -- DOI parsing, normalisation and extraction.
  Pure and offline. The display form keeps the registrant's capitalisation,
  the normalised form is the dedupe key -- the same split the graph makes
  between a display name and a normalised name.
- `backend/app/research/service.py` -- study registration with DOI-or-title
  identity, duplicate proposals, merging, review, retraction, citation into
  claims, and the research/guidance assessment.
- `backend/app/api/v1/research.py` -- 12 endpoints.
- `apps/dashboard/src/pages/Research.jsx` -- study library, detail with stated
  limitations shown prominently, retraction, duplicates, DOI checker.
- `ResearchStudy` extended with identity, review and retraction fields.
- 22 DOI tests, 25 service tests, 20 API tests.

### Decisions worth remembering

- **A research finding is not an extension recommendation.**
  `claim_support()` reports `may_present_as_extension_guidance`, which is
  false whenever a claim rests only on primary research, however good that
  research is. A single trial tested on one soil in one season is evidence,
  not guidance.
- **A retracted study is kept.** Deleting it would leave every claim that cited
  it still looking supported -- the opposite of what a retraction means. The
  retraction returns the affected claim ids so they can be re-reviewed, and it
  revokes guidance status.
- **A title match never overrides a differing DOI.** A preprint and its
  published version share a title; collapsing them would hide that one has
  been peer reviewed and the other has not. The pair is proposed for review
  instead.
- **Studies without a DOI are still deduplicated**, on a normalised title, so
  extension bulletins and departmental reports do not multiply.
- **`peer_reviewed` is tri-state.** NULL means unrecorded, which is not "no".
- **Stated limitations are stored verbatim and shown prominently.** A result
  stripped of its limitations is how a trial turns into bad advice.

### A real bug in the existing evidence module, found by this work

`attach_evidence` keyed evidence identity on `(claim, document, section)`. A
study citation leaves `document_id` and `section_id` NULL, so **citing a second
paper in support of the same claim was refused as a duplicate of the first** --
corroboration was impossible, and `claim_support` could never report a claim as
corroborated. The key now includes `research_study_id`, and a regression test
in `tests/integration/test_evidence_api.py` pins it.

Autogenerate also reproduced all three of the migration defects seen in Module
Three (SQLite-incompatible ALTERs, unnamed foreign keys, NOT NULL columns with
no backfill default), corrected the same way.

## Module Five -- Users, roles and administration (complete)

| Metric | After Module Four | After Module Five |
|---|---|---|
| Backend tests | 1221 | **1280** |
| API routes | 135 | **143** |
| Dashboard pages | 23 | **24** |
| Roles | 4 | **7** |
| Migration head | `b4800af4a58c` | unchanged -- no schema change needed |

### The seven roles

| Role | Holds | Deliberately does not hold |
|---|---|---|
| Administrator | administer, collect, record permission, review, publish | **high-risk review** |
| Data collector | collect | record permission, review, publish |
| Permission officer | record permission | **collect** |
| Reviewer | review | publish, high-risk review |
| Subject-matter reviewer | review, high-risk review | publish, administer |
| Publisher | publish | **review** |
| Viewer | -- | everything but reading |

### Decisions worth remembering

- **Roles separate kinds of act, not levels of seniority.** `ROLE_CAPABILITIES`
  is written out per role, never computed from a rank, for the same reason the
  source-permission grants are: a ladder invites the assumption that a higher
  role implies every lower one, and that assumption is exactly how a collector
  quietly acquires the ability to grant itself permission to collect.
- **A collector cannot record a permission, and a permission officer cannot
  collect.** Whoever wants the data is not the one deciding it may be taken.
  Enforced at the HTTP boundary and tested there, not just in the table.
- **An administrator does not hold high-risk review.** A system administrator
  is not a veterinary or agro-chemical authority, so the one approval where a
  wrong answer injures an animal or a person is the one an administrator
  cannot grant themselves. This is the single most important line in
  `app/auth/roles.py`.
- **A publisher cannot approve the knowledge it releases.** Approving content
  and releasing it are different acts.
- **No role holds every capability** -- pinned by a test, because if one did
  the separations would be decorative.
- **The dashboard renders the matrix the API enforces**, served from
  `/users/roles` rather than duplicated in the UI, so a screen cannot offer a
  control the backend refuses.
- **Refusals name the capability and the roles that hold it**, so an operator
  learns what to ask for instead of just being told no.

### Safety rules, each with a direct test

- A password never appears in a response, an audit payload, a log line or an
  error message. Resets record only that one happened, for whom and by whom --
  and a separate test confirms the reset genuinely changes the credential, so
  the privacy is not bought with a no-op.
- The last active administrator cannot be deactivated or demoted, because
  recovering from an empty admin set needs direct database access. The listing
  reports `active_admins` so the condition is visible before it bites.
- Every role and activation change carries a mandatory reason, recorded in the
  audit payload alongside the before and after values.
- Promotion to subject-matter reviewer requires a recorded professional
  qualification first. That role approves doses; the qualification is the
  evidence behind the approval.

### Rewiring, not relabelling

The new roles were given real effect rather than being added as decoration.
Source registration, URL intake, document registration, ingestion, reprocessing,
discovery runs and taxonomy import moved from `require_admin` to
`require_collector`; recording a permission moved to `require_permission_officer`.
`require_publisher` exists and is enforced by the capability table, but has no
endpoint yet -- publishing is still a planned module, and inventing an endpoint
to justify the role would have been worse than leaving it unattached.

No migration was needed: `users.role` is already `varchar(40)` with no check
constraint, verified against Supabase directly, and the longest new role name
fits. An empty autogenerated migration was deleted rather than committed.

## Module Six -- Dashboard completion

| Metric | After Module Five | After Module Six |
|---|---|---|
| Modules available | 15 of 29 | **25 of 29** |
| API routes | 143 | **146** |
| Dashboard pages | 24 | **28** |

### The decision that shaped this module

Seven domain screens were outstanding -- crops, soil and nutrients, diseases
and pests, livestock, fisheries, forestry, medicinal plants. The obvious move
was seven CRUD screens over the domain tables. That would have been wrong:
nothing populates those tables, so each screen would have shown nothing and
accepted nothing while looking like a working feature.

Instead they are **views onto the knowledge graph filtered by entity type**,
rendered by one shared `DomainExplorer`. The graph already has the entity
types, the relationships, the provenance and the review workflow, so these are
real screens on real data from the first row -- and a crop's pests, soils and
nutrients appear on one page rather than scattered across three tables that do
not reference each other.

### What was built

- `backend/app/api/v1/quality.py` -- gathers contradictions and duplicate
  candidates from every module, plus entity counts for the domain screens.
- `apps/dashboard/src/pages/DomainExplorer.jsx` -- one component, seven routes.
- `apps/dashboard/src/pages/QualityReview.jsx` -- one component, two routes
  (conflicts and duplicates).
- `apps/dashboard/src/pages/ExtractedKnowledge.jsx` -- claims with their
  original wording, evidence counts and review state.
- 15 tests.

### Decisions worth remembering

- **Gathering never resolves.** The aggregate views collect what each module
  detected and link out to where the decision is actually made. Picking a
  winner between two sourced agricultural claims is a judgement, not a
  computation. Two tests assert that calling the endpoints leaves every
  relationship active and every image unmerged.
- **The scoping rule holds through the aggregate.** Differently scoped
  knowledge does not appear as a conflict here either, and the featureless-image
  guard still applies, both pinned by tests.
- **A retracted study with citations appears on the conflicts screen** even
  though it is not a contradiction between two statements -- it needs the same
  decision. One with no citations does not, because there is nothing to decide.
- **Claims with no evidence are highlighted rather than buried.** An
  unsupported claim that looks like every other row is how unsourced advice
  reaches a package.

### What is still honestly not built

Four of the 29 modules remain unfinished, and the inventory says so. A test
asserts this directly, because marking them available to reach a round number
is the one failure the inventory exists to prevent.

| Module | State | Why |
|---|---|---|
| Publishing | planned | Package generation, signing and validation are not built. |
| Language management | planned | The translation model exists; no pipeline or API does. |
| AI configuration | in progress | Availability and model status are real; editing a model registry is not. |
| Knowledge packages | in progress | Packages and versions list from real rows and the Android client reads them, but generating one is part of publishing. |

## Module Eight -- Free-tier worker execution model (complete)

A free Render plan has no background worker, and the free web service sleeps
after about fifteen minutes of inactivity. There is therefore no process that
can be relied on to be awake. The module is mostly about saying so.

### What was built

- `backend/app/workers/inline.py` -- a **bounded drain**: up to 5 jobs, 25
  seconds, then stop. It reuses the same `Worker` the standalone runner uses,
  so a job behaves identically either way: same lease, same heartbeat, same
  recovery.
- `GET /jobs-queue/maintenance/execution-model` -- an honest description of
  what is and is not guaranteed, readable by any signed-in user.
- `POST /jobs-queue/maintenance/drain` -- an operator-triggered bounded drain.
- An opt-in startup drain (`JOBS_DRAIN_ON_STARTUP`, default off), wrapped so a
  failure can never stop the API coming up.
- The Job Queue page now states the execution model unconditionally, and has a
  "Drain now" button.
- 17 tests.

### What is claimed, and what is refused

Guaranteed: **durability, not timeliness.** The queue is PostgreSQL rows, so
nothing is lost across a restart or a sleep, and a job interrupted mid-run is
reclaimed when its lease lapses -- tested by forcing a lease to expire and
confirming the job returns as `RETRYING` with its backoff intact, rather than
sitting in `RUNNING` for ever.

Explicitly **not** guaranteed, and stated in the API response and on the
dashboard: that any job runs within a particular time, that the queue is ever
drained without someone asking, or that anything is scheduled.

**No background thread was added.** A thread inside a web process that sleeps
would show a healthy "running" worker on the dashboard while having been
unconscious for hours. A queue that is honestly idle is more useful than one
that lies about being alive. There is a test asserting that this reasoning is
what the API tells the operator.

The drain is bounded on both job count and wall clock, and the endpoint caps
`max_jobs` at 25, because a request handler that can be made to run an
unbounded queue is a request handler that times out.

## Module Seven -- Main-app integration (complete)

The Android app already installed offline SQLite packages. What it had no way
to reach was the platform's live knowledge, and a grower without a provider API
key got nothing at all -- `Ask` bounced them to Settings.

### What was built

- `POST /mobile/ask` -- grounded answers with citations, unauthenticated.
- `GET /mobile/graph/entities` and `/mobile/graph/entities/{id}/related` --
  verified graph browsing.
- `android/src/foundry.js` -- the client for all of it, holding no credential.
- `android/src/screens/Ask.js` -- when there is no provider key but a knowledge
  server is configured, the question goes there instead of bouncing to
  Settings. Citations render under the answer.

### The two gates that make an unauthenticated surface safe

1. **Redistribution, not extraction.** `extract_content` permits internal
   processing; sending that text to an app on someone's phone is
   redistribution and needs its own recorded grant. A new
   `redistributable_source_ids()` gate enforces this, and the first test in
   `test_mobile_intelligence.py` confirms that a source with
   `extraction_allowed` contributes **nothing** to a mobile answer. Conflating
   the two would have turned an internal permission into a public one by
   accident.
2. **Human-verified only.** Machine-extracted graph candidates are excluded
   entirely. A candidate awaiting review is not knowledge, and the phone has no
   way to show that distinction usefully.

Also enforced: a model is never consulted when nothing was retrieved (tested by
making the provider raise if called), relationship *conditions* are passed
through so a rate recorded for one region is not presented as universal, and
the app is told plainly when a photo could not be used rather than having it
silently dropped.

### Verification note

The Android code was syntax-checked as JSX with esbuild -- all 27 modules parse
cleanly. `expo lint` could **not** be run: this checkout has no
`android/node_modules`, so ESLint cannot resolve its own config. That is an
environment gap, not a result, and it is recorded here rather than reported as
a pass.

## Final verified state

Every figure below was measured at the end of the session, not carried forward.

| Metric | Session start | Session end |
|---|---|---|
| Backend tests | 952 | **1328** (+2 live-model, deselected by default) |
| API routes | 95 | **151** |
| Dashboard pages | 19 | **27** |
| Modules available | 10 of 25 | **25 of 29** |
| User roles | 4 | **7** |
| DB tables | 50 | **54** |
| Migration head | `56d4db9c984a` | `b4800af4a58c` |
| ORM drift against Supabase | 0 | **0** |
| Paid dependencies | 0 | **0** |

`ruff check .` clean. Dashboard `vite build` clean. All 27 Android modules
parse cleanly as JSX.

## Deployment state at the end of this session

Nothing in this session was deployed. Every commit went to the
`feat/knowledge-platform` branch; **`main` is still at `ed5520f`**, so Render
and Vercel continue to serve the code from before Module One. Fast-forwarding
`main` would trigger a production redeploy, which is not something to do
without being asked.

Checked directly at the end of the session:

| Service | Result |
|---|---|
| Vercel dashboard | **HTTP 200** |
| Supabase | **reachable**, 54 tables, zero ORM drift, migration head `b4800af4a58c` applied |
| Render API | **not responding** — no answer on `/health`, `/docs` or `/` after 150s |

The Render service needs attention before anything is released. A free web
service sleeps and cold-starts slowly, but a cold start does not take two and a
half minutes with no response at all, so this looks like more than a sleep. It
is recorded here rather than being written off as idling, because the one thing
worse than a broken deployment is a report that says it is fine.

