# Training course — completion report

Built against the live production system. Every figure below was read from the
API or measured from the produced files, not estimated.

---

## 1. Modules documented

**11 modules**, covering **all 30 dashboard routes** in all five sidebar
sections.

| Section | Screens | Covered by |
|---|---|---|
| Collection | Overview, Data Sources, Website Collector, Ingestion Jobs, Job Queue, Documents | 01, 02, 03, 04 |
| Knowledge | Extracted Knowledge, Knowledge Graph, Species Catalogue, Crop Database, Soil and Nutrients, Diseases and Pests, Livestock, Fisheries, Forestry, Medicinal Plants, Research, AI Intelligence, Image Library | 05, 06 |
| Verification | Duplicate Detection, Conflicts, Review Queue, Field Submissions, Language Management | 07 |
| Distribution | Knowledge Packages, Publishing | 08 |
| Administration | AI Configuration, Users and Roles, System Settings, Audit Logs | 06, 09 |

The seven subject-area screens share one treatment in module 05 because they
are the same records filtered by domain, not separate features.

## 2. Videos produced

**11 videos, all playable**, H.264 video + AAC audio, 1600×900, 25 fps, each
with a matching `.srt` caption file.

| Module | Length | Shots |
|---|---|---|
| 01 What GrowGuide Foundry Is | 1:16 | 4 |
| 02 Data Sources and Permissions | 1:45 | 5 |
| 03 Collecting Material | 1:31 | 5 |
| 04 Documents, Extraction and OCR | 1:18 | 5 |
| 05 The Knowledge Layer | 1:23 | 5 |
| 06 AI Intelligence and Configuration | 1:12 | 4 |
| 07 Verification | 1:19 | 5 |
| 08 Packaging and Publishing | 0:58 | 4 |
| 09 Administration | 1:02 | 4 |
| 10 From Agricultural Research to an Indian Farmer's Smartphone | 3:49 | 11 |
| 11 What the Farmer Actually Sees | 2:28 | 7 |

## 3. Total duration

**1082 seconds — 18.0 minutes**, 19.9 MB total.

## 4. Screenshots

**30**, one per dashboard route, all captured authenticated against the live
production dashboard. **90 redactions** were applied in-page before any frame
reached disk.

## 5. Manuals and guides

**9 written documents**, plus **11 transcripts** and **2 diagrams**.

| File | Purpose |
|---|---|
| `README.md` | library overview and how to rebuild |
| `course-catalogue.md` | all modules, with coverage mapping |
| `quick-start.md` | thirty minutes to useful, per role |
| `source-licensing-guide.md` | the four things that are not the same; which licences clear commercial use |
| `collection-guide.md` | registration through ingestion, with the real traps |
| `verification-guide.md` | reviewing, high-risk split, conflicts, Tamil |
| `publishing-guide.md` | the five states, redistribution re-check |
| `administrator-manual.md` | first hour, roles, health, secrets |
| `troubleshooting/README.md` | real failures from this build |

Diagrams: `architecture.png` (source → Foundry → API → app → farmer, with the
verified status of each stage) and `knowledge-lifecycle.png`.

## 6. Modules that could not be demonstrated

None of the dashboard modules. All 30 routes rendered authenticated and were
captured.

## 7. Features incomplete or unavailable

Stated in the videos rather than skipped:

| Feature | State | Evidence |
|---|---|---|
| Claim extraction | **not run**, despite 35,377 sections being available | `knowledge_claims: 0` |
| Review queue | **empty** — nothing to review | `review_queue_pending: 0` |
| Knowledge packages | **none built** | `packages: 0` |
| Publishing | mechanism works, nothing published | `published_package_versions: 0` |
| Translation pipeline | **does not exist** | `has_translation_pipeline: false` |
| Cloud AI assistance | unavailable in this deployment | `cloud_ai_assistance: false` |
| Image identification | unavailable | `image_identification: false` |
| Tamil guidance content | none; only species names | 41 Tamil vernacular names, 0 Tamil documents |

## 8. Remaining manual work

1. **Record the Android app on a device.** Not done, and not simulated. `adb`
   is installed but reports zero devices, no emulator image is defined, and the
   project's `node_modules` are absent. Creating an AVD means a large system
   image download. **Human action:** define an AVD in Android Studio, run
   `npm install` then `npx expo run:android` in `android/`, and record the Ask
   screen answering a question.
2. **Run claim extraction.** 88 documents and 35,377 sections are sitting
   ready; the claim layer is the single thing standing between this corpus and
   a reviewable, publishable knowledge base.
