# Verification

*The stage that protects farmers*  
Track: Foundry Operations

## Opening

Everything downstream inherits whatever passes through here, which is why this stage is deliberately slow.

## 1. Review Queue

Claims waiting for a human decision. Read the claim, open its source passage, and confirm the source actually supports it before approving anything.

On screen:

- Approve, reject with a reason, or request more evidence
- The reason matters: it is what the next person reads
- Decisions are written to the audit log

## 2. High risk needs a different person

Anything about dosage, chemicals, animal health, or anything that could damage a crop or harm a person is high risk. An ordinary reviewer cannot approve it, and neither can the administrator. That is not an oversight.

On screen:

- Only a subject matter reviewer holds that capability
- The admin role deliberately lacks it
- No single account can push a dosage to farmers alone

> The split only protects anyone if a second qualified person actually occupies the other side of it.

## 3. Conflicts and duplicates

Conflicts are where two sources disagree, for example on different dosages or sowing windows. Keep them separate and flag them. Duplicates are the same knowledge arriving twice; merge rather than delete, so both sources stay recorded.

On screen:

- Never average two conflicting recommendations
- Never combine regional recommendations into one universal answer
- Merging preserves both provenance trails

> One state's cultivation recommendation is not automatically valid across India.

## 4. Language Management

This screen reports language coverage. It is a coverage report, not a translation engine. This platform has no translation pipeline, so Tamil content can only come from sources that already publish in Tamil.

On screen:

- Counts of documents and claims per language
- Tamil vernacular names exist from the species import
- has_translation_pipeline is false

> Check Tamil output visually. Tamil vowel signs are fragile under naive text processing.
