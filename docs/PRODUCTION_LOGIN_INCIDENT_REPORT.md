# Production login incident

Dashboard: <https://grow-guide-mauve.vercel.app/login>
API: <https://growguide-api-9fii.onrender.com>

**Symptom.** Every login attempt failed with:

> Cannot reach the Foundry API at https://growguide-api-9fii.onrender.com. On a
> free host the first request after idle can take about 50 seconds while the
> service wakes up, so try once more. If it keeps failing, check that the
> backend is running and that this origin is allowed by its CORS settings.

This is a **second, distinct fault** from the earlier missing-`VITE_API_BASE_URL`
problem. That one is fixed: the deployed bundle contains the production API URL,
confirmed by inspecting the live asset.

---

## 1. Root cause

**A cold-start 502 from the hosting edge is indistinguishable, in the browser,
from an unreachable server — and the client treated it as one.**

The chain:

1. The free-tier service is spun down after roughly fifteen minutes idle.
2. The next request is answered **by the platform edge, not the application** —
   HTTP 502 with the host's own HTML error page.
3. That edge response carries **no `Access-Control-Allow-Origin` header**,
   because the application never saw the request and CORS headers come from the
   application.
4. The browser therefore **blocks the response** and `fetch()` **throws**.
5. The client had a single `catch` around `fetch`, so a service that was merely
   waking up produced "cannot reach the API" — and the operator was advised to
   check their network and CORS settings, neither of which was wrong.

The backend was never actually broken. It was asleep, and the client had no way
to say so.

## 2. Evidence

### The backend returns 502 during a cold start

First probes of the investigation, before anything had warmed it:

| Endpoint | Status | Time | Body |
|---|---|---|---|
| `/health` | **502** | 0.58 s | host's HTML error page (`<!DOCTYPE html>… <title>502</title>`) |
| `/health/ready` | **502** | 0.26 s | host's HTML error page |
| `/openapi.json` | **502** | 0.45 s | host's HTML error page |

Note the timings: a 502 arrives in **under a second**. This is not a slow
response that eventually succeeds — the edge refuses immediately while the
container boots. Advice to "wait 50 seconds" was therefore describing the wrong
mechanism.

Seconds later the same endpoint answered correctly, and twelve consecutive
probes over about a minute returned **200, 200, 200, 200, 200, 200, 200, 200,
200, 200, 200, 200**. The service is healthy once awake; the failure window is
the wake itself.

### Edge responses carry no CORS header — the browser-visible cause

| Response | `Access-Control-Allow-Origin` present | Served by |
|---|---|---|
| Host edge error (non-existent service, 404) | **no** (0 occurrences) | edge |
| The application's own `/health` 200 | **yes** | `x-render-origin-server: uvicorn` |

The application's responses carry the header; the edge's do not. A browser given
a cross-origin response with no such header blocks it and `fetch` rejects —
which is exactly the reported message.

### Backend health once awake

```
/health        200  {"status":"ok","service":"growguide-foundry",
                     "version":"0.2.0","environment":"production",
                     "database_dialect":"postgresql"}
/health/ready  200  {"status":"ready","database":"ok","storage":"ok"}
/openapi.json  200  137 paths
```

`/health/ready` was checked separately from `/health`, as required: the database
and storage are genuinely reachable, not merely the process.

### CORS is correctly configured

| Check | Result |
|---|---|
| Login POST with dashboard `Origin` | 401 for bad credentials, `access-control-allow-origin: https://grow-guide-mauve.vercel.app` |
| `OPTIONS` preflight, `Access-Control-Request-Headers: authorization` | **200**, `Authorization` present in `access-control-allow-headers` |
| Allowed methods | `GET, POST, PATCH, DELETE, OPTIONS` |
| Wildcard origin | **not used** |

CORS was never the fault, and nothing about it was weakened.

### Frontend configuration audit

| Check | Result |
|---|---|
| Production resolves to the correct backend | yes, verified against the live service |
| Local development still uses the Vite proxy | yes, empty base on localhost |
| `localhost` or `:8000` anywhere in production code | **none** |
| Duplicated `/api/v1` prefix | **none** — only `lib/api.js` builds request URLs; the strings in `Packages.jsx` are display-only documentation |
| Stale hardcoded API URL in another module | **none** — one occurrence, in `lib/api.js` |
| Trailing-slash handling | an explicit `VITE_API_BASE_URL` is trimmed |

## 3. Files changed

| File | Change |
|---|---|
| `apps/dashboard/src/lib/api.js` | `FailureKind` taxonomy, 502/503/504 classified as *starting*, `AbortController` timeout, 401 tagged as invalid credentials, `health()`, `awaitApiReady()` |
| `apps/dashboard/src/pages/Login.jsx` | credential-free warm-up before submitting, progress feedback, invalid-credential message |
| `apps/dashboard/src/lib/api.test.js` | new — 21 tests |
| `apps/dashboard/package.json` | `vitest`, `jsdom`, `test` script |
| `.github/workflows/ci.yml` | dashboard job now runs the tests |
| `docs/PRODUCTION_LOGIN_INCIDENT_REPORT.md` | this file |

