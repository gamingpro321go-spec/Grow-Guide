# Production login — final incident report

Dashboard: <https://grow-guide-mauve.vercel.app/login>
API: <https://growguide-api-9fii.onrender.com>

Every claim below is labelled **Verified**, **Inferred**, **Not tested** or
**Blocked**. Nothing is asserted that was not observed.

---

## 1. Incident summary

Users could not sign in to the production dashboard. The failure presented as a
backend outage:

> Waking the server — attempt 3 of 4.
> Cannot reach the Foundry API at `https://growguide-api-9fli.onrender.com`.
> The request did not complete, which means the server is unreachable or its
> response was blocked by the browser because this origin is not in its allowed
> list.

The backend was healthy throughout.

## 2. Previous attempts, and why they did not fix it

| # | Diagnosis | Fix shipped | Outcome |
|---|---|---|---|
| 1 | Bundle built without `VITE_API_BASE_URL`, so requests went to the Vercel origin | `resolveApiBase()`: explicit variable wins, localhost uses the dev proxy, otherwise fall back to the canonical API | Real bug, correctly fixed — but it introduced the precedence rule that incident 3 exploited |
| 2 | Render free-tier cold start: the edge answers a sleeping service with a 502 carrying no CORS header, so `fetch` throws and a waking server looks dead | Failure taxonomy, bounded credential-free warm-up on `/health`, progress display | Real bug, correctly fixed — and it is why the symptom read "attempt 3 of 4" |
| 3 | **Still failing** | — | **The actual cause, below** |

Fixes 1 and 2 were sound and remain in place. Neither addressed the real fault,
because **no previous investigation enumerated what was actually in the deployed
bundle** — including my own, which grepped the live bundle for the *expected*
hostname, found it, and concluded the configuration was correct. The expected
string was present, as the fallback constant. The wrong one was present too, a
few characters away, and it was the one in use.

## 3. Root cause — **Verified**

**`VITE_API_BASE_URL` in the Vercel project was mistyped.**

```
configured:  https://growguide-api-9fli.onrender.com     <- lowercase L
canonical:   https://growguide-api-9fii.onrender.com     <- two i's
```

The deployed bundle, de-minified:

```js
const Xx = "https://growguide-api-9fii.onrender.com"            // fallback, correct
function ep() {
  const r = "https://growguide-api-9fli.onrender.com".trim()    // inlined env var, WRONG
  if (r) return r.replace(/\/$/, "")                            // always returns here
  const o = typeof window > "u" ? "" : window.location.hostname
  return Zx.has(o) ? "" : Xx                                    // unreachable
}
```

The explicit variable takes precedence by design, so the correct constant was
dead code in production.

### Why it looked exactly like an outage

This is the part that defeated four rounds of investigation:

1. **The wrong hostname still resolves.** Every `*.onrender.com` name resolves
   to Render's edge — `9fli` → `216.24.57.16`. So there was no DNS error and
   nothing pointing at a bad URL.
2. **Render's edge returns 404 with `x-render-routing: no-server`**, a platform
   response, because no service is registered at that hostname.
3. **That 404 carries zero CORS headers**, since the application never saw the
   request and CORS headers come from the application.
4. **The browser blocks it and `fetch()` throws** — observably identical to a
   network failure.
5. The client classified the thrown `fetch` as `UNREACHABLE`, which is
   transient, so the warm-up retried: *"attempt 3 of 4"*, then the error.

Every symptom follows from the typo, including the exact wording the user saw.
**The hostname in the error message was literal truth, not a font artifact** —
the client printed the URL it was really using.

### Why every check passed anyway

| Check | What it used | Result |
|---|---|---|
| CI | the source constant | green |
| Local production build | no env var set | clean |
| `curl` health and login probes | the correct hostname, typed by hand | 200 |
| Live-bundle grep for `9fii` | matched the *fallback* constant | false reassurance |

Not one exercised the compiled override. The fault lived in the only place
nobody compared: the value the hosting dashboard injected into the build.

## 4. Canonical hostname — **Verified**

