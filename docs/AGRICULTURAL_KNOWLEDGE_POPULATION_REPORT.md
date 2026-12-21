# Agricultural knowledge population — operations report

Run against the live system: `https://growguide-api-9fii.onrender.com`.
Every figure below was read back from the API after the work, not projected.

---

## A. Existing Foundry capabilities discovered

Audited the running system before changing anything. **142 API paths**, in 26
groups. What matters for this mission:

| Capability | Endpoint | Finding |
|---|---|---|
| Source registration | `POST /sources` | Works. Takes licence, licence URL, attribution, terms URL, region, languages, scope. |
| Permission recording | `POST /sources/{id}/permissions` | Works. A seven-step status ladder: `pending → discovery_allowed → extraction_allowed → derivative_use_allowed → redistribution_allowed`, plus `restricted` / `rejected`. |
| Permission enforcement | `GET /sources/{id}/capabilities` | **Genuinely enforced.** With only a discovery grant, `extract_content` returns `allowed: false` — *"No legal basis is recorded for this grant."* Not advisory. |
| Document upload | — | **There is no direct upload endpoint.** Documents are registered from discovered pages (`POST /sources/{id}/documents`) or submitted URLs (`POST /sources/{id}/urls`), then ingested (`POST /documents/{id}/ingest`). Files go to `POST /storage/sources/{id}/objects`. |
| Extraction | `POST /documents/{id}/ingest`, `/reprocess` | Present, gated on `extraction_allowed`. |
| Claims and evidence | `/claims`, `/claims/{id}/evidence`, `/evidence/{id}/review` | Present, with a readiness check per claim. |
| Taxonomy | `/taxonomy/imports`, `/species`, `/statistics` | GBIF Backbone importer, **CC0 1.0**, with 41 pre-verified family keys. |
| Quality | `/quality/conflicts`, `/quality/duplicates` | Present. |
| Language coverage | `/languages/coverage` | Reports coverage only. **`has_translation_pipeline: false`.** |

### Two findings that shaped everything after

**There is no translation pipeline.** The platform says so itself. Tamil content
can therefore only come from sources that already publish in Tamil — it cannot
be produced here. Inventing Tamil agricultural terminology was ruled out, so
Tamil coverage is bounded by what authorised Tamil sources exist.

**The permission gate is real.** I verified it rather than trusting the docs: a
source holding only a discovery grant reports every other capability as refused,
with the reason. This is why so little below is collectable — the system is
working correctly.

## B. Sources

**10 registered, 0 approved for content.**

| Status | Count | Sources |
|---|---|---|
| `discovery_allowed` | 3 | TNAU Agritech, Ministry of Agriculture, AGMARKNET |
| `pending` | 4 | ICAR, TN Horticulture, TN Agrisnet, IMD |
| `restricted` | 3 | data.gov.in (×2 records), FAO AGRIS |
| **APPROVED for extraction** | **0** | — |

Every status came from something fetched — a `robots.txt`, an HTTP status, or a
copyright line read off the page. None was assumed.

| Source | Verified evidence | Status |
|---|---|---|
| **data.gov.in** | `robots.txt` is exactly `User-agent: *` / `Disallow: /` — a blanket crawl prohibition | `restricted` |
| **FAO AGRIS** | Two conflicting `User-agent: *` groups: one disallows everything, one allows `/search/*/records/`. Read conservatively as allow-list only | `restricted` |
| **TNAU Agritech** | `robots.txt` blocks only offline-copier agents. Standing project restriction is stricter and governs | `discovery_allowed` |
| **agriwelfare.gov.in** | `Allow: /` with `/admin/`, `/api/`, `/cicd/`, `/mafw/`, `/public/` disallowed. No licence found | `discovery_allowed` |
| **AGMARKNET** | `Allow: /` with authentication and data-entry paths disallowed. No licence found | `discovery_allowed` |
| **ICAR** | `robots.txt` returns **HTTP 403** to a non-browser agent — the crawl policy cannot be read, so it cannot be complied with | `pending` |
| **TN Horticulture** | Site states *"Copyright © Department of Horticulture and Plantation Crops. All rights reserved."* | `pending` |
| **TN Agrisnet** | No `robots.txt` (404), no licence. Absence of a prohibition is not a grant | `pending` |
| **IMD** | No `robots.txt` (404); per-product reuse terms unverified | `pending` |

### The surprise: data.gov.in is not collectable

I expected this to be the main approved source, because GODL-India genuinely
does permit commercial reuse with attribution. **The licence is not the
blocker — the crawl prohibition is.** `robots.txt` forbids automated access to
the entire site, so no amount of licence permissiveness makes crawling it
acceptable. Datasets can still be obtained by a person through the portal and
uploaded, with that file's own licence recorded.

### A mislabelled record corrected

The one pre-existing source was named **"TNAU Agritech Portal"** with
`organisation: Tamil Nadu Agricultural University` — but its `base_url` pointed
at a **data.gov.in** catalogue page, and it held a `discovery_allowed` grant.

