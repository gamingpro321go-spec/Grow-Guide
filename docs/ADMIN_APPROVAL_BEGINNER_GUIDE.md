# Approving knowledge in GrowGuide Foundry — beginner's guide

Written from the live production dashboard on 21 December 2026. Every page
name, button name and behaviour below was checked against the running system.
Where something does not exist, this guide says so instead of inventing it.

Dashboard: <https://grow-guide-mauve.vercel.app/login>

---

## The 60-second version

**The thing that actually gates publishing is approving a *document*, not a
claim.**

> Documents → open a document → read the extracted text → **Approve extraction**

The dashboard says this itself, on the document page:

> *"Approval is what makes this document eligible to become published
> knowledge."*

Claim-level approval **does not exist yet** in this system. See
[§8](#8-what-you-cannot-do-yet) — it is not something you are missing.

---

## 1. Logging in

1. Open <https://grow-guide-mauve.vercel.app/login>.
2. Under the password box, the screen prints the API address it is using. It
   must read `https://growguide-api-9fii.onrender.com` — note **two i's** in
   `9fii`. If it reads anything else, stop and fix that first; nothing will
   work.
3. Enter your administrator email and password.
4. Press **Sign in**.

**If it says "Waking the server — attempt 2 of 4":** normal. The backend sleeps
when idle and takes up to a minute to wake. It continues on its own.

**If it says "That email and password combination was not accepted":** the
server answered and rejected the password. It is not a network problem.

**Confirm it worked:** you land on **Overview**, and your email and the word
`Admin` appear in the top right.

---

## 2. Finding work to do

The left sidebar is the pipeline, top to bottom. Two entries matter for
approval:

| Sidebar entry | Page title | What it is for |
|---|---|---|
| **Documents** | Documents | **approving extractions — this is the one that matters** |
| **Review Queue** | Evidence Review | checking the evidence behind individual claims |

Open **Overview** first. The counts are live, queried on every request.

---

## 3. Approving a document — the main workflow

### 3.1 Open a document

1. Click **Documents** in the sidebar.
2. Click any document in the list.

You land on the document page. The top shows the title, its source URL, a
status pill (e.g. **Extracted**), and three buttons: **Re-fetch**,
**Re-extract**, and the status.

### 3.2 Read the three panels

**Document metadata** (left) — the facts about the file:

| Field | What it tells you |
|---|---|
| SOURCE / INSTITUTION | who published it |
| AUTHOR / PUBLISHED | who wrote it, and when |
| PAGES / SECTIONS / WORDS | how much was extracted |
| QUALITY | extraction quality, 0 to 1 |
| SCANNED / OCR APPLIED | whether text was read by OCR, which is less reliable |
| SHA-256 | fingerprint of the exact file |

**Provenance** (right) — the rights position:

| Field | What it tells you |
|---|---|
| PERMISSION AT EXTRACTION | what was permitted *when the text was taken* |
| LICENCE | the licence verified for this item |
| ATTRIBUTION | the credit line that must travel with the content |

**Classification** (right) — the subjects detected, each with a confidence
score, e.g. `Agriculture 1.00`, `Irrigation 0.46`, `Horticulture 0.42`.

### 3.3 Check the extracted sections

Scroll down. The extracted sections are listed with their page numbers. Your
job is to spot-check: **does the extracted text match what the source document
actually says?**

You are not judging whether the agronomy is correct here. You are judging
whether the extraction is faithful.

### 3.4 Decide

At the bottom is the **Extraction review** panel:

> *"Check the extracted sections against the original source before approving.
> Approval is what makes this document eligible to become published
> knowledge."*

1. Type into the notes box — labelled *"Review notes — what you checked, and
   anything the extractor got wrong."* Write what you actually checked. In six
   months this is the only record of why you approved it.
2. Click **Approve extraction** or **Reject**.

**What happens next:** the document's status becomes `approved` (or
`rejected`), your identity and the timestamp are recorded, and the decision is
written to the audit log. An approved document becomes eligible for packaging.

**Confirm it worked:** the status pill at the top changes, and the decision
appears in **Audit Logs** with your account against it.

### 3.5 When to reject

Reject when:

- the text is garbled, truncated, or clearly from the wrong document
- it is a scanned file where OCR produced nonsense
- the content is not agricultural
- the provenance panel shows a permission that does not cover what you intend

Rejecting is not a failure. It keeps bad extractions out of the knowledge base.

---

## 4. Checking the evidence behind a claim

Click **Review Queue** in the sidebar. The page is titled **Evidence Review**
and opens with six counters:

| Counter | Meaning |
|---|---|
| CLAIMS | total candidate claims |
| ACTIVE EVIDENCE | pieces of evidence currently attached |
| AWAITING REVIEW | claims no person has verified |
| NO EVIDENCE | claims with nothing behind them — these must never be published |
| OPEN CONFLICTS | claims where sources disagree |
| DETACHED | evidence that was removed from a claim |

