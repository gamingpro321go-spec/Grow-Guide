/**
 * Tests for the production login failure.
 *
 * The incident: an idle free-tier service is spun down, the next request is
 * answered by the platform edge with a 502 that carries no
 * Access-Control-Allow-Origin header, the browser blocks it, and `fetch`
 * throws. The client reported that as "cannot reach the API" — so a server
 * that was merely waking up was indistinguishable from one that was dead, and
 * the operator was told to check their network.
 *
 * These tests pin the distinctions that were missing, and the one that matters
 * most: a wrong password must never be reported as a network problem.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'

const BASE = 'https://growguide-api-9fii.onrender.com'

/** Load api.js fresh with a given hostname and env, since API_BASE is module state. */
async function loadApi({ hostname = 'grow-guide-mauve.vercel.app', envBase } = {}) {
  vi.resetModules()
  vi.stubGlobal('window', {
    location: { hostname, origin: `https://${hostname}` },
    localStorage: {
      store: {},
      getItem(k) {
        return this.store[k] ?? null
      },
      setItem(k, v) {
        this.store[k] = v
      },
      removeItem(k) {
        delete this.store[k]
      },
    },
  })
  vi.stubGlobal('localStorage', window.localStorage)
  vi.stubEnv('VITE_API_BASE_URL', envBase ?? '')
  return import('./api.js')
}

/** A fetch stub returning a given status and body. */
function respondWith(status, body = {}, { ok = status < 400 } = {}) {
  return vi.fn().mockResolvedValue({
    status,
    ok,
    text: async () => JSON.stringify(body),
  })
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  vi.restoreAllMocks()
})

// --- 1 & 2. base URL resolution -------------------------------------------

describe('API base URL resolution', () => {
  it('uses the production API when deployed and no env var is set', async () => {
    const api = await loadApi({ hostname: 'grow-guide-mauve.vercel.app' })
    expect(api.apiBaseUrl()).toBe(BASE)
  })

  it('stays empty on localhost so the dev proxy handles it', async () => {
    const api = await loadApi({ hostname: 'localhost' })
    // Falls back to the page origin for display, meaning a relative base.
    expect(api.apiBaseUrl()).toBe('https://localhost')
  })

  it('lets an explicit env var override everything', async () => {
    const api = await loadApi({
      hostname: 'grow-guide-mauve.vercel.app',
      envBase: 'https://staging.example.test/',
    })
    // Trailing slash trimmed, so URLs do not end up doubled.
    expect(api.apiBaseUrl()).toBe('https://staging.example.test')
  })
})

// --- 3. URL construction ---------------------------------------------------

describe('request URL construction', () => {
  it('builds exactly one /api/v1 prefix', async () => {
    const api = await loadApi()
    const fetchMock = respondWith(200, { status: 'ok' })
    vi.stubGlobal('fetch', fetchMock)

    await api.api.me()

    const [url] = fetchMock.mock.calls[0]
    expect(url).toBe(`${BASE}/api/v1/auth/me`)
    expect(url.match(/\/api\/v1/g)).toHaveLength(1)
  })

  it('does not prefix /health, which lives outside the API namespace', async () => {
    const api = await loadApi()
    const fetchMock = respondWith(200, { status: 'ok' })
    vi.stubGlobal('fetch', fetchMock)

    await api.health()

    expect(fetchMock.mock.calls[0][0]).toBe(`${BASE}/health`)
  })
})

// --- 5, 6. login and invalid credentials -----------------------------------

describe('login', () => {
  it('sends credentials as form-encoded to the login endpoint', async () => {
    const api = await loadApi()
    const fetchMock = respondWith(200, { access_token: 'token-value' })
    vi.stubGlobal('fetch', fetchMock)

    await api.api.login('someone@example.test', 'a-password')

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe(`${BASE}/api/v1/auth/login`)
    expect(init.method).toBe('POST')
    expect(init.headers['Content-Type']).toBe('application/x-www-form-urlencoded')
    // The field name the backend's OAuth2 form expects.
    expect(init.body).toContain('username=someone%40example.test')
  })

  it('reports a rejected password as invalid credentials, NOT a network fault', async () => {
    // The regression this file exists for: an operator who mistypes a password
    // must not be told to check their connection.
    const api = await loadApi()
    vi.stubGlobal('fetch', respondWith(401, { detail: 'Incorrect email or password' }))

    await expect(api.api.login('a@b.test', 'wrong')).rejects.toMatchObject({
      status: 401,
      kind: api.FailureKind.INVALID_CREDENTIALS,
    })

    const error = await api.api.login('a@b.test', 'wrong').catch((e) => e)
    expect(error.isTransient).toBe(false)
    expect(error.message).not.toMatch(/cannot reach/i)
  })

  it('clears any stored token when the API returns 401', async () => {
    const api = await loadApi()
    api.setToken('stale-token')
    vi.stubGlobal('fetch', respondWith(401, { detail: 'nope' }))

    await api.api.me().catch(() => {})

    expect(api.getToken()).toBeNull()
  })
})

// --- 7. backend unavailable, and the actual incident -----------------------

