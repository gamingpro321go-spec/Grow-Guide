# Troubleshooting

Real failures from this build, and what they actually meant.

## "Cannot reach the Foundry API"

Check the API address printed on the login screen. During this project a single
mistyped character in a hosting environment variable — `9fli` instead of
`9fii` — pointed the whole dashboard at a service that does not exist.

It did not fail like a bad URL. Every `*.onrender.com` name resolves; the edge
answered the unknown host with a 404 carrying no CORS header, the browser
blocked it, and `fetch` threw. The result was indistinguishable from an outage.

**Check the printed address character by character.**

## "Waking the server — attempt 2 of 4"

Normal. The free tier sleeps when idle. It continues on its own.

## "That email and password combination was not accepted"

Genuinely the wrong credentials. The server answered. Not a network problem.

## HTTP 429 from a repository

Means "too many requests" — but it can also mean "we refuse crawlers".

Diagnose it: wait several minutes of total silence, then send **one** request.
If that still fails while a browser-shaped request succeeds from the same
address, it is identity-based bot management, not rate limiting, and backing
off will never help.

**Do not disguise the crawler.** During this build CGSpace refused the honest
`GrowGuideFoundryBot/0.1` user agent and served `GrowGuide Foundry` and
`Mozilla/5.0` from the same IP in the same minute. The resolution was the
repository's own REST API, which `robots.txt` permits and which served the
honest crawler identity with 200.

## An ingestion job found nothing

Usually permissions, not a bug. Open the job and read the skip reason. A
discovery-only source has nothing to extract by design.

## Registering documents created zero rows

The endpoint takes an unordered `limit` slice of all pages. If the limit is
smaller than the page count, it may select only pages that already have
documents. Pass a limit larger than the total page count.

## A batch died partway through

One slow PDF exceeded the request timeout and the exception ended the run,
losing 95 queued documents. Handle failures per document: a single unreachable
file is a normal event when fetching from a public repository.

## AI Intelligence returns "no answer"

Working correctly. The knowledge is not there. Collect more rather than
loosening the setting. A weak or off-topic citation is likewise visible and
fixable; a fabricated figure would be neither.

## A citation shows a raw URL instead of a title

Seen in production. Asking "when should I sow rice" returned citations reading:

```
[1] https://cgspace.cgiar.org/server/api/core/bitstreams/b2491138-.../content
```

while another answer returned the useful form:

```
[1] Biochemical and molecular insights into anthracnose resistance in chilli
```

**Cause.** The citation label is built in `backend/app/ai/retrieval.py`:

```python
parts = [self.document_title or self.url or "Untitled document"]
```

When a PDF carries no embedded title metadata, `document.title` is null and the
label falls back to the URL. The documents in question were registered from
bitstream download links, which have no filename to fall back on either.

**Why it matters.** The stated value of the Foundry answer path is that *a
grower can see which department published the figure they are about to act on*.
A bitstream UUID tells a farmer nothing, so the attribution silently fails for
exactly the documents whose metadata is weakest.

**Not fixed here**, because this is a documentation project rather than a change
to the application. Two candidate fixes, for whoever picks it up:

- Fall back to `source_name` and `institution` before the URL. "CGSpace (CGIAR
  research repository) · page 7" is poor but usable; a UUID is not.
- Carry the title from the source catalogue at registration time. The titles
  were known when the documents were selected; they were simply not stored.

Until then, check the citation labels after a bulk ingest. If they are URLs,
attribution is not doing its job.

## Approved content missing from a package

Almost always a missing `redistribute` permission on its source.
