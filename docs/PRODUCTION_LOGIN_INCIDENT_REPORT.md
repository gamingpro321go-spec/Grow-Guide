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

Backend suite result is recorded in §6 below.

## 6. CI and commits

Filled in from the actual run; see the repository for the authoritative record.

## 7. Deployment status

Filled in after deployment.

## 8. Real browser login verification

**NOT VERIFIED BY BROWSER.** The Claude browser extension is not connected in
this environment:

> Browser extension is not connected. Please ensure the Claude browser extension
> is installed and running.

So console output, the network panel and a click-through login could not be
captured. What was verified instead, against production over HTTPS with the
dashboard's exact `Origin` header:

| Step | Result |
|---|---|
| `POST /api/v1/auth/login`, bad credentials | **401** with correct CORS headers |
| `POST /api/v1/auth/login`, real credentials | **200**, token issued |
| `GET /api/v1/auth/me` | **200** |
| `GET /api/v1/overview` | **200** |
| `GET /api/v1/users/roles` | **200** |
| `GET /api/v1/graph/statistics` | **200** |
| `GET /api/v1/ai/configuration` | **200** |
| `OPTIONS` preflight with `Authorization` | **200**, header allowed |

That exercises the same HTTP the browser performs, including CORS, but it is not
a substitute for a real click-through. It is recorded as such.

## 9. Remaining human-only actions

1. **Confirm the login in a browser.** Open the dashboard, sign in with the
   credentials in `ADMIN_PASSWORD.txt`, and confirm the dashboard loads. If the
   service was idle you should now see *"Waking the server — attempt 2 of 4"*
   instead of a failure.
2. **Render logs and configuration could not be inspected.** There is no Render
   API key or CLI configuration in this environment, and
   `GET /actions/jobs/{id}/logs` style access does not exist for Render here.
   Deployment history, crash/restart records, memory usage and the environment
   variable *names* were therefore not read directly. If you want those checked,
   either share read-only dashboard access or paste the service's recent logs.
   Everything diagnosed above came from black-box probing of the live service.
3. **Consider a keep-warm ping** if the cold start is disruptive. A free uptime
   monitor polling `/health` every ten minutes keeps the service awake within
   the free tier. This is a deployment choice, not a code change, and the
   platform does not claim to do it.
