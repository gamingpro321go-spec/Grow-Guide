// Resolves the API base URL that gets compiled into the production bundle.
//
// This exists because of a real outage. VITE_API_BASE_URL was typed into the
// Vercel dashboard as
//
//     https://growguide-api-9fli.onrender.com     <- lowercase L
//
// instead of
//
//     https://growguide-api-9fii.onrender.com     <- two i's
//
// Every *.onrender.com name resolves, so this did not fail as a DNS error.
// Render's edge answered the unknown hostname with `x-render-routing:
// no-server` and a 404 carrying no Access-Control-Allow-Origin header, the
// browser blocked it, fetch() threw, and the dashboard reported the server as
// unreachable. A one-character typo was therefore indistinguishable from a
// backend outage, and it survived a green CI run, a clean production build and
// a passing health check, because every one of those used the correct URL.
//
// The lesson is not "check the variable more carefully". It is that a
// hand-typed value in a web form was allowed to override a verified constant
// that lives in version control, with nothing comparing the two. So the build
// now compares them, and an accidental divergence cannot ship.
//
// A deliberate repoint is still supported -- set VITE_API_BASE_URL_INTENTIONAL
// to "true" alongside it. That is a deliberate second step, which is exactly
// what a typo never is.

/**
 * The production backend, verified against the running service: this hostname
 * is served by the application itself (`x-render-origin-server: uvicorn`) and
 * returns the dashboard's own origin in Access-Control-Allow-Origin. The
 * mistyped variant is answered by Render's edge with `no-server`.
 */
export const CANONICAL_API = 'https://growguide-api-9fii.onrender.com'

/** Opt in to a backend other than the canonical one. */
export const INTENTIONAL_FLAG = 'VITE_API_BASE_URL_INTENTIONAL'

/**
 * Decide the API base to compile in, and explain the decision.
 *
 * @param {Record<string, string|undefined>} env  Build environment.
 * @returns {{apiBase: string, warning: string|null, source: string}}
 *   `apiBase` is baked into the bundle; an empty string means the runtime
 *   decides (local dev proxies, deployed falls back to the canonical host).
 */
export function resolveBuildApiBase(env = {}) {
  const configured = (env.VITE_API_BASE_URL || '').trim().replace(/\/$/, '')

  if (!configured) {
    // Nothing configured is the normal, safe case: the client falls back to
    // the canonical host on a deployed origin, and to the dev proxy locally.
    return { apiBase: '', warning: null, source: 'unset' }
  }

  if (configured === CANONICAL_API) {
    return { apiBase: configured, warning: null, source: 'matches-canonical' }
  }

  if (env[INTENTIONAL_FLAG] === 'true') {
    return {
      apiBase: configured,
      warning:
        `Building against ${configured} instead of the canonical ` +
        `${CANONICAL_API}, because ${INTENTIONAL_FLAG}=true.`,
      source: 'intentional-override',
    }
  }

  // The dangerous case, and the one that caused the outage. Shipping this
  // would produce a dashboard that looks healthy and cannot reach anything,
  // so the verified constant wins and the mismatch is stated loudly.
  return {
    apiBase: '',
    warning:
      `VITE_API_BASE_URL is set to ${configured}, which is not the canonical ` +
      `API ${CANONICAL_API}. Ignoring it and using the canonical host, ` +
      `because an unannounced mismatch is far more often a typo than a ` +
      `deliberate repoint -- a mistyped host still resolves and fails as if ` +
      `the backend were down. If this is deliberate, set ` +
      `${INTENTIONAL_FLAG}=true.`,
    source: 'rejected-mismatch',
  }
}