describe('failure classification', () => {
  it('treats a blocked or failed fetch as unreachable, naming both causes', async () => {
    const api = await loadApi()
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))

    const error = await api.api.me().catch((e) => e)

    expect(error.kind).toBe(api.FailureKind.UNREACHABLE)
    expect(error.message).toContain(BASE)
    // fetch() throws for a CORS rejection too, so the message must not claim
    // to know which happened.
    expect(error.message).toMatch(/unreachable or its response was/i)
  })

  it.each([502, 503, 504])(
    'treats HTTP %i from the edge as the service starting, not as unreachable',
    async (status) => {
      // This is the production incident: the edge answers, the app does not.
      const api = await loadApi()
      vi.stubGlobal('fetch', respondWith(status, {}, { ok: false }))

      const error = await api.api.me().catch((e) => e)

      expect(error.kind).toBe(api.FailureKind.STARTING)
      expect(error.status).toBe(status)
      expect(error.isTransient).toBe(true)
      expect(error.message).toMatch(/starting up/i)
    },
  )

  it('distinguishes a timeout from an unreachable server', async () => {
    const api = await loadApi()
    const abortError = new Error('aborted')
    abortError.name = 'AbortError'
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(abortError))

    const error = await api.api.me().catch((e) => e)

    expect(error.kind).toBe(api.FailureKind.TIMEOUT)
    expect(error.message).toMatch(/did not answer within/i)
  })

  it('reports an ordinary API error as neither of those', async () => {
    const api = await loadApi()
    vi.stubGlobal('fetch', respondWith(409, { detail: 'Conflict' }, { ok: false }))

    const error = await api.api.me().catch((e) => e)

    expect(error.kind).toBe(api.FailureKind.API_ERROR)
    expect(error.isTransient).toBe(false)
    expect(error.message).toBe('Conflict')
  })
})

// --- 8. cold start handling ------------------------------------------------

describe('awaitApiReady', () => {
  // Real timers on purpose. Every case here passes delayMs: 0, so the retry
  // loop is already instant; fake timers would only stall the awaited
  // setTimeout inside it with nothing to advance the clock.

  it('returns as soon as the server answers', async () => {
    const api = await loadApi()
    vi.stubGlobal('fetch', respondWith(200, { status: 'ok' }))

    const result = await api.awaitApiReady({ attempts: 4, delayMs: 0 })

    expect(result.awake).toBe(true)
    expect(result.attempts).toBe(1)
  })

  it('retries a starting server and succeeds once it is up', async () => {
    const api = await loadApi()
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ status: 502, ok: false, text: async () => '{}' })
      .mockResolvedValueOnce({ status: 502, ok: false, text: async () => '{}' })
      .mockResolvedValue({ status: 200, ok: true, text: async () => '{"status":"ok"}' })
    vi.stubGlobal('fetch', fetchMock)

    const seen = []
    const result = await api.awaitApiReady({
      attempts: 4,
      delayMs: 0,
      onAttempt: (a, t) => seen.push(`${a}/${t}`),
    })

    expect(result.awake).toBe(true)
    expect(result.attempts).toBe(3)
    expect(seen).toEqual(['1/4', '2/4', '3/4'])
  })

  it('gives up after a bounded number of attempts rather than looping', async () => {
    const api = await loadApi()
    vi.stubGlobal('fetch', respondWith(502, {}, { ok: false }))

    const result = await api.awaitApiReady({ attempts: 3, delayMs: 0 })

    expect(result.awake).toBe(false)
    expect(result.attempts).toBe(3)
    expect(result.lastError.kind).toBe(api.FailureKind.STARTING)
  })

  it('never sends credentials while warming up', async () => {
    // The whole reason warm-up polls /health instead of retrying the login.
    const api = await loadApi()
    const fetchMock = respondWith(200, { status: 'ok' })
    vi.stubGlobal('fetch', fetchMock)

    await api.awaitApiReady({ attempts: 2, delayMs: 0 })

    for (const [url, init] of fetchMock.mock.calls) {
      expect(url).toBe(`${BASE}/health`)
      expect(init.body).toBeUndefined()
      expect(init.headers.Authorization).toBeUndefined()
    }
  })

  it('stops immediately on a definite answer such as 404', async () => {
    const api = await loadApi()
    const fetchMock = respondWith(404, { detail: 'Not Found' }, { ok: false })
    vi.stubGlobal('fetch', fetchMock)

    const result = await api.awaitApiReady({ attempts: 4, delayMs: 0 })

    // A 404 means something is listening; waiting longer would not help.
    expect(result.awake).toBe(true)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })
})

// --- 9, 10. token persistence and authenticated requests -------------------

describe('session', () => {
  it('persists a token and sends it on later requests', async () => {
    const api = await loadApi()
    const fetchMock = respondWith(200, { access_token: 'the-token' })
    vi.stubGlobal('fetch', fetchMock)

    const body = await api.api.login('a@b.test', 'pw')
    api.setToken(body.access_token)
    expect(api.getToken()).toBe('the-token')

    await api.api.overview()

    const [, init] = fetchMock.mock.calls.at(-1)
    expect(init.headers.Authorization).toBe('Bearer the-token')
  })

  it('sends no Authorization header when signed out', async () => {
    const api = await loadApi()
    const fetchMock = respondWith(200, {})
    vi.stubGlobal('fetch', fetchMock)

    await api.api.overview()

    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBeUndefined()
  })
})
