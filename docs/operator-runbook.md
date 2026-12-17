# Operator runbook — onboarding a source and collecting from it

This is the procedure to follow when you return with agricultural source URLs.
It assumes the platform is already running (see [operations.md](operations.md)).

Nothing in steps 1–4 fetches anything. The first byte of source content is only
retrieved at step 6, and only after a permission with a legal basis exists.

---

## 0. Start the platform

```bash
cd S:\Grow-Guide-Foundary\growguide-knowledge
PYTHONPATH="backend;." .venv/Scripts/python -m uvicorn app.main:app --port 8000
cd apps/dashboard && npm run dev
```

Confirm the cloud is reachable before you begin:

```bash
PYTHONPATH="backend;." .venv/Scripts/python -m app.cli check-cloud
```

Expect `RESULT: all checks passed`, four private buckets, and PostgreSQL 17.12.

---

## 1. Register the source

**Dashboard → Website Collector.**

Fill in the website URL, name, organisation, category, region and languages.

Choose the **collection scope** deliberately, because it decides what automated
discovery will visit:

| Scope | Use when |
|---|---|
| `single_page` | You want exactly one page. |
| `selected_section` | You want one or more path prefixes, e.g. `/horticulture`. |
| `domain_discovery` | You want the whole site. **Use this if you intend to paste a list of URLs from across the site**, otherwise your URLs will be recorded as out-of-scope. |

The initial permission status may only be `pending`, `discovery_allowed`,
`restricted` or `rejected`. Stronger grants are recorded separately, in step 3.

---

## 2. Submit the URLs

**Source page → "Submit URLs / ingestion" → Submit URLs.**

Three input shapes are accepted:

```
# one URL per line
https://example.ac.in/agriculture/paddy.html
https://example.ac.in/horticulture/banana.html

# a path, resolved against the source's base URL
/soils/testing.html
```

```csv
title,url,notes
Paddy guide,https://example.ac.in/agriculture/paddy.html,extension bulletin
```

You can also upload a `.txt` or `.csv` file.

Every URL comes back with a verdict:

| Verdict | Meaning |
|---|---|
| `accepted` | Recorded as a collection target. |
| `already_known` | Previously recorded; not duplicated. |
| `out_of_scope` | Recorded, but outside the source's configured scope. Widen the scope to include it in automated discovery. |
| `external` | Belongs to another domain. **Not** recorded as a target — register that domain as its own source. |
| `duplicate` | Appeared more than once in the batch; recorded once. |
| `invalid` | Not a URL. The reason is given. |

Limits: 5,000 URLs per request. Split larger lists.

> Submitting URLs records that they exist. It fetches nothing, so it is safe to
> do before any permission is granted.

### Or discover URLs automatically

If the source grants discovery, use **Start discovery-only audit** on the source
page instead. It reads `robots.txt`, honours its directives and crawl-delay,
locates sitemaps, walks links to the configured depth, and records URL metadata
only.

---

## 3. Record the permission

**Source page → Record a permission.**

This is the gate. Pick the status and supply the **legal basis**:

| Status | Unlocks |
|---|---|
| `discovery_allowed` | Automated URL discovery. |
| `extraction_allowed` | Fetching and extracting document content. |
| `derivative_use_allowed` | Restructuring content into the knowledge base. |
| `redistribution_allowed` | Shipping it in a published offline package. |

Anything beyond discovery **requires** a basis or evidence URL — the API returns
422 without one. Record what the permission actually is: a written email from
the rights holder, an open licence, or a statutory exception. Not "it is public".

Image binaries additionally need the separate image-level checkbox. No
site-wide status ever covers photographs.

**TNAU Agritech currently holds discovery permission only.** Do not record
anything stronger until written permission is on file.

---

## 4. Preview what would be collected

**Source page → Submit URLs / ingestion.**

The preview reports, without fetching anything:

- how many URLs are known, and how each was found;
- the apparent document formats, and whether each is **supported**;
- which files **may need OCR**, and whether OCR is available on this host;
- how many documents are registered, and their statuses;
- duplicates detected, failures, and how many are **ready to process**;
- the exact permission blockers;
- a **What happens next** list.

Read this before authorising a fetch. It is the cheapest way to find out that
half a source is legacy `.doc` files or scanned PDFs.

---

## 5. Register documents

**Source page → Register documents from known URLs.**

Creates one document row per known URL. Still retrieves nothing. Without
extraction permission every row is created as `permission_blocked`, which is
the honest picture: we know what is there and we may not read it.

---

## 6. Fetch and extract

**Documents → Ingest** (per document), once `extraction_allowed` is recorded.

Each ingest:
1. re-checks permission **before** the network;
2. fetches through the SSRF-guarded client with size, MIME and redirect checks;
3. stores the original in the private `source-documents` bucket;
4. extracts text, headings, sections, tables, links and metadata;
5. scores extraction quality and routes poor results to review;
6. records SHA-256 and detects duplicates.

**Re-extract** creates a *new revision* and preserves the previous one, so an
extractor regression is always recoverable.

An unreadable document is recorded as `extraction_failed` — never as an empty
document.

---

## 7. Review the extractions

**Documents → open a document → Extraction review.**

Check the extracted sections against the original before approving. Approval is
what makes a document eligible to become published knowledge. Reviewer role or
above.

---

## 8. Taxonomy (independent of the above)

**Species Catalogue → Import species.**

Imports accepted species from the GBIF Backbone Taxonomy (CC0 1.0). The licence
and attribution are shown before you start. Only families with a verified
backbone key may be imported — an unknown family is refused rather than guessed,
because a wrong key would import the wrong taxon under a trusted name.

Imported records are marked `machine_extracted`. That is **not** verified.

Re-running is safe: species are matched on their backbone key and updated.

---

## 9. Back up before and after a large ingest

```bash
# write a dump
PYTHONPATH="backend;." .venv/Scripts/python -m app.cli backup S:/path/to/dump-$(date +%F)

# check it
PYTHONPATH="backend;." .venv/Scripts/python -m app.cli verify-backup S:/path/to/dump-...
```

Expect `RESULT: verified`. To restore, create an empty database, migrate it to
the revision recorded in the dump's manifest, then:

```bash
DATABASE_URL="<target>" PYTHONPATH="backend;." .venv/Scripts/python -m alembic upgrade head
DATABASE_URL="<target>" PYTHONPATH="backend;." .venv/Scripts/python -m app.cli restore <dump> \
    --i-understand-this-overwrites
```

Restore refuses a non-empty target and refuses a revision mismatch. Both are
deliberate.

---

## Quick reference

| I want to… | Where |
|---|---|
| Add a website | Website Collector |
| Paste or upload a URL list | Source page → Submit URLs / ingestion |
| Grant permission | Source page → Record a permission |
| See what would be collected | Source page → Submit URLs / ingestion (preview) |
| Discover URLs automatically | Source page → Start discovery-only audit |
| Watch a job | Ingestion Jobs |
| Read a discovered-URL inventory | Source page → View inventory |
| Fetch and extract | Documents → Ingest |
| Review an extraction | Documents → open → Extraction review |
| Import taxonomy | Species Catalogue → Import species |
| Check cloud health | `app.cli check-cloud`, or System Settings |
| See who did what | Audit Logs |