`https://growguide-api-9fii.onrender.com` — `9`, `f`, `i`, `i`.

| Host | DNS | `GET /health` | Routing header | CORS on response |
|---|---|---|---|---|
| `growguide-api-9fii.onrender.com` | `216.24.57.18` | **200** | `x-render-origin-server: uvicorn` | `access-control-allow-origin: https://grow-guide-mauve.vercel.app` |
| `growguide-api-9fli.onrender.com` | `216.24.57.16` | **404** | `x-render-routing: no-server` | **none (0 headers)** |

The canonical host is served by the application; the typo is served by the edge.

## 5. Render evidence

**Verified** by probing the live service:

```
GET /health        200  {"status":"ok","service":"growguide-foundry",
                         "version":"0.2.0","environment":"production",
                         "database_dialect":"postgresql"}
GET /health/ready  200  {"status":"ready","database":"ok","storage":"ok"}
GET /openapi.json  200  137 paths
GET /              200
HEAD /             405
```

Database and storage are genuinely reachable — readiness was checked separately
from liveness, not inferred from it.

### `HEAD / → 405` — harmless, **Verified**

FastAPI's `@app.get("/")` registers `GET` only; unlike a plain Starlette route
it does not auto-add `HEAD`. So `HEAD /` is correctly rejected while `GET /`
returns 200. Render health checks issue `GET`, and both `GET /` and
`GET /health` return 200, so the health check passes whichever path is
configured. **This did not contribute to the login failure.** Changing it would
require a backend redeploy for a cosmetic log line, so it was left alone.

**Blocked:** Render's dashboard, deploy history, restart and OOM records, start
command, port binding and environment-variable names could not be read — no
Render API key, CLI or `RENDER_*` variable exists in this environment. The
screenshot supplied by the user (image exported, migrations completed, bound
`0.0.0.0:10000`, uvicorn started, service live, `GET /health` 200s) is
consistent with everything probed above.

## 6. Browser network evidence

**Not tested — no browser.** The Claude Chrome extension is not connected;
`list_connected_browsers` returns `[]`. DevTools Network and Console were not
captured.

**Inferred**, from the bundle contents and edge behaviour in §3 and §4 (both
verified): the browser issued
`GET https://growguide-api-9fli.onrender.com/health`, received the edge 404 with
no CORS header, blocked it, and `fetch` rejected — four times, then the error.
This reproduces the user's exact message, hostname included.

## 7. CORS evidence — **Verified, and unchanged**

| Check | Result |
|---|---|
| `access-control-allow-origin` on the canonical host | `https://grow-guide-mauve.vercel.app` — exact, not a wildcard |
| `access-control-allow-credentials` | `true` |
| `vary: Origin` | present |
| Allowed methods | `GET, POST, PATCH, DELETE, OPTIONS` |
| `OPTIONS` preflight with `Authorization` | **200**, `Authorization` allowed |
| Backend configuration | `allow_origins=settings.cors_origins` — an explicit list |

CORS was never misconfigured, and no wildcard was introduced. The missing header
during the failure was on an edge response that never reached the application —
exactly the case the brief warned not to misread.

## 8. Authentication evidence — **Verified**

Against the canonical host with the dashboard's exact `Origin`:

| Request | Result |
|---|---|
| `POST /api/v1/auth/login`, wrong password | **401** with correct CORS headers |
| `POST /api/v1/auth/login`, real credentials | **200**, token issued |
| `GET /api/v1/auth/me` | **200** |
| `GET /api/v1/overview` | **200** |
| `GET /api/v1/users/roles` | **200** |
| `GET /api/v1/graph/statistics` | **200** |
| `GET /api/v1/ai/configuration` | **200** |
| `GET /api/v1/auth/me` with no token | **401** |
| `GET /api/v1/auth/me` with an invalid token | **401** |

The backend's authentication was correct the whole time.

## 9. Files changed

| File | Change |
|---|---|
| `apps/dashboard/api-base.config.js` | new — the build-time API base decision |
| `apps/dashboard/api-base.config.test.js` | new — 9 regression tests |
| `apps/dashboard/vite.config.js` | uses the resolver; pins the compiled value with `define` |
| `apps/dashboard/.env.example` | documents that blank is correct, and the opt-in flag |