## 4. The fix

### Distinguish the failure modes

A single catch became six named cases, so the UI can say what actually happened:

| Kind | Trigger | Transient |
|---|---|---|
| `UNREACHABLE` | `fetch` threw: DNS, TLS, offline, **or CORS rejection** | yes |
| `STARTING` | 502 / 503 / 504 — the edge answered, the app did not | yes |
| `TIMEOUT` | request exceeded its deadline | yes |
| `INVALID_CREDENTIALS` | 401 | **no** |
| `DEPENDENCY_UNAVAILABLE` | API up, database or storage not | — |
| `API_ERROR` | anything else the API reported | no |

A rejected password is a 401 and is reported as *"That email and password
combination was not accepted."* It can never surface as a network failure.

Where a CORS rejection and a genuine network failure are indistinguishable from
the browser, the message says so rather than asserting one of them.

### Warm the server before sending credentials

`awaitApiReady()` polls the unauthenticated `/health` endpoint — **up to four
attempts, four seconds apart, each with a twenty-second deadline** — and only
once it answers is the password submitted, exactly once.

Retrying the *login* would have been the obvious implementation and is the wrong
one: it means resubmitting a password the user typed once, repeatedly, without
asking. Polling a credential-free endpoint achieves the same result without
touching their credentials. A test asserts that no warm-up request carries a
body or an `Authorization` header.

The retry is bounded and stops early on any definite answer — a 404 means
something is listening, so waiting longer would not help.

### Visible progress

The login screen shows *"Waking the server — attempt 2 of 4"* while polling, so
the delay is explained rather than silent. The resolved API URL is also shown,
because a dashboard pointed at the wrong API looks identical to one with a
broken backend.

### A request deadline

Every request now runs under an `AbortController` with a 30-second timeout, so a
hanging request fails cleanly instead of appearing to do nothing.

## 5. Tests executed

### Frontend — `npx vitest run`

**21 passed**, covering every point the brief required:

| # | Requirement | Covered by |
|---|---|---|
| 1 | Production API base resolution | 3 tests |
| 2 | Local development proxy behaviour | empty base on localhost |
| 3 | No duplicated prefix | exactly one `/api/v1`; `/health` unprefixed |
| 4 | CORS preflight | verified live against production (below) |
| 5 | Login request handling | form encoding, URL, method |
| 6 | Invalid credentials | 401 → `INVALID_CREDENTIALS`, never "cannot reach" |
| 7 | Backend unavailable | thrown `fetch` → `UNREACHABLE` |
| 8 | Cold start and timeout | 502/503/504 → `STARTING`; abort → `TIMEOUT`; bounded retry |
| 9 | Token persistence | stored, then sent as `Bearer` |
| 10 | Authenticated requests after login | header present; absent when signed out |

### Other gates

| Check | Command | Result |
|---|---|---|
| Ruff | `ruff check .` | **All checks passed** |
| Dependency consistency | `pip check` | **No broken requirements** |
| Dashboard build | `npm run build` | **clean** |
| Secret scan | CI pattern over the tree | **clean** |
| `ADMIN_PASSWORD.txt` | `git check-ignore` | **ignored**, never staged |

### Backend suite

`pytest` — **1362 passed, 2 deselected**, 17 warnings, in 650 s (exit 0).

## 6. CI and commits

**Candidate commit: `f254451`** — "Tell a waking backend apart from an
unreachable one at login", on `feat/knowledge-platform`, then fast-forwarded to
`main`. Because the merge was a fast-forward, the commit running in production is
byte-for-byte the commit CI tested; no merge commit intervened.

CI run **50758079093**, on `f254451`, **conclusion: success**. Every job and
every step:

| Job | Result | Steps |
|---|---|---|
| Backend (ruff + pytest) | **success** | Install, Lint, Migrations apply cleanly from scratch, Tests — all success |
| Dashboard (production build) | **success** | Install, **Tests**, Build, bundle secret check — all success |
| Secret scan | **success** | working-tree credential scan, keystore/env-file refusal |
| Android (lint) | **success** | Install, ESLint |

The Dashboard job's **Tests** step is new in this commit, so the 21 login tests
ran in CI, not only locally.

A second run of the same commit, triggered by the push to `main`, was
**cancelled** by the workflow's concurrency group when the documentation commit
landed seconds later. That is expected and not a failure: the identical tree had
already passed on the branch run above. The documentation commit `92425fe`,
which is the current `main`, then ran CI to completion on both branches —
**success** on `main` (run 50762042223) and on `feat/knowledge-platform` (run
50762069261). So the released `main` has a green run of its own.

The complete diff was inspected before merging: 7 files, +2953 / −63. Of those
insertions, 2220 are `package-lock.json` (the vitest and jsdom dev-dependency
trees) and 311 are the new test file. The production-code change is 175 lines in
`api.js` and 49 in `Login.jsx`.

