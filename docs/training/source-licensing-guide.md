# Source licensing and permission guide

The single most important guide here. Get this wrong and everything downstream
is unusable, however good it looks.

## Four things that are not the same

Operators routinely collapse these. Keep them apart.

| Question | Answered by | Does **not** answer |
|---|---|---|
| May a crawler fetch this? | `robots.txt` | whether you may reuse it |
| What does the site say about use? | terms of use | what the copyright owner permits |
| Who owns it? | copyright notice | what you are allowed to do |
| What may I actually do? | **the licence** | whether a crawler is welcome |

A site can permit crawling and forbid reuse. A dataset can be openly licensed
on a site that forbids crawling. Both happened in this project.

## The five permissions

None implies another.

| Permission | Allows |
|---|---|
| `discover_metadata` | record that a page exists, with title and address |
| `extract_content` | read the text and pull claims from it |
| `derivative_use` | adapt, restructure or translate it |
| `redistribute` | pass it to farmers through the app |
| `download_images` | retain its photographs and diagrams |

**Images are always separate.** A CC BY paper routinely embeds third-party
figures under all rights reserved. Grant image permission per figure, not per
document.

## Three statuses

- **APPROVED** — a verified licence permits the intended action.
- **RESTRICTED** — some uses permitted, others not. Write the limits into scope notes.
- **PENDING** — unclear. **An unknown licence is never approval.**

## Which licences clear commercial use

GrowGuide is a commercial deployment. That rules more out than people expect.

| Licence | Commercial reuse | Verdict |
|---|---|---|
| CC0 / public domain | yes | **use** |
| CC BY | yes, with attribution | **use** |
| CC BY-SA | yes, but your adaptation must carry the same licence | **escalate** — a licensing commitment for the owner, not an engineering call |
| CC BY-NC (any) | no | **exclude** |
| CC BY-ND | no derivatives | **exclude** |
| "Copyright © X. All rights reserved" | no | **exclude** |
| No licence stated | unknown | **exclude** |
| A government logo | tells you nothing | **exclude until checked** |

## Worked example: CGSpace

CGSpace is a mixed-licence repository. The repository grants nothing; each item
carries its own `dcterms.license`. Checking items individually:

| Outcome | Count |
|---|---|
| CC-BY-4.0 / CC-BY-3.0 — accepted | **145** |
| No licence recorded | 340 |
| "Copyrighted; all rights reserved" | 139 |
| "Other" | 123 |
| Non-commercial variants | 48 |
| CC-BY-SA | 4 |

Had the repository been treated as uniformly open, 654 items with no commercial
grant would have entered the knowledge base.

## Worked example: data.gov.in

Expected to be the easiest source. It was not collectable.

`robots.txt` is exactly:

```
User-agent: *
Disallow: /
```

A blanket prohibition on automated access to the whole site. GODL-India, which
many datasets carry, genuinely does permit commercial reuse with attribution —
**so the licence was never the blocker; the crawl prohibition was.** Datasets
can still be downloaded by a person through the portal and uploaded, with each
file's own licence recorded.

## Standing restriction: TNAU

TNAU is **discovery-only** until written permission is obtained. Foundry may
record that a page exists. It must not download, extract, retain, transform or
redistribute that content.

Note that TNAU's `robots.txt` blocks only offline-copier bots and permits
general crawling. **The project restriction is stricter and governs.** Do not
reason from robots to permission.

This matters more than it looks: TNAU is the principal Tamil-language
agricultural source for Tamil Nadu, so this gap is the main blocker on Tamil
coverage.

## Recording a permission

Always record the **basis** and the **evidence URL**. A permission with no
evidence is an opinion, and in a year nobody will remember why it was granted.

Good basis: *"CC BY 4.0, verified per item from the dcterms.license field
returned by the repository's REST API, not assumed from the repository."*

Bad basis: *"Government site, should be fine."*