Below that: a **SEARCH CLAIMS** box (*"Statement or crop"*) and a checkbox,
**Only claims with no evidence**.

1. Click a claim in the left-hand list. Each shows a **Machine extracted**
   badge and how many pieces of evidence it has.
2. The right panel fills in. Before you click one it says *"Select a claim —
   Choose a claim on the left to review its evidence, conflicts and revision
   history."*
3. The panel has three tabs: **Claims**, **Conflicts**, **Revision history**.

For each piece of evidence you can see the citation, the page number and the
quoted passage, and you can:

- **mark the evidence verified**, with a note (the box is labelled *"What you
  checked"*), and optionally flag it as an expert check;
- **detach** the evidence if it does not actually support the claim.

**Important:** this verifies the *evidence*. It does **not** approve the claim.
There is no claim approval control, here or anywhere else — see §8.

---

## 5. Reading a claim critically

When you open a claim, check these in order:

1. **Is it even a statement?** Many candidates are table fragments, e.g.
   `50 ppm CuSO4 21.58a-d 25.98abc 32.47abc`. That is a row of statistics, not
   advice. Reject or detach — it is not usable knowledge.
2. **Does the cited page actually say it?** Open the source document and look
   at that page. This is the whole point of the exercise.
3. **Is the number intact?** The system stores the value exactly as written.
   `80-120 kg/ha` is a *range*, not a number. If a claim has silently become
   one end of the range, that is a defect.
4. **Does it say which crop?** About 30% of candidates name a crop. One that
   does not may be unusable, or may be fine in context.
5. **Does it say where?** Only about 5% name a region. **A recommendation from
   one state is not valid across India.** A dose proven in Punjab is not
   automatically right for Namakkal.
6. **Does it say when?** Season and growth stage change everything.
7. **Is it current?** Check the publication date. A 1998 pesticide
   recommendation may name a product that is now banned.

---

## 6. High-risk claims — read this twice

**59 of the current candidates are flagged high risk.** These are pesticide,
chemical, dose and veterinary statements.

**Being the administrator does not make you qualified to approve these.**
Account permissions and agricultural expertise are different things. The system
is deliberately built so that the `admin` role does **not** hold the
high-risk approval capability — that sits with `subject_matter_reviewer`.

See `HIGH_RISK_CLAIM_REVIEW_GUIDE.md` before touching any of them.

---

## 7. Publishing

Publishing is a separate role: **publisher**. The chain is:

1. Documents are **approved** (§3).
2. Their source grants **redistribution** — check the Provenance panel.
3. A package is built from approved documents and published.
4. The farmer app reads it from `/api/v1/packages`.

Full detail in `KNOWLEDGE_PUBLISHING_GUIDE.md`.

**Current state: 0 packages, 0 published versions.** Nothing has been approved
yet, so there is nothing to package.

---

## 8. What you cannot do yet

These are real gaps in the system, not things you have failed to find.

| You might expect | Reality |
|---|---|
| An **Approve claim** button | **Does not exist.** No dashboard control and no API endpoint sets a claim's `verification_status`. |
| `approved_claims` to rise | It is permanently **0**. Nothing in the codebase can set the value it counts. |
| To assign a claim to a reviewer | The database has the field; **no endpoint or screen uses it**. |
| A prioritised claim queue in the UI | The API exists (`/claims/review-queue`, high-risk first) but **no dashboard page shows it**. |

Full analysis, including impact, in `ADMIN_WORKFLOW_GAPS.md`.

**What this means practically:** today you can approve *documents*, and that is
what gates publishing. Claim-level sign-off is not available, so claim review is
currently evidence verification only.

---

## 9. Your first session — exact steps

1. Open <https://grow-guide-mauve.vercel.app/login>.
2. Check the API line says `growguide-api-9fii.onrender.com`.
3. Sign in. Wait out the "Waking the server" message if it appears.
4. Click **Overview**. Read the counts.
5. Click **Documents**. Click the first document.
6. Read **Document metadata**, then **Provenance** — confirm the licence covers
   what you intend.
7. Scroll to the extracted sections. Pick two pages at random and compare them
   against the source PDF.
8. Scroll to **Extraction review**. Type what you checked.
9. Click **Approve extraction** — or **Reject** if the extraction is wrong.
10. Click **Audit Logs**. Find your decision. That is your proof it was
    recorded.

Do that ten times and you will know the workflow.

---

## 10. Where to go next

| Document | For |
|---|---|
| `HUMAN_REVIEW_CHECKLIST.md` | a printable per-claim checklist |
| `HIGH_RISK_CLAIM_REVIEW_GUIDE.md` | before any pesticide or dose claim |
| `KNOWLEDGE_PUBLISHING_GUIDE.md` | packaging and releasing to farmers |
| `ADMIN_WORKFLOW_GAPS.md` | what is missing and what it costs you |
| `training/screenshots/admin/` | the real screens, redacted |
