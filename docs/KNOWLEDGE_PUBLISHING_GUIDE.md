# Publishing knowledge to farmers

What actually happens between an approved document and a farmer's phone,
checked against the running system.

---

## 1. Five words that are not synonyms

| State | Means | Who causes it |
|---|---|---|
| **extracted** | text was read out of a file | the machine |
| **reviewed** | a person looked at it | a reviewer |
| **approved** | a person accepted it | a reviewer, via **Approve extraction** |
| **packaged** | bundled into a versioned package | a publisher |
| **published** | live to farmers | a publisher |

Only the last one reaches a field.

---

## 2. What the package builder actually selects

This surprised me when I checked it, and it is the single most important fact
in this document:

**Packages are built from approved *documents*, not from approved claims.**

The builder walks source documents and excludes any where:

- `status` is not `approved` → counted as `documents_not_approved`
- the source does not grant **redistribution** → counted as
  `documents_without_redistribution`

So the chain that actually works today is:

```
document extracted
  → reviewer clicks Approve extraction        (Documents page)
  → source grants redistribution              (Provenance panel)
  → publisher builds and publishes a package  (Publishing page)
  → farmer app reads /api/v1/packages
```

Claim-level approval is a separate track, and it does not gate packaging.

---

## 3. Publishing, step by step

**Role required: `publisher`.** An administrator does not hold this
automatically.

1. Approve the documents you intend to publish (Documents → **Approve
   extraction**).
2. Confirm each one's source grants redistribution — Provenance panel,
   `PERMISSION AT EXTRACTION`. `redistribution_allowed` is what you need.
3. Go to **Knowledge Packages** in the sidebar to see what exists.
4. Go to **Publishing** to release one.
5. The server builds the package, validates it, stores it and publishes it in
   one operation. If validation fails, nothing is published — there is no
   half-written package.

**Confirm it worked:**

- **Publishing** shows the new version.
- `GET /api/v1/packages` returns it with a non-zero count.
- **Audit Logs** records the publish against your account.

---

## 4. Getting content back

Two controls exist, both on the Publishing page:

- **Rollback** — return to a previous version.
- **Unpublish** — withdraw a package.

Withdrawal exists because mistakes happen. Use it the moment you doubt
something, not after you have investigated.

---

## 5. How a farmer receives it

| Path | How it updates | Needs an app update? |
|---|---|---|
| Online answers (`/mobile/ask`) | immediately, on the next question | no |
| Offline packages | the farmer installs a newer package file | no |

The app downloads a package, verifies its SHA-256, checks the schema version,
and only then swaps it in. A package declaring an incompatible major version is
refused rather than half-read.

---

## 6. Current state, measured

| | |
|---|---|
| Documents approved | **0** |
| Packages | **0** |
| Published versions | **0** |
| `/api/v1/packages` | returns 200 with `count: 0` |

The publishing machinery works; it has nothing to carry yet. The first thing
that changes this is you approving documents on the Documents page.

---

## 7. Before you publish anything

- [ ] Every included document is **approved** by a person.
- [ ] Every source grants **redistribution** — not merely "we were allowed to
      read it".
- [ ] Attribution text is carried for each source.
- [ ] No high-risk agricultural claim is in there without a qualified
      subject-matter review.
- [ ] You can name, for every statement, the document and page it came from.

If you cannot tick all six, do not publish. An empty package is embarrassing;
a wrong one is harmful.
