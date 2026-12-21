# High-risk claim review

**59 of the current candidate claims are flagged high risk.**

These are the ones that can poison a field, kill livestock, or injure the
person spraying. Everything in this document exists because those outcomes are
real and irreversible.

---

## 1. Being the administrator does not qualify you

This needs saying plainly, because the dashboard will not stop you from
forming an opinion.

**Account permission and agricultural expertise are different things.** You own
this system. That gives you access. It does not make you a person qualified to
confirm that 2 ml/l of a named insecticide is the correct rate for chilli in
Namakkal in February.

The system is built on this distinction. The `admin` role deliberately **does
not** hold the high-risk approval capability. That sits with
`subject_matter_reviewer` — an agronomist, plant protection specialist, KVK
scientist or veterinarian, depending on the subject.

If you are also qualified in the relevant field, you should hold *both* roles
explicitly, not approve high-risk content because you happen to be the owner.

---

## 2. What counts as high risk

The system flags a claim high risk when its text contains pesticide, chemical,
dose or veterinary vocabulary. Treat all of these as high risk whether or not
the system caught them:

| Category | Why |
|---|---|
| Pesticide, insecticide, fungicide, herbicide | wrong rate damages the crop, the soil, or the applicator |
| Any **dose**, concentration or dilution | the number *is* the advice |
| Chemical **combinations** | two safe products can be unsafe together |
| Fertiliser quantities | over-application burns crops and leaches into water |
| Seed treatment | wrong chemical ruins the whole sowing |
| Veterinary medicine, vaccines, antibiotics | animal death, and residues in milk and meat |
| Pre-harvest intervals, withholding periods | this is food safety |

---

## 3. What a qualified reviewer must check

Beyond the ordinary checklist:

- [ ] **Is the product still legal in India?** Several once-standard pesticides
      are now banned. A 2009 paper is not a current recommendation.
- [ ] **Is the dose stated with its unit and its basis?** "2 ml" is meaningless.
      "2 ml/l of water" and "2 ml per litre of formulated product" are
      different instructions.
- [ ] **Does the source state the crop it was tested on?** A rate for cotton is
      not a rate for chilli.
- [ ] **Does it state the growth stage?**
- [ ] **Is there a pre-harvest interval?** If the source gives one and the
      claim omits it, the claim is dangerous even though every word in it is
      true.
- [ ] **Is the region agro-climatically comparable?**
- [ ] **Does current regulatory guidance agree?** Check CIB&RC registration for
      the crop-pest combination.
- [ ] **Would you apply this on your own field tomorrow?** If not, do not
      approve it.

---

## 4. Rules that are not negotiable

1. **Never invent a missing number.** If the source gives a range, the claim
   keeps the range. Choosing an end of it is a new recommendation that nobody
   published.
2. **Never convert units** to make a claim tidier. A conversion error in a dose
   is a poisoning.
3. **Never merge two regional recommendations** into one national answer.
4. **Never average conflicting doses.** The midpoint of two correct doses is
   not a correct dose.
5. **Never approve to clear a backlog.** An unreviewed queue is a visible
   problem; a wrongly approved dose is an invisible one.
6. **Never let an AI confidence score stand in for judgement.** Every claim in
   the queue was produced by a rules-based extractor. It measures how cleanly a
   sentence parsed, never whether the agronomy is right.

---

## 5. How to handle one, step by step

1. Review Queue → open the claim.
2. Confirm it carries pesticide, chemical, dose or veterinary content.
3. **If you are not qualified in that subject: stop.** Record what you found in
   the evidence note and leave it for a subject-matter reviewer.
4. If you are qualified: open the cited page in the source document and read
   the surrounding text, not just the sentence.
5. Work through §3 above.
6. Record your decision in the evidence note, naming the regulatory source you
   checked against.

---

## 6. Current limitation you must know about

**There is no claim-approval control in the system today.** You cannot mark a
claim approved, and neither can a subject-matter reviewer — no endpoint exists
that sets a claim's verification status.

In practice that means high-risk claims **cannot presently reach farmers**,
because nothing downstream can promote them. That is a safe failure mode, but
it is not a designed one. See `ADMIN_WORKFLOW_GAPS.md`.

When that control is built, it must be gated on the
`subject_matter_reviewer` capability, not on `admin`.
