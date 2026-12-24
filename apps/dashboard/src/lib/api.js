// API client for the Foundry backend.
//
// No API keys, database credentials or provider secrets live in this bundle.
// The only credential it holds is the signed-in administrator's own session
// token, obtained from the backend at login.

// Where the API lives, resolved in three steps so a missing build-time
// variable cannot silently break the whole dashboard.
//
// That is not hypothetical: the deployed bundle was built without
// VITE_API_BASE_URL, so the base was empty, every request went to the
// dashboard's own origin, and login failed with "is the backend running on
// port 8000?" -- advice that is only ever correct on a developer's machine. A
// single unset variable should not be able to produce a working-looking site
// that cannot talk to anything.
//
// 1. An explicit VITE_API_BASE_URL always wins, so any deployment can point
//    itself somewhere else without a code change.
// 2. On localhost the base stays empty and the Vite dev proxy forwards /api
//    to the local backend, which is what development expects.
// 3. Anywhere else, fall back to the known production API.
//
// All three are public values. Never put a key in a VITE_* variable: anything
// prefixed that way is compiled into the browser bundle.
const PRODUCTION_API = 'https://growguide-api-9fii.onrender.com'

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]', ''])

function resolveApiBase() {
  const configured = (import.meta.env.VITE_API_BASE_URL || '').trim()
  if (configured) return configured.replace(/\/$/, '')

  const host = typeof window === 'undefined' ? '' : window.location.hostname
  if (LOCAL_HOSTS.has(host)) return ''

  return PRODUCTION_API
}

const API_BASE = resolveApiBase()

/**
 * Liveness check, outside the /api/v1 prefix and without a token.
 *
 * Separate from `request()` because /health is not under /api/v1 and must not
 * acquire the prefix. Duplicating the fetch here would be worse: the
 * classification logic is the valuable part, so this reuses it by calling
 * through with an absolute path override.
 */
export async function health({ timeoutMs = REQUEST_TIMEOUT_MS } = {}) {
  return request('/health', { timeoutMs, absolute: true })
}

/** Where this bundle will send requests. Shown on the login screen. */
export function apiBaseUrl() {
  return API_BASE || window.location.origin
}

const TOKEN_KEY = 'foundry.token'
const USER_KEY = 'foundry.user'

export function getToken() {
  return localStorage.getItem(TOKEN_KEY)
}

export function setToken(token) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else {
    localStorage.removeItem(TOKEN_KEY)
    localStorage.removeItem(USER_KEY)
  }
}