That mismatch is a live permission hazard: TNAU is under a discovery-only
restriction, and a TNAU-labelled record carrying a grant invites someone to
conclude that TNAU content is authorised. I renamed it to describe the dataset
it actually points at and recorded a `restricted` permission citing the
`robots.txt` evidence. Its capabilities now read `false` across all five.

## C. Documents

| Metric | Count |
|---|---|
| Discovered | 1 (pre-existing URL) |
| **Authorised for extraction** | **0** |
| Downloaded | 0 |
| Uploaded | 0 |
| Processed | 0 |
| Failed | 0 |

**No documents were collected, and that is the correct outcome.** Not one of the
ten sources grants extraction. Collecting anyway would have required either
ignoring a `robots.txt`, overriding the TNAU restriction, or treating an unknown
licence as approval — each explicitly forbidden, and each the kind of shortcut
that produces a knowledge base nobody can defend.

## D. Knowledge

Nothing could be extracted, so no agronomic claims exist. What *was* authorised
is the taxonomy layer, under **CC0 1.0** — a public-domain dedication, the one
unambiguous grant among every source examined.

| Metric | Before | After |
|---|---|---|
| Species | 128 | **2,236** |
| Vernacular names | 0 | **2,209** |
| Families | 1 (`Musaceae`) | **44** |
| Languages with names | 0 | **15** |
| Tamil names | 0 | **41** |
| Knowledge claims | 0 | **0** |
| Approved claims | 0 | **0** |

Every species is `machine_extracted`, never `verified` — imported nomenclature
is not reviewed nomenclature, however authoritative the source.

### Crop coverage: 52 of 52

Rice, wheat, maize, barley, ragi, jowar, bajra, foxtail millet, little millet,
chickpea, pigeon pea, green and black gram, lentil, groundnut, soybean, mustard,
sesame, sunflower, cotton, sugarcane, jute, mango, banana, papaya, grapes,
citrus, guava, pomegranate, jackfruit, pineapple, tomato, potato, brinjal, onion,
garlic, chilli, okra, carrot, cabbage, cucumber, sweet potato, yam, turmeric,
pepper, cardamom, ginger, coriander, cumin, coconut, arecanut, cashew, cassava,
tea, coffee, rubber.

### The bug this exposed

The first import looked like a success and was not. Importing by family created
**2,178 species across 36 families** — and reached only **8 of 39 target crops**.
Rice, wheat and maize were all missing.

Family selection keeps the first N species a family returns, and that order has
nothing to do with agricultural importance. A 150-species slice of *Poaceae* —
out of 14,546 — contained neither rice, wheat, maize, sorghum nor sugarcane.

I only caught it because I checked each named crop individually instead of
reporting the species count. A catalogue of 2,178 arbitrary grasses and legumes,
reported as "crop coverage achieved", would have been a fabricated success.

### Languages

| | |
|---|---|
| English | 1,829 |
| Hindi | 61 | 
| Bengali | 50 | 
| Sinhala | 46 |
| **Tamil** | **41** |
| Telugu | 37 | 
| Marathi | 33 |
| Malayalam, Nepali, Kannada, Gujarati, Punjabi, Sanskrit, Urdu, Odia | 9–26 each |

Tamil verified intact at codepoint level — the Unicode check that matters here,
since this project has previously destroyed Tamil text:

```
Oryza sativa     0BA8 0BC6 0BB2 0BCD   நெல்      marks=True  NFC-stable
Zea mays         0B9A 0BCB 0BB3 0BAE 0BCD   சோளம்
Curcuma longa    0BAE 0B9E 0BCD 0B9A 0BB3 0BCD   மஞ்சள்
Allium cepa      0BB5 0BC6 0B99 0BCD 0B95 0BBE 0BAF 0BAE 0BCD   வெங்காயம்
Sesamum indicum  0B8E 0BB3 0BCD   எள்
```

Both the vowel sign (`0BC6`) and the virama (`0BCD`) survive. The old defect
produced `0BA8 0020 0BB2` — ந ல — so this was checked, not assumed.

**41 Tamil names is thin, and honestly so.** GBIF's backbone simply holds few
Tamil vernaculars. Real Tamil agricultural coverage needs TNAU, which is
permission-blocked. **Foundry does not have bilingual agricultural coverage, and
this run did not create any.**

## E. Safety

| Control | State |
|---|---|
| Unapproved material excluded | **Yes** — 0 documents collected from 10 sources, none of which grants extraction |
| Pesticide or fertiliser doses | **None invented.** Zero agronomic claims exist |
| Sowing dates, irrigation schedules | **None invented** |
| High-risk claims flagged | None exist to flag |
| Published to farmers | **Nothing.** 0 packages, 0 published versions |
| Authentication | Unchanged; 401 without a valid token |
| CORS | Unchanged, single origin |
| Supabase RLS | Untouched |
| Credentials | Read from the git-ignored file, never printed or committed |
| Production data | Nothing deleted; one mislabelled record corrected, with the reason recorded |

