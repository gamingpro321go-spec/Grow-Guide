# Collecting Material

*Website Collector, Ingestion Jobs and the Queue*  
Track: Foundry Operations

## Opening

Once a source is registered and permitted, these three screens bring material in and show you what happened.

## 1. Website Collector

The collector discovers what pages exist on a permitted site. Discovery reads what a site publishes about itself. It does not harvest content, and it respects robots rules.

On screen:

- Point it at a registered source
- Set the scope and crawl depth
- Discovery records URLs, never page content

> Discovery is metadata only. No bytes are retained regardless of permission status.

## 2. Submitting URLs directly

You do not have to crawl. If you already know the documents you want, submit their addresses. The system reports how many were accepted, already known, out of scope, or invalid.

On screen:

- Accepted: in scope and new
- Out of scope: outside the source's declared paths
- External: a different domain, so it is not collected

## 3. Ingestion Jobs and the Job Queue

Jobs show each collection run and what it found. The queue shows work waiting or running. When something seems stuck, open the job and read the reason rather than retrying blindly.

On screen:

- Per-URL outcomes with reasons
- Permission blocks appear here as refusals, not errors
- Failures record the HTTP status actually received

> A job that found nothing is usually a permission result, not a bug.

## 4. Real troubleshooting: HTTP 429

During this build, CGSpace returned 429 to the collector. Testing showed it was not rate limiting. The repository refuses any self-identified crawler, while the same address was served normally under a non-bot name. The user agent was deliberately not changed to defeat that, because evading bot detection is not an acceptable fix. The sanctioned API was used instead, which is permitted by robots and answers honestly identified clients.

On screen:

- 429 means too many requests, but can mean refused identity
- Back off first; if a quiet single request still fails, it is identity
- Use a sanctioned API where one exists
- Never disguise the crawler to get past a classifier

> The honest route existed: the repository's REST API served the same crawler identity with 200.
