# Admin workflow gaps

What is missing from the approval workflow, found by inspecting the running
system on 21 December 2026. Nothing here was changed — this document only
reports.

---

## Gap 1 — There is no way to approve a claim *(critical)*

**What is missing:** no API endpoint and no dashboard control sets a knowledge
claim's `verification_status`.

**Evidence:**

- `ClaimUpdateRequest` (the body of `PATCH /claims/{id}`) accepts `statement`,
  `claim_type`, `crop_name`, `variety_name`, `region`, `season`, `soil_type`,
  `climate`, `growth_stage`, the value fields, `evidence_class`, `risk_level`
  and `change_reason`. **`verification_status` is not among them.**
- Searching the backend for anything that assigns
  `KnowledgeClaim.verification_status` returns only reads, filters and
  serialisation — no writes.
- Review endpoints exist for documents, evidence, graph entities, graph
  relationships, images and research studies. **There is none for claims.**

**Impact:**

- `approved_claims` on Overview is permanently **0**. Nothing can set the value
  it counts.
- `claim_readiness` lists *"the claim itself human-reviewed or expert-verified"*
  as a publish blocker, and that blocker can never be cleared. Every one of the
  1,264 claims is permanently unpublishable by that route.
- The `subject_matter_reviewer` role has nothing to act on for claims.

**What it would take:** an endpoint such as `POST /claims/{id}/review`
accepting `{approved, notes, expert}`, which sets `verification_status`,
`reviewed_by_id`, `reviewed_at`, writes an audit record, and **refuses when the
claim is high risk and the reviewer lacks the subject-matter capability.**

---

## Gap 2 — The review queue has no screen

**What is missing:** `GET /api/v1/claims/review-queue` returns the queue
ordered by priority, with high-risk items first and a
`requires_subject_matter_expert` flag. **No dashboard page calls it.**

**Impact:** the sidebar's **Review Queue** page shows claims in list order, so
a reviewer sees whatever comes first rather than the 59 safety-critical items.
The prioritisation exists and is invisible.

**What it would take:** point the existing Review Queue page at the endpoint,
and show the expert flag and priority.

---

## Gap 3 — Reviewers cannot be assigned work

**What is missing:** `review_queue.assigned_to_id` exists in the database. No
endpoint or screen sets it.

**Impact:** with 1,264 items and several reviewers, there is no way to divide
the work or to see who is responsible for what. Two people will review the same
claim and nobody will review the rest.

---

## Gap 4 — Document approval has no bulk path

**What is missing:** `POST /documents/{id}/review` handles one document. There
is no multi-select in the Documents list.

**Impact:** 91 extracted documents means 91 individual page visits. This is
survivable now and will not be at 1,000.

**Note:** bulk approval is also a safety risk. If it is built, it should
require per-document notes, or be limited to rejection.

---

## Gap 5 — Nothing enforces the expert gate on claims

**What is missing:** `requires_subject_matter_expert` is set correctly on queue
items, but because no claim-approval endpoint exists, nothing ever checks it.

**Impact:** none today — the gate guards a door that cannot be opened. It
becomes critical the moment Gap 1 is closed. **Whoever implements claim
approval must enforce this flag**, or the system will let an ordinary reviewer
approve a pesticide dose.

---

## Gap 6 — Conflict and duplicate detection has not been exercised

**Observed:** `open_conflicts: 0` and `duplicate_candidates: 0` across 1,264
claims drawn from 91 documents in one subject area.

**Impact:** zero conflicts across a corpus that certainly contains disagreeing
fertiliser rates suggests the detectors have not run over these claims, rather
than that the corpus is unanimous. Conflict detection is a safety control, so a
quiet zero should not be read as a clean bill of health.

**What it would take:** confirm whether detection runs on claim creation; if
not, run it over the existing claims and report.

---

## Gap 7 — Extraction quality is mixed, and review cost reflects that

**Observed**, across 1,000 sampled claims:

| | |
|---|---|
| Generic `observation` type | **405 (40%)** |
| Crop named | 301 (30%) |
| Region named | 53 (5%) |
| Page number present | 1,000 (100%) |
| Bare-URL citations | **0** |

Visible examples include table fragments such as
`50 ppm CuSO4 21.58a-d 25.98abc 32.47abc` and methodology sentences, neither of
which is agricultural advice.

**Impact:** a reviewer will reject a large fraction. That is the correct outcome
for candidates, but it means the queue is longer than the useful content in it.

**What would help:** deprioritise the generic `observation` type below
classified claims so reviewers meet the useful ones first, and consider
rejecting table-shaped text at extraction time.

## Gap 8 — The high-risk flag has a false positive on "residue"

**Observed:** of the 59 claims flagged high risk and routed to a
subject-matter reviewer, **10 (17%) were flagged solely because the word
"residue" appears in them** — matching *crop residues*, meaning plant matter
left on a field, not chemical residue.

Examples now sitting in the expert queue:

- "keeping ~25 cm of anchored crop residues."
- "In ZT, retaining rice residue of 5.0 Mg ha-1 decreased the weed dry biomass
  in wheat by 23.4-30..."
- "Mulching crop residues might be a compelling reason for the observed
  reduction in weed density"

None involves a chemical.

**Full breakdown of what triggers the flag across all 59:**

| Trigger | Count | Legitimate? |
|---|---|---|
| spray | 14 | yes |
| drench | 13 | yes — soil drench is a chemical application |
| **residue** | **10** | **no — matches crop residues** |
| a.i. | 9 | yes — active ingredient |
| dose | 7 | yes |
| insecticide | 3 | yes |
| pesticide | 3 | yes |
| toxic / fungicide / herbicide | 3 | yes |

**Impact:** the expert queue is roughly one-sixth larger than it needs to be.
Subject-matter reviewers are the scarcest resource in this system, and their
time is being spent on mulch.

It errs in the safe direction — over-flagging, not under-flagging — so this is
a cost problem, not a safety problem.

**What it would take:** require "residue" to co-occur with chemical context, or
replace the bare word with "pesticide residue", "chemical residue" and
"residue limit". The term is in `_HIGH_RISK` in
`backend/app/knowledge/claims.py`.

**Not changed here**, as instructed: reported, not silently fixed.

---

## Summary

| Gap | Severity | Blocks farmers today? |
|---|---|---|
| 1. No claim approval | **critical** | yes — claims can never be published |
| 2. Queue not shown in the UI | high | no, but high-risk items are buried |
| 3. No reviewer assignment | medium | no |
| 4. No bulk document approval | low | no |
| 5. Expert gate unenforced | **critical once Gap 1 is closed** | no |
| 6. Conflict detection unverified | high | unknown, which is the problem |
| 7. Mixed extraction quality | medium | no, but it costs reviewer time |
| 8. "residue" false positive | medium | no — costs scarce expert time |

**The one thing that does work end to end today:** approving a *document* on
the Documents page, which is what makes it eligible for packaging and
publishing. That path is complete and was verified in the live dashboard.