**Permission gaps**: all ten sources. Three `restricted`, four `pending`, three
`discovery_allowed` but none beyond discovery.

## F. Infrastructure

| | |
|---|---|
| Services used | Existing Render backend, existing Supabase database and storage, existing GBIF importer, public `api.gbif.org` |
| New infrastructure | **None** |
| Paid services, APIs, subscriptions | **None** |
| **Additional cost** | **Zero** |
| Failures | None. 0 errors across 14 import batches |
| Rate limiting | Bounded batches, 1–3 s between calls, `per_family_limit` and `max_species` ceilings on every request |

### Changes made

Three code changes, all in the existing architecture — no new pipeline, scraper,
database or dashboard.

| Commit | Change | Why |
|---|---|---|
| `de71d06` | `species` parameter on the taxonomy importer | Family slices cannot reach a named crop. Without it the catalogue could not contain rice. |
| `1f582e0` | Three family keys: `Amaryllidaceae` 7682, `Theaceae` 3189597, `Rubiaceae` 8798 | Onion, tea and coffee were unreachable by *any* route — no family or group covered them |
| — | Source records and permissions | Data entry through the existing API, not a code change |

**On the safety of the importer change.** GBIF's `/species/match` fuzzy-matches
by default, so an unguarded lookup would file a different organism under a
requested crop name — the same failure the verified-family table already refuses,
only harder to notice because the record looks plausible. A match is written only
when it is an accepted species, in a verified agricultural family, whose
canonical name is the name asked for. Everything else is skipped with a recorded
reason. This caught three real cases:

```
Pennisetum glaucum : refused, status 'SYNONYM' — accepted name is Cenchrus americanus
Lens culinaris     : refused, status 'SYNONYM' — accepted name is Vicia lens
Citrus sinensis    : refused, status 'SYNONYM' — accepted name is Citrus × aurantium
```

All three were then imported under their accepted names.

**Verification.** `app.cli verify-taxa` re-checked all 44 family keys against the
live API: **0 mismatched, 0 unreachable**. Taxonomy tests: **81 passed**,
including 10 new ones covering the refusal paths. Ruff clean. CI on `de71d06`:
**success** (run 50780283267).

## G. Outstanding human actions

### 1. Permission requests — the only thing blocking real knowledge

Content collection is blocked at every source. These requests are drafted but
**not sent** — I was asked not to submit them or claim approval.

**TNAU** is the highest-value request: it is the principal Tamil-language
agricultural source for Tamil Nadu, and the bilingual requirement is effectively
blocked without it. Ask specifically for: extract, adapt/translate into Tamil and
English, and redistribute in a commercial farmer-facing application, with
attribution — naming Troyz Solutions as the commercial operator, since academic
permission will not cover it.

**ICAR** — per-publication copyright clearance; the same commercial-use caveat
applies.

**TN Horticulture** and **TN Agrisnet** — written permission; the former asserts
all rights reserved, the latter states nothing at all.

**IMD** — per-product terms for any advisory or dataset you intend to use.

**data.gov.in** — no permission needed, but the site forbids crawling. Download
the datasets you want through the portal yourself and upload them, recording each
file's licence. GODL-India datasets are commercially reusable with attribution.

### 2. Expert review

Nothing is queued, because nothing was extracted. The review queue stays empty
until at least one source grants extraction.

### 3. Account access

- **Render dashboard/logs** — no API key here; deploy history unverified.
- **Vercel** — no access; irrelevant to this run.

### 4. Decisions only you can make

- **Whether to pursue GODL datasets manually.** It is the fastest route to
  genuinely approved content, but it needs a person at the portal.
- **Tamil terminology.** If TNAU refuses, Tamil coverage needs a Tamil-speaking
  agronomist writing terminology against approved English sources. It cannot be
  machine-generated, and this platform has no translation pipeline.

---

## What this run did and did not achieve

**Did:** audited the live system; verified the permission gate actually enforces;
registered 10 sources with evidence-backed permission records; corrected a
mislabelled record that misrepresented TNAU authorisation; took the species
catalogue from 128 bananas to 2,236 species across 44 families covering all 52
target crops, under CC0; added 2,209 vernacular names in 15 languages; found and
fixed a defect that made named crops unreachable; verified Tamil at codepoint
level.

**Did not:** collect a single agricultural document, because not one source
authorises it. There are **no cultivation claims, no pest or disease management
advice, no dosages, no sowing calendars, and nothing published to farmers.**

The species catalogue is scaffolding — the names, families and vernaculars that
agronomic knowledge will hang off. **It is not agricultural advice, and GrowGuide
cannot yet advise a farmer about any crop.** That gap is a permissions problem,
not an engineering one, and it will not close until the requests in §G.1 are
answered.