## 7. Deployment status

| | |
|---|---|
| `main` | `f254451` (fast-forward from `ee980d3`) |
| Backend API | `/health` reports `environment: production`, `database_dialect: postgresql`; `/health/ready` reports database **ok** and storage **ok** |
| Backend change in this commit | **none** — the fix is entirely in the dashboard, so no backend redeploy is required |
| Dashboard | rebuilt and published from `f254451` by Vercel on push to `main`, confirmed by fetching the live bundle and finding the new cold-start message in it |

Render's own dashboard, deployment history and logs could not be read from this
environment; see §9. The backend state above is what the running service itself
reports over HTTPS.

## 8. Real browser login verification

### What was verified

**The deployed bundle is the fixed one.** The live dashboard serves
`assets/index-eqXKy50O.js`, and that file contains the correct API host plus
every string introduced by this fix:

| String in the live bundle | Present |
|---|---|
| `growguide-api-9fii.onrender.com` | yes |
| "is starting up and is not ready" (cold start) | yes |
| "did not answer within" (timeout) | yes |
| "Waking the server" (progress panel) | yes |
| "was not accepted" (invalid credentials) | yes |
| "unreachable or its response was" (blocked or unreachable) | yes |

So the fix is in production, not merely in the repository.

**A real login succeeds against production.** Performed over HTTPS with the
dashboard's exact `Origin` header, using the stored administrator credentials,
after the deployment:

| Step | Result |
|---|---|
| `GET /health` | **200** — `environment: production`, `database_dialect: postgresql` |
| `GET /health/ready` | **200** — database **ok**, storage **ok** |
| `POST /auth/login`, wrong password | **401**, with `access-control-allow-origin: https://grow-guide-mauve.vercel.app` |
| `OPTIONS /auth/login` preflight | **200**, `Authorization` among the allowed headers |
| `POST /auth/login`, real credentials | **200**, access token issued |
| `GET /auth/me` | **200** |
| `GET /overview` | **200** |
| `GET /users/roles` | **200** |
| `GET /graph/statistics` | **200** |
| `GET /ai/configuration` | **200** |
| `GET /auth/me` with **no** token | **401** |
| `GET /auth/me` with an **invalid** token | **401** |

The last two confirm authentication is still mandatory: nothing in this fix
weakened it, and CORS remains restricted to the one approved origin rather than
a wildcard.

### What was NOT verified

**No click-through in a real browser.** The Claude browser extension is not
connected in this environment — `list_connected_browsers` returns an empty
list, and earlier attempts reported:

> Browser extension is not connected. Please ensure the Claude browser
> extension is installed and running.

So the browser console, the network panel, the CORS preflight *as the browser
performs it*, and the visual result of typing credentials into the form were not
captured. The checks above exercise the same HTTP exchange, including the
`Origin` header and the preflight, but they are not a substitute for a human
loading the page. **This is recorded as unverified rather than assumed.**

## 9. Remaining human-only actions

1. **Load the dashboard and sign in, to confirm it visually.** Everything above
   says the fix is deployed and that the same HTTP exchange a browser makes
   succeeds, but no one has actually watched the page. Open
   <https://grow-guide-mauve.vercel.app/login>, sign in with the credentials in
   `ADMIN_PASSWORD.txt`, and expect one of two things: an immediate sign-in if
   the service is warm, or *"Waking the server — attempt 2 of 4"* for up to
   about a minute if it was idle — then sign-in. The old
   "Cannot reach the Foundry API" should not appear.

2. **Render's dashboard, logs and deployment history could not be inspected.**
   This environment has no Render API key, no Render CLI configuration, and no
   `RENDER_*` environment variable, so the service's deploy history, crash and
   restart records, start command, port binding, memory usage and environment
   variable *names* were not read directly. Everything in §1 and §2 was derived
   from black-box probing of the live service, which was sufficient to identify
   the cause but cannot confirm there was no additional restart or
   out-of-memory event behind it.
   **If you want that confirmed**, open the Render service → Logs and Events and
   look for restarts or OOM kills around the failures, or paste the recent log
   output here. Note that no backend change was needed for this fix, so no
   Render redeploy is pending.

3. **Optional: keep the service warm.** The cold start is inherent to the free
   plan, and the fix makes it survivable rather than absent — a first login
   after idle still waits up to about a minute. A free uptime monitor polling
   `https://growguide-api-9fii.onrender.com/health` every ten minutes removes
   that wait entirely and stays within the free tier. This is a hosting
   decision, not a code change, and it costs nothing.

4. **Still outstanding from an earlier request:** how you want Foundry linked to
   the main Grow-Guide app. I asked which of four meanings you intended —
   shared sign-in, the Android app reading Foundry's published knowledge, a
   one-way content export, or a single combined deployment — and that question
   is still open. The Android client already has `android/src/foundry.js`
   pointing at this API, so the groundwork is there; the choice of what
   "linked" should mean is yours.
