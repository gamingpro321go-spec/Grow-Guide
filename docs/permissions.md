# The permission model

This is the most important document in the repository. The Foundry collects
from third-party agricultural websites, and the entire design assumes that
**being able to fetch something is not the same as being allowed to use it**.

## Two statements that are not true

1. *"The page is publicly accessible, so we may republish it."*
   Public accessibility is a technical fact about a web server. Copyright is a
   legal fact about a work. They are unrelated.

2. *"robots.txt allows our crawler, so we have permission."*
   robots.txt is a crawling convention. It conveys no licence, and a permissive
   or missing robots.txt grants nothing.

The platform therefore never derives a right from an observation. Rights come
only from a recorded grant with a stated basis.

## The five capabilities

Defined in `backend/app/collectors/permissions.py` as `Capability`:

| Capability | Meaning |
|---|---|
| `discover_metadata` | Enumerate URLs and record metadata about them. No content retained. |
| `extract_content` | Retain and parse page text, tables and PDFs. |
| `derivative_use` | Restructure extracted content into the knowledge base. |
| `redistribute` | Ship the result in a published knowledge package. |
| `download_images` | Retain image binaries. |

## The seven statuses

| Status | Grants |
|---|---|
| `pending` | nothing |
| `discovery_allowed` | `discover_metadata` |
| `extraction_allowed` | `discover_metadata`, `extract_content` |
| `derivative_use_allowed` | the above plus `derivative_use` |
| `redistribution_allowed` | the above plus `redistribute` |
| `restricted` | nothing |
| `rejected` | nothing |

### These are distinct, not a ladder you can assume

A reviewer may be tempted to read the table as "higher status = more rights, so
granting extraction obviously implies derivative use". It does not. Each status
lists **exactly** what it grants, and the mapping (`_GRANTS`) is explicit rather
than computed, so no capability is ever inferred.

Concretely, and enforced by tests:

- `discovery_allowed` does **not** permit extraction.
- `extraction_allowed` does **not** permit redistribution.
- `derivative_use_allowed` does **not** permit redistribution — a rights holder
  may well permit derived works without permitting republication of originals.
- No status whatsoever permits `download_images`.

## Images always need their own grant

A site-wide text permission never covers photographs: they usually carry
separate rights, frequently belonging to a third party. `download_images` is
granted only when an explicit image-level permission is recorded against the
source (`extra.image_level_permission`), and even then a `restricted` or
`rejected` status still blocks it.

`ImageAsset` rows therefore store **metadata only** — URL, caption, alt text,
attribution, licence and `reuse_permission` (default `unknown`). The binary is
not fetched.

## A status with no basis grants nothing

Any capability beyond `discover_metadata` requires `has_recorded_basis`: the
current grant must carry a `basis`, an `evidence_url` or an
`evidence_document_path`. This is what stops a dropdown change in the dashboard
from standing in for permission from the rights holder.

The API enforces the same rule at the edge: `POST /sources/{id}/permissions`
returns **422** for `extraction_allowed`, `derivative_use_allowed` or
`redistribution_allowed` submitted without evidence.

Expired grants (`expires_on` in the past) grant nothing.

## Where the gate is applied

- **Job creation** — a discovery job created without `discover_metadata` is
  stored with status `blocked_by_permission` and a reason, rather than silently
  dropped, so the gap is visible and auditable.
- **Job execution** — the capability is re-evaluated at run time, so revoking a
  permission stops an already-queued job.
- **Before any network call** — a denied decision short-circuits
  `run_discovery` before the first request. This is asserted by
  `test_discovery_without_permission_makes_no_requests`, which proves zero HTTP
  calls were made.

Capability decisions are always **derived**, never stored as booleans, so
changing a status immediately re-derives what is permitted.

## What discovery may and may not do

A discovery audit is permitted to:

- read `robots.txt` and honour its directives and crawl-delay;
- locate sitemaps and read their entries;
- request pages to learn their metadata, then discard the body;
- record canonical URL, HTTP status, content type, size, last-modified, ETag,
  title, detected language and a path-based section classification;
- catalogue external domains as candidates for separate registration.

It must not, and does not:

- retain page text, tables, PDFs or images (`content_retained: false` in every
  report, and `source_documents` stays empty — asserted by
  `test_discovery_retains_no_documents`);
- fetch a URL excluded by robots.txt (recorded with `http_status: null`, proving
  no request was made);
- fetch anything on an external domain;
- bypass authentication, paywalls, access controls or anti-bot protections.

## Section classification is a navigational aid

`classify_section` infers a section from the URL path only. It is a convenience
for reviewers and never an assertion about what a page actually contains, nor
about what may be done with it.

## Policy documents are surfaced, not interpreted

The audit flags pages whose path suggests a disclaimer, terms, copyright or
contact notice, and marks them `requires_human_reading: true`. The platform
deliberately does not try to read a licence automatically — a person must read
the document and record the basis.

For TNAU, the audit located `/about_us/abt_us.html` and `/contact.html`. Until
someone reads those and records a basis, extraction stays blocked.

## Audit trail

Every registration, permission change and blocked attempt writes an append-only
`audit_logs` row recording actor, action, before/after status, whether a basis
was recorded, and the outcome (`success` / `blocked` / `failure`).
