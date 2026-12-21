# Practice exercise — four real claims

Four genuine candidate claims pulled from the live review queue on
21 December 2026. **Nothing was approved, rejected or modified to produce
this.** Read each one, decide before reading the answer, then compare.

You can find all four yourself: **Review Queue** → paste a distinctive phrase
into **SEARCH CLAIMS**.

---

## Claim 1 — looks valid

> **Statement:** "Historically, the incidence of this pathogen in Tamil Nadu
> was minimal, but its occurrence has recently been reported in major tomato
> and eggplant-growing regions of the state."
>
> **Type:** `disease_description` **Risk:** low **Crop:** tomato
> **Region:** tamil nadu **Page:** 2
> **Citation:** CGIAR, page 2

**Decide: verify the evidence, detach it, or escalate?**

<details><summary>Answer</summary>

**Verify the evidence, if page 2 says this.** This is the best shape a
candidate takes: a real sentence, a named crop, a named region directly
relevant to Namakkal, low risk, and a page to check.

Two things to notice before you tick it off:

1. **"this pathogen"** — which one? The sentence depends on the paragraph
   above it. Open page 2. If the pathogen is not identifiable from the cited
   page, the claim is not usable on its own, however true it is.
2. **The citation reads "CGIAR, page 2"** with no title. That happens when the
   PDF carries no title metadata — about 25% of them. You can still trace it
   via the source URL, but the farmer-facing citation is weaker.

It also carries no date qualifier. "Recently" in a paper from 2019 means
something different in 2026.
</details>

---

## Claim 2 — incomplete and context-dependent

> **Statement:** "The remains of the total doses of fertilizers for the top
> dressing (200 kg Nitrogen: 62.5 kg Phosphorus: 250 kg Potassium/ha) were
> applied in 5–6 split doses through fertigation."
>
> **Type:** `nutrient_requirement` **Risk:** high **Crop:** none
> **Region:** none **Page:** 5
> **Citation:** CGIAR — Evaluation of Integrated Pest and Disease Management
> Combinations against Major Insect Pests

**Decide.**

<details><summary>Answer</summary>

**Do not treat this as a recommendation. Escalate, or detach.**

The numbers are precise and the temptation is to take them at face value. The
problem is everything the sentence does not say:

- **No crop.** 200 kg N/ha is a plausible rate for one crop and a serious
  over-application for another.
- **No region, no soil type.** Fertiliser rates are soil-specific.
- **"The remains of the total doses"** — this is a *fraction* of the total, and
  the sentence does not say what the total was. Reading these figures as the
  full dose would overstate it.
- It is **describing an experiment's method**, not recommending a practice.

This is the most dangerous category in the queue: specific, numeric,
authoritative-sounding, and missing the context that makes the numbers mean
anything. Flagged high risk, correctly.
</details>

---

## Claim 3 — generic fragment

> **Statement:** "keeping ≈25 cm of anchored crop residues."
>
> **Type:** `observation` **Risk:** high **Crop:** none **Region:** none
> **Page:** 3

**Decide.**

<details><summary>Answer</summary>

**Detach it. It is a sentence fragment, not a claim.**

It has no subject and no verb. It is half of a sentence about conservation
tillage, and alone it tells a farmer nothing.

**It also shows you a system defect.** It is flagged *high risk, requires a
subject-matter expert* — because the word **"residue"** is in the high-risk
vocabulary, which was meant to catch *chemical residue* and *withholding
periods*. Here it matched **crop residues**: plant matter left on a field.

**10 of the 59 high-risk items (17%) are flagged for exactly this reason.** So
when you work the expert queue, expect roughly one in six to be harmless
agronomy about mulch and stubble. Recorded in `ADMIN_WORKFLOW_GAPS.md` as
Gap 8.
</details>

---

## Claim 4 — genuinely high risk

> **Statement:** "The damage caused by invasive insect pests, bacterial wilt
> during the rainy season, and viral diseases are major yield-limiting
> factors, and the farmers mostly depend on calendar-based insecticide
> applications for insect pest and disease management in tomatoes."
>
> **Type:** `disease_description` **Risk:** high **Crop:** tomato
> **Region:** none **Page:** 1
> **Citation:** CGIAR — Evaluation of Integrated Pest and Disease Management
> Combinations against Major Insect Pests

**Decide.**

<details><summary>Answer</summary>

**Escalate to a subject-matter reviewer — and notice it is not advice.**

Read it carefully. It says farmers *currently* depend on calendar-based
insecticide spraying. That is a description of existing practice, very probably
written as the problem the paper goes on to solve.

Approving it as guidance would tell farmers to do the thing the authors were
arguing against. The claim is true and the recommendation it implies is the
opposite of the source's point.

This is why "does the cited page support it?" is not enough on its own. You
also have to ask **"what was the author arguing?"**

Correctly flagged high risk (`insecticide`), correctly routed to an expert, and
a good example of why the administrator role deliberately cannot clear these.
</details>

---

## What the four teach

| Claim | Lesson |
|---|---|
| 1 | Even a good claim may depend on its surrounding paragraph. Open the page. |
| 2 | Precise numbers without crop, soil or region are not a recommendation. |
| 3 | Fragments are not claims — and the risk flag has a known false positive. |
| 4 | A true sentence can imply false advice. Ask what the author was arguing. |

**Across 1,000 sampled claims: 40% are the generic `observation` type, 30% name
a crop, 5% name a region.** Expect to reject or detach a large share. That is
the review stage working, not failing.

---

## Try it safely

Nothing in this exercise requires you to change anything. To practise without
risk:

1. Open **Review Queue**.
2. Click any claim. Read the statement and the evidence panel.
3. Open the source URL and find the cited page.
4. Decide in your head, or write it in a notebook.
5. **Do not press anything** until you have done this twenty times.

When you are ready to act for real, start on the **Documents** page instead —
approving an extraction is the decision that actually matters today, and it is
easier to judge: *does the extracted text match the source?*