3. **Re-record modules 05, 07 and 08 once claims exist.** They state zero counts
   truthfully; those lines go stale the moment claim extraction runs.
4. **Fix the citation fallback** (`backend/app/ai/retrieval.py`) so a missing
   PDF title does not degrade a farmer's citation to a bitstream UUID.
5. **Optional: a human voice.** Narration uses the Windows speech engine. The
   transcripts in `transcripts/` are ready to read if you prefer a human track;
   the `.srt` files already match the script word for word.

## 9. Paths

```
docs/training/
  README.md  course-catalogue.md  quick-start.md
  source-licensing-guide.md  collection-guide.md
  verification-guide.md  publishing-guide.md
  administrator-manual.md  COURSE_COMPLETION_REPORT.md
  troubleshooting/README.md
  videos/          01..11 .mp4 + .srt   (11 videos, 18.0 min)
  screenshots/     30 .png + _capture-report.json
  workflow-diagrams/ architecture.png, knowledge-lifecycle.png
  transcripts/     11 .md
  modules/         11 .json  (edit these, then rebuild)
  build/           make_video.py, make_diagrams.py
```

## 10. Recommended learning order

1. **01 Introduction** — the one rule, and why screens block you
2. **02 Data Sources** — permissions govern everything downstream
3. **10 End to end** — the whole journey, including what is missing
4. Your own role's module: collector 03+04, permission officer 02,
   reviewer 07, publisher 08, administrator 09, product/support 11
5. **troubleshooting/README.md** — before your first bad afternoon

---

# Source-to-farmer acceptance

Required stage-by-stage statement, with the evidence each rests on.

| # | Stage | Status | Evidence |
|---|---|---|---|
| 1 | **Source collection** | **PASS** | 13 sources registered with permission records; 145 CGSpace items licence-verified individually (144 CC-BY-4.0, 1 CC-BY-3.0); 654 items excluded for no licence, all-rights-reserved, non-commercial or share-alike |
| 2 | **Document upload and ingestion** | **PASS** | 244 documents registered; 99 CC-BY PDFs submitted and fetched through the repository's sanctioned API; audit log records `document.fetched` with byte counts and `storage.object_stored` into the `source-documents` bucket |
| 3 | **Knowledge extraction** | **PASS** | **88 documents extracted, 35,377 sections** with page numbers; auto-classified into 20 categories (crop cultivation 75, soil science 45, soil nutrients 42, seeds and varieties 41, crop protection 37, irrigation 36, livestock 28); one audited extraction recorded 49,159 characters, 153 sections, quality 0.88. 16 documents failed on HTTP 502 under sustained load, not on content or permission |
| 4 | **Evidence and verification** | **PARTIAL** | Sections carry document, page and source provenance, and citations resolve. Structured claims: **0**. The evidence layer exists; the claim layer has not been populated |
| 5 | **Human approval** | **BLOCKED** | Review queue empty because there are no claims. Role split verified: `subject_matter_reviewer` holds high-risk approval and `admin` deliberately does not |
| 6 | **Knowledge packaging** | **PASS (empty)** | `/api/v1/packages` returns 200 with `count: 0` and an honest note that this is correct until a source records redistribution permission and content is approved |
| 7 | **Publishing** | **PASS (empty)** | Publishing endpoints reachable; `published_package_versions: 0` |
| 8 | **Backend delivery** | **PASS** | `/mobile/version`, `/mobile/sources`, `/mobile/languages` all 200 without authentication; 15 languages reported, Tamil present |
| 9 | **Android app consumption** | **PARTIAL** | The app's three endpoints verified live. `/mobile/ask` returns real citations from the ingested PDFs; a chilli anthracnose question returned 6 citations and found the correct paper. `mode: extractive`, `generated: false`. **Not verified on a device:** no device, no emulator image, dependencies not installed |
| 10 | **Farmer-facing workflow** | **PARTIAL** | The chain from a CC-BY research PDF to a cited answer on the farmer endpoint is proven end to end. Not proven: the on-screen experience. Two known weaknesses — the corpus is English only, and where a PDF has no title metadata the citation label falls back to a raw bitstream URL, which defeats attribution for exactly the documents whose metadata is weakest |

## What this course can honestly claim

A new team member can learn every dashboard module, the permission model, the
review split, the publishing states and the farmer-delivery path, from real
screens and real numbers.

## What it cannot

It cannot show a farmer reading approved advice on a phone, because no advice
has been approved and no package published. The last two links of the chain are
demonstrated at the API, not on a device. That is stated in module 10 rather
than glossed.
