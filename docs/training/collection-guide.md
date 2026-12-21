# Data collection and ingestion guide

## The order that cannot be reversed

1. Register the source
2. Record its permission, with a basis and evidence
3. Confirm capabilities show what you expect
4. Submit URLs or run discovery
5. Register documents
6. Ingest
7. Read what failed, and why

Check step 3 before collecting anything. `GET /sources/{id}/capabilities`
returns each of the five permissions with `allowed` and a reason. If
`extract_content` is false, nothing you do at step 6 will work, and it should
not.

## Two ways material arrives

**Website Collector** discovers what exists on a permitted site. It records
URLs. It retains no page content, regardless of permission status.

**URL intake** takes addresses you already know. Outcomes are reported per URL:

| Outcome | Meaning |
|---|---|
| accepted | in scope and new |
| already_known | you submitted it before |
| out_of_scope | outside the source's declared `scope_paths` |
| external | a different domain, so not collected |
| invalid | not a usable URL |

If everything comes back `out_of_scope`, your `scope_paths` are narrower than
the URLs you are feeding it.

## Registering documents

`POST /sources/{id}/documents` creates a document row per known page. It
retrieves nothing.

**A real trap:** the endpoint takes an unordered `limit` slice of *all* pages
of the source. During this build, passing `limit=109` when the source held 244
pages re-selected pages that already had documents and registered zero new
ones. Pass a limit comfortably larger than the page count.

## Ingestion

`POST /documents/{id}/ingest` fetches and extracts. The permission gate runs
**before** the payload is parsed, so a refused document never has its bytes
examined.

Pace it. These are real fetches against someone else's server from a free-tier
host. One document at a time with a gap between, and handle failures per
document — during this build a single slow PDF killed a whole batch and took
95 documents with it.

## Document statuses

| Status | Meaning |
|---|---|
| `discovered` | known, not fetched |
| `permission_blocked` | known, not permitted |
| `queued` / `extracting` | in progress |
| `extracted` | text and sections stored |
| `extraction_failed` | with the real reason on the record |
| `needs_review` / `approved` / `rejected` | human decisions |

## PDFs and OCR

Text PDFs are parsed with `pypdf` into sections carrying page numbers, which
citations later use. A PDF with no text layer is flagged `is_scanned` and
`needs_ocr` and routed to OCR rather than silently producing an empty document.

**Size limit:** the collector refuses responses over 10 MB. Five genuinely
relevant Indian documents were skipped on size during this build, including a
lentil germplasm characterisation and a paddy advisory. Raising that limit is a
configuration decision, not a code change.