export function getCachedUser() {
  try {
    const raw = localStorage.getItem(USER_KEY)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

export function setCachedUser(user) {
  if (user) localStorage.setItem(USER_KEY, JSON.stringify(user))
  else localStorage.removeItem(USER_KEY)
}

/**
 * Why a request failed, as distinct cases.
 *
 * These exist because a cold start and a dead backend were previously
 * indistinguishable, and both were reported as "cannot reach the API". The
 * host spins an idle free service down; the next request is answered by the
 * platform edge with its own 502 page, which carries **no
 * Access-Control-Allow-Origin header**. The browser therefore blocks it and
 * `fetch` throws, so a service that is merely waking up looks exactly like one
 * that is unreachable — and an operator is told to check their network when
 * all they needed to do was wait.
 *
 * An invalid password must never land in any of these. It is a normal 401 and
 * is reported as such.
 */
export const FailureKind = {
  /** fetch() threw: DNS, TLS, offline, or a CORS rejection. */
  UNREACHABLE: 'unreachable',
  /** The edge answered but the application is not up: 502, 503, 504. */
  STARTING: 'starting',
  /** The request exceeded its deadline. */
  TIMEOUT: 'timeout',
  /** The API answered and rejected the credentials. */
  INVALID_CREDENTIALS: 'invalid_credentials',
  /** The API is up but its database or storage is not. */
  DEPENDENCY_UNAVAILABLE: 'dependency_unavailable',
  /** Anything else the API reported. */
  API_ERROR: 'api_error',
}

export class ApiError extends Error {
  constructor(message, status, body, kind = FailureKind.API_ERROR) {
    super(message)
    this.status = status
    this.body = body
    this.kind = kind
  }

  /** Whether waiting and trying again could plausibly help. */
  get isTransient() {
    return (
      this.kind === FailureKind.STARTING ||
      this.kind === FailureKind.TIMEOUT ||
      this.kind === FailureKind.UNREACHABLE
    )
  }
}

/** Statuses the platform edge returns when the application is not running. */
const STARTING_STATUSES = new Set([502, 503, 504])

/** How long a single request may take before it is abandoned. */
export const REQUEST_TIMEOUT_MS = 30000

async function request(
  path,
  {
    method = 'GET',
    body,
    form,
    headers = {},
    timeoutMs = REQUEST_TIMEOUT_MS,
    // /health lives outside /api/v1, so it opts out of the prefix.
    absolute = false,
  } = {},
) {
  const token = getToken()
  const finalHeaders = { ...headers }
  if (token) finalHeaders.Authorization = `Bearer ${token}`

  let payload
  if (form) {
    payload = new URLSearchParams(form).toString()
    finalHeaders['Content-Type'] = 'application/x-www-form-urlencoded'
  } else if (body !== undefined) {
    payload = JSON.stringify(body)
    finalHeaders['Content-Type'] = 'application/json'
  }

  // A request with no deadline can hang until the browser gives up, which
  // looks like nothing happening at all.
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)

  let response
  try {
    const url = absolute ? `${API_BASE}${path}` : `${API_BASE}/api/v1${path}`
    response = await fetch(url, {
      method,
      headers: finalHeaders,
      body: payload,
      signal: controller.signal,
    })
  } catch (networkError) {
    const target = apiBaseUrl()
    if (networkError?.name === 'AbortError') {
      throw new ApiError(
        `The Foundry API at ${target} did not answer within ` +
          `${Math.round(timeoutMs / 1000)} seconds.`,
        0,
        null,
        FailureKind.TIMEOUT,
      )
    }
    // fetch() throws for a blocked cross-origin response as well as for a
    // genuine network failure, so these cannot be told apart from here. The
    // message says so rather than asserting one of them.
    throw new ApiError(
      `Cannot reach the Foundry API at ${target}. The request did not ` +
        'complete, which means the server is unreachable or its response was ' +
        'blocked by the browser because this origin is not in its allowed ' +
        'list.',
      0,
      null,
      FailureKind.UNREACHABLE,
    )
  } finally {
    clearTimeout(timer)
  }

  if (STARTING_STATUSES.has(response.status)) {
    // The edge answered, the application did not. On a free plan this is
    // almost always a service waking from idle.
    throw new ApiError(
      `The Foundry API at ${apiBaseUrl()} is starting up and is not ready ` +
        'yet. On a free host this takes up to about a minute after a period ' +
        'of inactivity.',
      response.status,
      null,
      FailureKind.STARTING,
    )
  }

  if (response.status === 204) return null

  const text = await response.text()
  let parsed = null
  if (text) {
    try {
      parsed = JSON.parse(text)
    } catch {
      parsed = { detail: text }
    }
  }

  if (!response.ok) {
    if (response.status === 401) setToken(null)
    const detail = parsed?.detail
    const message = Array.isArray(detail)
      ? detail.map((d) => `${d.loc?.slice(1).join('.') ?? 'field'}: ${d.msg}`).join('; ')
      : detail || `Request failed (HTTP ${response.status})`
    // A 401 is the API working correctly and rejecting the credentials. It
    // must never be dressed up as a network problem: telling someone to check
    // their connection when they mistyped a password wastes their time and
    // hides the real answer.
    const kind =
      response.status === 401
        ? FailureKind.INVALID_CREDENTIALS
        : FailureKind.API_ERROR
    throw new ApiError(message, response.status, parsed, kind)
  }
  return parsed
}

/**
 * Wait until the API is awake, without sending any credentials.
 *
 * A free-tier service spins down when idle, and the first request afterwards
 * is answered by the platform edge rather than the application. This polls the
 * unauthenticated health endpoint until it answers, so the password is sent
 * once, to a server known to be listening.
 *
 * Deliberately bounded, and deliberately credential-free: retrying a login
 * means resubmitting a password the user only typed once, which is not a thing
 * to do on their behalf.
 *
 * @returns {Promise<{awake: boolean, attempts: number, lastError: ApiError|null}>}
 */
export async function awaitApiReady({
  attempts = 4,
  delayMs = 4000,
  timeoutMs = 20000,
  onAttempt = null,
} = {}) {
  let lastError = null
  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    if (onAttempt) onAttempt(attempt, attempts)
    try {
      await health({ timeoutMs })
      return { awake: true, attempts: attempt, lastError: null }
    } catch (error) {
      lastError = error
      // A definite answer means the server is up; stop immediately. Only a
      // starting, timing-out or unreachable server is worth waiting for.
      if (!(error instanceof ApiError) || !error.isTransient) {
        return { awake: true, attempts: attempt, lastError: error }
      }
      if (attempt < attempts) {
        await new Promise((resolve) => setTimeout(resolve, delayMs))
      }
    }
  }
  return { awake: false, attempts, lastError }
}

