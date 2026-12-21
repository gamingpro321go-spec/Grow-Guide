# Publishing guide

## Five words that are not synonyms

| State | Means | Who caused it |
|---|---|---|
| **extracted** | text was read from a document | the machine |
| **reviewed** | a person looked at it | a reviewer |
| **approved** | a person accepted it | a reviewer, or a subject-matter reviewer for high risk |
| **packaged** | bundled into a versioned package | a publisher |
| **published** | live to farmers | a publisher |

Only the last one reaches a field. Someone will eventually tell you a claim is
"in the app" when it is merely extracted. This table is the answer.

## Publishing

1. Assemble the package and **read what is in it.** Unapproved claims cannot be
   included; if something you expected is missing, it is still in review.
2. **Confirm every source grants `redistribute`.** Approved internally and
   cleared for republishing are different questions, and only one is about
   copyright.
3. Carry the attribution text each licence requires.
4. Publish, then confirm the app actually receives it.

## Versions, and getting content back

Packages are versioned, so a release is traceable and withdrawable. Withdrawal
exists because mistakes happen and you need a way to pull something back.

## How a farmer gets new knowledge

| Path | How it updates | Needs an app update? |
|---|---|---|
| Online answers | immediately, on the next question | no |
| Offline packages | install a newer package file | no |

The version endpoint declares schema compatibility, so an older app can be told
a package is too new for it rather than failing strangely.

## Current state

At the time this course was built: **zero packages published.**
`/api/v1/packages` returns 200 with an empty list and a note explaining that
this is the correct state until a source records redistribution permission and
content is approved. The mechanism works; it has nothing to carry yet.
