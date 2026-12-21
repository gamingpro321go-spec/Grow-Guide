# Knowledge verification guide

Everything downstream inherits whatever passes through this stage. It is
supposed to be slow.

## Reviewing one claim

1. Read the claim.
2. **Open its source passage.** Confirm the source actually says this.
3. Check Conflicts for anything contradicting it.
4. Judge the risk.
5. Approve, reject with a reason, or send it back for more evidence.

The reason is not paperwork. It is what the next person reads.

## What counts as high risk

Anything that can damage a crop, harm an animal, or harm a person:

- pesticide and chemical doses, and any combination of chemicals
- fertiliser quantities
- veterinary and animal-health guidance
- anything irreversible at field scale

High-risk claims can only be approved by a `subject_matter_reviewer`. **The
administrator deliberately cannot approve them.** No single account, however
senior, can put a dosage in front of a farmer alone.

That split only protects anyone if a second qualified person actually occupies
the other side of it. If you are running Foundry alone, recruit that person
before publishing dosage guidance.

## Conflicts

Two sources disagreeing is normal and valuable. It is not an error to fix.

- **Never average two recommendations.** The midpoint between two correct
  regional doses is not a correct dose.
- **Never merge regional guidance into one national answer.** One state's
  sowing window is not valid across India.
- Resolve with evidence, or mark it genuinely contested and keep both.

## Duplicates

The same knowledge arriving from two documents. **Merge rather than delete**,
so both provenance trails survive. Two independent sources agreeing is exactly
the corroboration you want to be able to show later.

## Language

Language Management is a coverage report, not a translation engine. The
platform has **no translation pipeline** (`has_translation_pipeline: false`),
so content in Tamil can only come from sources that already publish in Tamil.

Check Tamil visually. Tamil vowel signs and the virama are combining marks, and
naive text cleaning strips them: நெल் (rice) becomes ந ல, which is not a word.
If Tamil text contains unexpected spaces, suspect the pipeline, not the source.

Do not invent Tamil technical terminology. If no authorised Tamil version
exists, record that a translation is needed rather than claiming bilingual
coverage.
