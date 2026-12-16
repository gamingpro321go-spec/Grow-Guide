# Technical decisions

Each entry records the decision, the reasoning, and what was rejected.

---

## 1. The permission gate is a pure function over a recorded grant

**Decision.** `evaluate(status, capability, ...)` derives capabilities from the
source's current permission row. Capabilities are never stored as booleans.

**Why.** Stored booleans drift from the grant they were derived from. Deriving
at the point of use means revoking a permission takes effect immediately,
including for already-queued jobs. It also gives one place to read when
answering "why was this allowed?".

**Rejected.** Per-source capability flags; permission checks scattered across
route handlers.

---

## 2. Statuses grant capabilities explicitly, not by ordering

**Decision.** `_GRANTS` lists exactly what each status grants, rather than
computing it from a rank.

**Why.** A ranked ladder invites the inference that a stronger status implies
every weaker right. That inference is legally wrong — permission to create
derived works is not permission to redistribute originals. Writing the grants
out makes each one a deliberate statement.

---

## 3. Discovery and extraction are separate operations, not one with a flag

**Decision.** `run_discovery` has no code path that stores a response body.
Retention will be a different module with a different capability.

**Why.** A "retain content" boolean on one crawler is one inverted condition
away from retaining material the platform has no right to. The guarantee that
`source_documents` stays empty after a discovery audit is testable because the
write simply does not exist.

---

## 4. PostgreSQL is canonical; SQLite is a supported development dialect

**Decision.** Dialect-aware `GUID`, `JSONBType` and `StringArray` type
decorators; Alembic batch mode on SQLite; one migration set for both.

**Why.** The platform had to be runnable and testable here, where no PostgreSQL
server is installed. A codebase that only runs against PostgreSQL would have
left Milestones 1–2 unverifiable. The cost is two columns types behaving
slightly differently, which the type decorators localise to one file.

**Rejected.** PostgreSQL-only (unrunnable here); abstracting the ORM away
(loses `jsonb` entirely).

---

## 5. A scientific name is never a primary key

**Decision.** Every table uses a UUID `id`. Scientific names are indexed
columns with separate synonym and accepted-name fields.

**Why.** Accepted names are revised by taxonomic authorities, homonyms exist
across kingdoms, and the same organism appears under several names in
agricultural literature. Keying on the name would make a taxonomic revision a
destructive schema event. Asserted by
`test_scientific_name_is_never_a_primary_key`.

---

## 6. Original values are preserved beside normalised ones

**Decision.** `dose_original_text` beside `dose_normalised`,
`yield_original_text` beside `yield_value`/`yield_unit`, `original_unit` beside
`normalised_unit` on every claim.

**Why.** Unit conversion is where agricultural data silently becomes wrong
(kg/ha vs kg/acre, litres vs millilitres). Keeping the published wording means a
reviewer can always check the conversion, and a bad conversion is recoverable.

---

## 7. Model output is stored separately from source text

**Decision.** `KnowledgeRecord.original_text` and `structured_payload` are
different columns; `review_state` starts at `pending`.

**Why.** The platform must always be able to show what the source actually said
versus what a model asserted. Merging them would make a hallucinated dosage
indistinguishable from a published one.

---

## 8. Applicability conditions are indexed columns, not free text

**Decision.** Crop, variety, region, season, soil, climate and growth stage are
columns on `KnowledgeClaim`.

**Why.** Two recommendations that differ in region or season are not in
conflict; they are differently scoped, and both must survive. Making the
conditions queryable is what allows conflict detection to distinguish "scoped
differently" from "genuinely contradictory" instead of merging them.

---

## 9. Redirects are followed manually and re-validated per hop

**Decision.** `follow_redirects=False`, with each `Location` normalised and
re-checked against the allowlist and SSRF rules.

**Why.** Automatic redirect following is a standard allowlist bypass: an
allowed host can redirect to `127.0.0.1` or to an unregistered domain. The
origin being allowed says nothing about the target.

---

## 10. DNS resolution is checked, not just the hostname

**Decision.** `assert_host_allowed` resolves the host and inspects every
address, including IPv4-mapped and 6to4 IPv6 forms.

**Why.** Hostname-only checks miss DNS rebinding and split-horizon names that
resolve inward. An allowlisted name resolving to `10.x` must still be refused.

---

## 11. Short section-classification keys match path segments, not substrings

**Decision.** Bare substring matching applies only to keys of six characters or
more; shorter keys require an exact or prefixed segment match.

**Why.** Found by a real audit of `agritech.tnau.ac.in`: `/contact.html` was
classified as the Tamil section because `"contact"` contains `"ta"`. Covered by
a regression test.

---

## 12. One FastAPI service, not microservices

**Decision.** A single application with internal module boundaries.

**Why.** The pipeline is a sequence of stages over one dataset with one
permission model. Splitting it would multiply the places a permission check
could be forgotten and add network failure modes for no operational gain at
this scale. Module boundaries give the separation; process boundaries would add
only cost.

---

## 13. Background jobs work with or without Redis

**Decision.** Celery for production; FastAPI background tasks when
`JOBS_RUN_INLINE=true`. Both call the same service function.

**Why.** A reviewer must be able to run the platform without standing up Redis.
Sharing the service function keeps the two paths from diverging.

---

## 14. The dashboard reports implementation state from the backend

**Decision.** `GET /overview` returns a `modules` array giving each of the 24
navigation areas a state (`available` / `in_progress` / `planned`) and a
milestone. Unbuilt screens render real row counts and preconditions.

**Why.** The brief forbids hardcoded fake metrics. The stronger version of that
rule is that a screen should be able to say "this is not built yet" in its own
words, sourced from the server, rather than silently showing zeros that look
like data.

---

## 15. Python 3.11 locally, 3.12 in the image

**Decision.** The Docker image is `python:3.12-slim` (the specified target).
The local virtual environment is 3.11 because 3.12 is not installed on this
machine and 3.14 lacks wheels for parts of the extraction stack.

**Why.** The code is 3.11+ compatible, so both run identically. Documented
rather than silently substituted.

---

## 16. `bcrypt` is pinned to 4.0.1

**Decision.** Pinned below 4.1.

**Why.** passlib 1.7.4 reads `bcrypt.__about__`, which bcrypt 4.1 removed.
Later versions still hash correctly but log a traceback on every call, which
would bury real errors in the operational logs.

---

## 17. `boto3` is an optional extra

**Decision.** Moved to `requirements-storage.txt`; heavy extraction
dependencies live in `requirements-extraction.txt`.

**Why.** Object storage is not needed until Milestone 5, and PyMuPDF/pandas are
not needed until Milestone 3. Keeping the core install lean makes a first-time
setup substantially faster.