No backend file changed, so no Render redeploy was required.

## 10. The fix

**The build now compares the configured URL against the canonical one.** If they
diverge without declared intent, the verified constant wins and the mismatch is
printed in the build log:

```
[api base] VITE_API_BASE_URL is set to https://growguide-api-9fli.onrender.com,
which is not the canonical API https://growguide-api-9fii.onrender.com.
Ignoring it and using the canonical host ...
[api base] compiled value: (runtime fallback) (rejected-mismatch)
```

Two deliberate decisions:

**Why ignore the value rather than fail the build.** A failed build leaves the
previous, broken bundle serving production — the fix would never deploy itself.
Ignoring the bad value restores service immediately and still reports the
problem loudly.

**Why ignoring is safe.** The costs are not symmetric: ignoring a genuine
repoint costs a line in a build log, while honouring a typo costs a dashboard
that looks healthy and cannot reach anything. An unannounced divergence from a
verified, version-controlled constant is far more often a typo than a decision.
Deliberate repointing is preserved — set `VITE_API_BASE_URL_INTENTIONAL=true`, a
second step a typo never takes.

The compiled value is pinned with `define()`, so the bundle contains what the
build decided rather than whatever the environment happened to hold.

**This fix works without Vercel dashboard access**, which this environment does
not have. The mistyped variable can stay where it is; it can no longer reach the
bundle.

### Wake-up behaviour, retained from the previous fix

Polls unauthenticated `/health`: four attempts, 4 s apart, 20 s deadline each,
progress shown. The password is sent exactly once, after the server answers —
never during warm-up, never resubmitted. A 404 from a *reachable* application
stops the loop immediately. A test asserts no warm-up request carries a body or
an `Authorization` header.

## 11. Automated test results — actually executed

| Suite | Command | Result |
|---|---|---|
| Dashboard | `npx vitest run` | **30 passed** (21 API client + 9 build resolver), 2 files |
| Ruff | `ruff check .` | **All checks passed** |
| Dependencies | `pip check` | **No broken requirements** |
| Build with the typo present | `VITE_API_BASE_URL=…9fli… npm run build` | clean; bundle contained **only** `9fii` |
| Build with the variable unset | `npm run build` | clean |
| Secret scan | CI pattern over the tree | clean |
| Backend `pytest` | 1362 passed, 2 deselected on the previous commit | no Python changed here; re-run in CI on the candidate commit |

The new tests pin the hostname character for character, so a future typo fails
in CI rather than in production.

## 12. CI and commit

**Candidate commit `f01c804`** — "Stop a mistyped hostname from silently
redirecting production", on `main`. 4 files, +224 / −11.

CI run **50765165662** on `f01c804`: **success**, all four jobs.

| Job | Result | Key steps |
|---|---|---|
| Backend (ruff + pytest) | **success** | Install, Lint, Migrations apply cleanly from scratch, Tests — all success |
| Dashboard (production build) | **success** | Tests, Build, bundle secret check — all success |
| Secret scan | **success** | working-tree credential scan |
| Android (lint) | **success** | ESLint |

The backend suite therefore ran on this exact commit in CI, which is why it was
not re-run locally for a change that touched no Python.

Earlier commits in this incident: `f254451` (cold-start handling) passed CI run
**50758079093**, all four jobs green; `92425fe` passed runs **50762042223**
(`main`) and **50762069261** (branch).

## 13. Vercel deployment verification — **Verified**

Checked by enumerating **every** `onrender.com` hostname in the live bundle —
the check whose absence let this incident persist:

| Bundle | Hostnames present |
|---|---|
| Before — `index-eqXKy50O.js` | `growguide-api-9fii.onrender.com` **and** `growguide-api-9fli.onrender.com` |
| After — `index-BxSLX-zy.js` | `growguide-api-9fii.onrender.com` **only** (typo: 0 occurrences) |

The compiled resolver in the live bundle now reads `const r = "".trim()`, so the
override is empty and the canonical constant is used:

```js
function ep(){const r="".trim();if(r)return r.replace(/\/$/,"");
  const o=typeof window>"u"?"":window.location.hostname;
  return Zx.has(o)?"":Xx}          // Xx === https://growguide-api-9fii.onrender.com
```

## 14. Render deployment verification

No backend change, so no redeploy was needed. The running service was verified
live (§5, §7, §8): healthy, database **ok**, storage **ok**, CORS correct,
authentication correct. **Blocked:** Render's own dashboard and logs (§5).

## 15. Real browser login — **NOT TESTED**

No Chrome automation is available in this environment
(`list_connected_browsers` → `[]`). A click-through login was **not** performed
and is not claimed. The scripted checks in §8 exercise the same HTTP exchange,
including `Origin` and preflight, but they are not a browser.

Manual steps are in §17.

## 16. Security verification — **Verified**

| Control | State |
|---|---|
| Authentication required | yes — no token and invalid token both return **401** |
| Invalid credentials | still **401**, surfaced as a credentials error, never as a network fault |
| CORS | exact origin; no wildcard introduced |
| Supabase RLS | untouched |
| Secrets in the bundle | none — the only compiled values are public URLs |
| `ADMIN_PASSWORD.txt` | git-ignored, never staged, never printed |
| Tokens in logs | none |
| Database migrations | none |
| Production data | untouched |

## 17. Remaining human actions

1. **Sign in and confirm.** Open <https://grow-guide-mauve.vercel.app/login>.
   The API line should read `https://growguide-api-9fii.onrender.com` — two i's.
   Sign in with the credentials in `ADMIN_PASSWORD.txt`. Expect either an
   immediate sign-in, or the warm-up panel for up to a minute if the free
   service was idle. This is the one step that cannot be done from here.

2. **Tidy the Vercel variable — optional.** In Vercel → Settings → Environment
   Variables, either correct `VITE_API_BASE_URL` to
   `https://growguide-api-9fii.onrender.com` or delete it; blank is the correct
   production value now. **The fix does not depend on this** — the build already
   ignores the bad value. Doing it only removes the build warning.

3. **Render logs — optional.** If you want deploy history, restarts and OOM
   events confirmed, paste recent log output or grant read-only access. No
   redeploy is pending.

4. **Keep the service warm — optional.** A free uptime monitor polling `/health`
   every ten minutes removes the cold-start wait entirely, within the free tier.

## 18. Deployment outcome and limitations

**Production now points at the correct backend** (§13, verified). The remaining
unverified step is the human click-through in §15.

**CI run 50765165662 on `f01c804`: success, all four jobs** (§12). The merge was
a direct commit to `main`, so the commit CI tested is the commit deployed.

### Definition of done

| Requirement | State |
|---|---|
| Correct backend hostname verified | **Verified** — §4, character by character |
| Production dashboard reaches the correct backend | **Verified** — §13, live bundle contains only the canonical host |
| Health polling works | **Verified** — tests, and `/health` returns 200 |
| Login submitted after health succeeds | **Verified by test**; in the browser, **not tested** |
| Valid credentials authenticate | **Verified** — §8 |
| Invalid credentials rejected | **Verified** — 401, §8 |
| Authenticated dashboard data loads | **Verified** — five endpoints, all 200, §8 |
| Refresh and logout | **Verified by test** (token persistence, clearing); in the browser, **not tested** |
| CORS and RLS secure | **Verified** — §7, §16 |
| Regression tests pass | **Verified** — 30 passed |
| CI passes on the exact candidate commit | **Verified** — run 50765165662 |
| Deployed production version confirmed | **Verified** — §13 |
| Real browser login observed | **NOT TESTED** — no Chrome automation; §15 |

### Operational limitations

- **Render free tier**: the service sleeps when idle, so the first login after
  that waits up to about a minute. Handled, not eliminated.
- **No Vercel API access** here: the environment variable cannot be edited from
  this environment, which is why the fix was made build-side.
- **No Render API access**: dashboard, logs and configuration unreadable.
- **No browser automation**: the final click-through is unverified.