export const api = {
  login: (email, password) =>
    request('/auth/login', { method: 'POST', form: { username: email, password } }),
  me: () => request('/auth/me'),
  users: () => request('/auth/users'),

  overview: () => request('/overview'),
  settings: () => request('/settings'),
  auditLogs: (params = {}) => request(`/audit-logs?${new URLSearchParams(params)}`),

  sources: (params = {}) => request(`/sources?${new URLSearchParams(params)}`),
  source: (id) => request(`/sources/${id}`),
  createSource: (payload) => request('/sources', { method: 'POST', body: payload }),
  updateSource: (id, payload) => request(`/sources/${id}`, { method: 'PATCH', body: payload }),
  recordPermission: (id, payload) =>
    request(`/sources/${id}/permissions`, { method: 'POST', body: payload }),
  permissionModel: () => request('/sources/permission-model/reference'),

  startDiscovery: (id, payload) =>
    request(`/sources/${id}/discovery`, { method: 'POST', body: payload }),
  jobs: (params = {}) => request(`/jobs?${new URLSearchParams(params)}`),
  job: (id) => request(`/jobs/${id}`),
  runJob: (id) => request(`/jobs/${id}/run`, { method: 'POST' }),

  pages: (sourceId, params = {}) =>
    request(`/sources/${sourceId}/pages?${new URLSearchParams(params)}`),
  inventory: (sourceId) => request(`/sources/${sourceId}/inventory`),

  // Per-job discovery history. jobPages returns what THAT job observed;
  // pageObservations returns every audit's observation of one URL.
  jobPages: (jobId, params = {}) =>
    request(`/jobs/${jobId}/pages?${new URLSearchParams(params)}`),
  pageObservations: (pageId) => request(`/pages/${pageId}/observations`),
  sectionRules: () => request('/sources/section-rules/reference'),

  // Infrastructure health. These return configuration STATE, never secrets.
  detailedHealth: () => request('/health/detailed'),
  configCheck: () => request('/config/check'),
  storageBuckets: () => request('/storage/buckets'),

  // --- Durable job queue --------------------------------------------------
  queueJobs: (params = {}) => request(`/jobs-queue?${new URLSearchParams(params)}`),
  queueJob: (id) => request(`/jobs-queue/${id}`),
  queueStatistics: () => request('/jobs-queue/statistics'),
  queueWorkers: () => request('/jobs-queue/workers'),
  enqueueJob: (payload) => request('/jobs-queue', { method: 'POST', body: payload }),
  cancelQueueJob: (id, payload) =>
    request(`/jobs-queue/${id}/cancel`, { method: 'POST', body: payload }),
  retryQueueJob: (id) => request(`/jobs-queue/${id}/retry`, { method: 'POST' }),
  sweepQueue: () => request('/jobs-queue/maintenance/sweep', { method: 'POST' }),
  queueExecutionModel: () => request('/jobs-queue/maintenance/execution-model'),
  drainQueue: (params = {}) =>
    request(`/jobs-queue/maintenance/drain?${new URLSearchParams(params)}`, {
      method: 'POST',
    }),

  // --- Claims and evidence (Module 1) ------------------------------------
  claims: (params = {}) => request(`/claims?${new URLSearchParams(params)}`),
  claim: (id, params = {}) => request(`/claims/${id}?${new URLSearchParams(params)}`),
  claimReadiness: (id) => request(`/claims/${id}/readiness`),
  updateClaim: (id, payload) => request(`/claims/${id}`, { method: 'PATCH', body: payload }),
  evidenceStatistics: () => request('/claims/statistics'),
  evidenceList: (params = {}) => request(`/evidence?${new URLSearchParams(params)}`),
  attachEvidence: (claimId, payload) =>
    request(`/claims/${claimId}/evidence`, { method: 'POST', body: payload }),
  detachEvidence: (id, payload) =>
    request(`/evidence/${id}/detach`, { method: 'POST', body: payload }),
  reviewClaim: (id, payload) =>
    request(`/claims/${id}/review`, { method: 'POST', body: payload }),
  reviewQueue: (params = {}) =>
    request(`/claims/review-queue?${new URLSearchParams(params)}`),
  reviewEvidence: (id, payload) =>
    request(`/evidence/${id}/review`, { method: 'POST', body: payload }),
  evidenceEvents: (id) => request(`/evidence/${id}/events`),

  // --- URL intake / ingestion readiness ----------------------------------
  submitUrls: (sourceId, payload) =>
    request(`/sources/${sourceId}/urls`, { method: 'POST', body: payload }),
  ingestionPreview: (sourceId) => request(`/sources/${sourceId}/preview`),
  registerDocuments: (sourceId, payload = { limit: 500 }) =>
    request(`/sources/${sourceId}/documents`, { method: 'POST', body: payload }),

  // --- Documents (Milestone 3 surface over the extraction engine) ---------
  documents: (params = {}) => request(`/documents?${new URLSearchParams(params)}`),
  document: (id, params = {}) =>
    request(`/documents/${id}?${new URLSearchParams(params)}`),
  documentSections: (id, params = {}) =>
    request(`/documents/${id}/sections?${new URLSearchParams(params)}`),
  documentStatistics: (params = {}) =>
    request(`/documents/statistics?${new URLSearchParams(params)}`),
  ingestDocument: (id, payload = { force: false }) =>
    request(`/documents/${id}/ingest`, { method: 'POST', body: payload }),
  reprocessDocument: (id) =>
    request(`/documents/${id}/reprocess`, { method: 'POST' }),
  reviewDocument: (id, payload) =>
    request(`/documents/${id}/review`, { method: 'POST', body: payload }),
  approveAndPublishDocument: (id, payload = { approved: true, notes: null }) =>
    request(`/documents/${id}/approve-and-publish`, { method: 'POST', body: payload }),

  // --- Taxonomy ----------------------------------------------------------
  species: (params = {}) =>
    request(`/taxonomy/species?${new URLSearchParams(params)}`),
  speciesDetail: (id) => request(`/taxonomy/species/${id}`),
  taxonomyStatistics: () => request('/taxonomy/statistics'),
  taxonomyImports: (params = {}) =>
    request(`/taxonomy/imports?${new URLSearchParams(params)}`),
  taxonomySources: () => request('/taxonomy/sources'),
  startSpeciesImport: (payload) =>
    request('/taxonomy/imports', { method: 'POST', body: payload }),

  // --- Knowledge graph ---------------------------------------------------
  graphVocabulary: () => request('/graph/vocabulary'),
  graphStatistics: () => request('/graph/statistics'),
  graphEntities: (params = {}) => request(`/graph/entities?${new URLSearchParams(params)}`),
  graphEntity: (id) => request(`/graph/entities/${id}`),
  graphEntityRelationships: (id, params = {}) =>
    request(`/graph/entities/${id}/relationships?${new URLSearchParams(params)}`),
  graphEntityEvents: (id) => request(`/graph/entities/${id}/events`),
  graphNeighbourhood: (id, params = {}) =>
    request(`/graph/entities/${id}/graph?${new URLSearchParams(params)}`),
  graphRelationships: (params = {}) =>
    request(`/graph/relationships?${new URLSearchParams(params)}`),
  graphConflicts: (params = {}) => request(`/graph/conflicts?${new URLSearchParams(params)}`),
  createGraphEntity: (payload) => request('/graph/entities', { method: 'POST', body: payload }),
  mergeGraphEntity: (id, payload) =>
    request(`/graph/entities/${id}/merge`, { method: 'POST', body: payload }),
  reviewGraphEntity: (id, payload) =>
    request(`/graph/entities/${id}/review`, { method: 'POST', body: payload }),
  createGraphRelationship: (payload) =>
    request('/graph/relationships', { method: 'POST', body: payload }),
  retireGraphRelationship: (id, payload) =>
    request(`/graph/relationships/${id}/retire`, { method: 'POST', body: payload }),
  reviewGraphRelationship: (id, payload) =>
    request(`/graph/relationships/${id}/review`, { method: 'POST', body: payload }),

  // --- AI intelligence ---------------------------------------------------
  aiStatus: (params = {}) => request(`/ai/status?${new URLSearchParams(params)}`),
  aiSearch: (params = {}) => request(`/ai/search?${new URLSearchParams(params)}`),
  aiAsk: (payload) => request('/ai/ask', { method: 'POST', body: payload }),
  aiExtractDocument: (documentId, payload) =>
    request(`/ai/documents/${documentId}/extract`, { method: 'POST', body: payload }),

  // --- Image intelligence ------------------------------------------------
  imageStatistics: () => request('/images/statistics'),
  images: (params = {}) => request(`/images?${new URLSearchParams(params)}`),
  image: (id) => request(`/images/${id}`),
  imageRetention: (sourceId) => request(`/images/retention/${sourceId}`),
  imageDuplicates: (params = {}) =>
    request(`/images/duplicates/candidates?${new URLSearchParams(params)}`),
  registerImage: (payload) => request('/images', { method: 'POST', body: payload }),
  reviewImage: (id, payload) =>
    request(`/images/${id}/review`, { method: 'POST', body: payload }),
  markImageDuplicate: (id, payload) =>
    request(`/images/${id}/duplicate-of`, { method: 'POST', body: payload }),

  // --- Research intelligence ---------------------------------------------
  researchStatistics: () => request('/research/statistics'),
  researchStudies: (params = {}) =>
    request(`/research/studies?${new URLSearchParams(params)}`),
  researchStudy: (id) => request(`/research/studies/${id}`),
  researchDuplicates: (id) => request(`/research/studies/${id}/duplicates`),
  validateDoi: (value) =>
    request(`/research/dois/validate?${new URLSearchParams({ value })}`),
  documentDois: (documentId) => request(`/research/documents/${documentId}/dois`),
  claimSupport: (claimId) => request(`/research/claims/${claimId}/support`),
  createStudy: (payload) => request('/research/studies', { method: 'POST', body: payload }),
  reviewStudy: (id, payload) =>
    request(`/research/studies/${id}/review`, { method: 'POST', body: payload }),
  retractStudy: (id, payload) =>
    request(`/research/studies/${id}/retraction`, { method: 'POST', body: payload }),
  mergeStudy: (id, payload) =>
    request(`/research/studies/${id}/merge`, { method: 'POST', body: payload }),
  citeStudy: (id, payload) =>
    request(`/research/studies/${id}/cite`, { method: 'POST', body: payload }),

  // --- Users and roles ---------------------------------------------------
  roleMatrix: () => request('/users/roles'),
  userList: (params = {}) => request(`/users?${new URLSearchParams(params)}`),
  userDetail: (id) => request(`/users/${id}`),
  myCapabilities: () => request('/users/me/capabilities'),
  updateUser: (id, payload) => request(`/users/${id}`, { method: 'PATCH', body: payload }),
  resetUserPassword: (id, payload) =>
    request(`/users/${id}/password`, { method: 'POST', body: payload }),
  createUser: (payload) => request('/auth/users', { method: 'POST', body: payload }),
  signup: (payload) => request('/auth/signup', { method: 'POST', body: payload }),
  signupVerifyTotp: (payload) =>
    request('/auth/signup/verify-totp', { method: 'POST', body: payload }),
  pendingApprovals: () => request('/auth/pending-approvals'),
  approveUser: (id, role = 'viewer') =>
    request(`/auth/users/${id}/approve`, { method: 'POST', body: { role } }),
  rejectUser: (id) => request(`/auth/users/${id}/reject`, { method: 'POST' }),
  totpStatus: () => request('/auth/totp/status'),
  totpSetup: () => request('/auth/totp/setup', { method: 'POST' }),
  totpEnable: (code) => request('/auth/totp/enable', { method: 'POST', body: { code } }),
  resetPasswordTotp: (payload) =>
    request('/auth/forgot-password/totp', { method: 'POST', body: payload }),

  // --- Cross-cutting quality ---------------------------------------------
  qualityConflicts: (params = {}) =>
    request(`/quality/conflicts?${new URLSearchParams(params)}`),
  qualityDuplicates: (params = {}) =>
    request(`/quality/duplicates?${new URLSearchParams(params)}`),
  graphEntityCounts: () => request('/quality/graph-entities/by-type'),

  languageCoverage: () => request('/languages/coverage'),
  aiConfiguration: (params = {}) =>
    request(`/ai/configuration?${new URLSearchParams(params)}`),
  saveAiConfiguration: (payload) =>
    request('/ai/configuration', { method: 'POST', body: payload }),
  deleteAiKey: (provider) =>
    request(`/ai/configuration/key/${provider}`, { method: 'DELETE' }),

  packages: () => request('/packages'),

  // --- Publishing --------------------------------------------------------
  publishPackage: (payload) =>
    request('/packages/publish', { method: 'POST', body: payload }),
  rollbackPackage: (key, payload) =>
    request(`/packages/${key}/rollback`, { method: 'POST', body: payload }),
  unpublishPackage: (key, payload) =>
    request(`/packages/${key}/unpublish`, { method: 'POST', body: payload }),
  packageVersions: (key) => request(`/packages/${key}/versions`),

  // --- Field submissions from mobile app ---------------------------------
  submissions: (params = {}) => {
    const clean = Object.fromEntries(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''),
    )
    const qs = new URLSearchParams(clean).toString()
    return request(`/submissions${qs ? `?${qs}` : ''}`)
  },
  reviewSubmission: (id, payload) =>
    request(`/submissions/${id}`, { method: 'PATCH', body: payload }),
}
