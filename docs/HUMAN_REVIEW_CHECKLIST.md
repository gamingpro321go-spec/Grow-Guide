# Human review checklist

Print this. Work down it for every item. If you cannot answer a question,
that is itself an answer: do not approve.

---

## A. Approving a document extraction

**Where:** Documents → click a document → *Extraction review* panel at the
bottom.

### Before you read the text

- [ ] **Provenance → PERMISSION AT EXTRACTION** — does it cover what you
      intend? `discovery_allowed` means metadata only; nothing in the text may
      be used.
- [ ] **Provenance → LICENCE** — is a real licence named? "Other", "None", or
      a bare copyright notice is not a grant.
- [ ] **Provenance → ATTRIBUTION** — is there a credit line? It must travel
      with anything published.
- [ ] **Metadata → SCANNED / OCR APPLIED** — if OCR ran, expect errors and
      check harder.
- [ ] **Metadata → QUALITY** — below about 0.5, read more pages than usual.

### Reading the text

- [ ] Open the original document at its source URL.
- [ ] Pick **at least two pages at random** and compare them with the
      extracted sections.
- [ ] Is anything truncated mid-sentence, or repeated?
- [ ] Are numbers and units intact? `120 kg/ha` must not have become `120`.
- [ ] Is it the document the metadata claims it is?
- [ ] Is the content agricultural at all?

### Deciding

- [ ] Write in the notes box **what you actually checked** — which pages, what
      you compared. Not "looks fine".
- [ ] **Approve extraction** only if the extraction is faithful.
- [ ] **Reject** if garbled, wrong document, failed OCR, or off-topic.
- [ ] Open **Audit Logs** and confirm your decision is recorded against your
      account.

---

## B. Verifying the evidence behind a claim

**Where:** Review Queue → click a claim → right-hand panel.

### Is it a claim at all?

- [ ] Does it read as a **statement**, or is it a table fragment like
      `50 ppm CuSO4 21.58a-d 25.98abc`? Table rows are not knowledge — detach
      or reject.
- [ ] Is it a **recommendation**, or methodology? *"The experiment was
      conducted in a 38-year-old trial"* describes a study, not advice.

### Does the evidence hold?

- [ ] Open the cited page. **Does it actually say this?**
- [ ] Is the quoted excerpt genuinely from that page?
- [ ] Does the citation name a publisher and, ideally, a title?
- [ ] Is there more than one independent source? Two agreeing sources is
      corroboration; one is a single point of failure.

### Context — the part that gets people hurt

- [ ] **Crop** — named? If not, what is this advice *for*?
- [ ] **Region** — named? **A recommendation from one state is not valid
      across India.**
- [ ] **Season** — kharif, rabi, summer? Timing changes everything.
- [ ] **Growth stage** — seedling and flowering need different things.
- [ ] **Soil type** — a rate for sandy loam is not a rate for clay.
- [ ] **Units** — exactly as the source wrote them. A range (`80-120`) must
      stay a range.
- [ ] **Date** — how old is the source? Products get banned.

### Deciding

- [ ] Mark evidence verified **only** if you opened the page and it supports
      the claim.
- [ ] Write what you checked in the *"What you checked"* box.
- [ ] **Detach** evidence that does not support the claim.
- [ ] If the claim is high risk, stop — see `HIGH_RISK_CLAIM_REVIEW_GUIDE.md`.

---

## C. Red flags — stop and escalate

- A dose, concentration or spray interval of any kind.
- A chemical or trade product name.
- Veterinary or animal-health instruction.
- A recommendation with **no crop** and **no region**.
- A source older than roughly ten years giving a chemical recommendation.
- Two sources giving different numbers for the same thing — that is a
  **conflict**, not a choice. Record it; do not pick one.
- Anything you would not personally defend to a farmer who lost a crop
  following it.
