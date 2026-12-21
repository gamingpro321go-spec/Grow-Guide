// API client for the Foundry backend.
//
// No API keys, database credentials or provider secrets live in this bundle.
// The only credential it holds is the signed-in administrator's own session
// token, obtained from the backend at login.

// In development the Vite proxy forwards /api to the local backend, so the
// base is empty. In production the dashboard and the API are on different
// hosts, so VITE_API_BASE_URL must point at the backend. It is a public
// value by definition -- never put a key in a VITE_* variable.
const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')

const TOKEN_KEY = 'foundry.token'

export function getToken() {
  return localStorage.getItem(TOKEN_KEY)
}

export function setToken(token) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}

export class ApiError extends Error {
  constructor(message, status, body) {
    super(message)
    this.status = status
    this.body = body
  }
}

async function request(path, { method = 'GET', body, form, headers = {} } = {}) {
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

  let response
  try {
    response = await fetch(`${API_BASE}/api/v1${path}`, {
      method,
      headers: finalHeaders,
      body: payload,
    })
  } catch (networkError) {
    throw new ApiError(
      'Cannot reach the Foundry API. Is the backend running on port 8000?',
      0,
      null,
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
    throw new ApiError(message, response.status, parsed)
  }
  return parsed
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

  // --- Cross-cutting quality ---------------------------------------------
  qualityConflicts: (params = {}) =>
    request(`/quality/conflicts?${new URLSearchParams(params)}`),
  qualityDuplicates: (params = {}) =>
    request(`/quality/duplicates?${new URLSearchParams(params)}`),
  graphEntityCounts: () => request('/quality/graph-entities/by-type'),

  languageCoverage: () => request('/languages/coverage'),
  aiConfiguration: (params = {}) =>
    request(`/ai/configuration?${new URLSearchParams(params)}`),

  packages: () => request('/packages'),

  // --- Publishing --------------------------------------------------------
  publishPackage: (payload) =>
    request('/packages/publish', { method: 'POST', body: payload }),
  rollbackPackage: (key, payload) =>
    request(`/packages/${key}/rollback`, { method: 'POST', body: payload }),
  unpublishPackage: (key, payload) =>
    request(`/packages/${key}/unpublish`, { method: 'POST', body: payload }),
  packageVersions: (key) => request(`/packages/${key}/versions`),
}
