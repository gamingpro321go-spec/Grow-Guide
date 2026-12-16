// API client for the Foundry backend.
//
// No API keys, database credentials or provider secrets live in this bundle.
// The only credential it holds is the signed-in administrator's own session
// token, obtained from the backend at login.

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
    response = await fetch(`/api/v1${path}`, { method, headers: finalHeaders, body: payload })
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

  packages: () => request('/packages'),
}
