import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../lib/api.js'
import { useAuth } from '../lib/auth.jsx'
import { SuccessBanner } from '../components/States.jsx'

const CATEGORIES = [
  'agriculture',
  'horticulture',
  'soil_science',
  'plant_nutrition',
  'plant_health',
  'livestock',
  'veterinary',
  'fisheries',
  'forestry',
  'medicinal_plants',
  'machinery',
  'organic_farming',
  'research',
  'other',
]

// Pre-filled with the first source the platform targets. Registering it does
// NOT grant any permission: the status is fixed at pending.
const TNAU_DEFAULTS = {
  name: 'TNAU Agritech Portal',
  base_url: 'https://agritech.tnau.ac.in/',
  organisation: 'Tamil Nadu Agricultural University',
  category: 'agriculture',
  region: 'Tamil Nadu, India',
  country: 'India',
  languages: 'en, ta',
  collection_scope: 'domain_discovery',
  scope_paths: '',
  crawl_depth: 2,
  permitted_file_types: 'text/html, application/pdf',
  collection_schedule: 'manual',
  permission_status: 'pending',
  licence: '',
  terms_url: '',
  notes:
    'Public accessibility is not permission. Extraction stays blocked until the portal terms ' +
    'are read and a legal basis is recorded.',
  request_delay_seconds: 2,
}

function splitList(value) {
  return value
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
}

export default function WebsiteCollector() {
  const { isAdmin } = useAuth()
  const navigate = useNavigate()
  const [form, setForm] = useState(TNAU_DEFAULTS)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState(null)
  const [created, setCreated] = useState(null)

  function update(field, value) {
    setForm((prev) => ({ ...prev, [field]: value }))
  }

  async function handleSubmit(event) {
    event.preventDefault()
    setError(null)
    setSubmitting(true)
    try {
      const payload = {
        name: form.name,
        base_url: form.base_url,
        category: form.category,
        organisation: form.organisation || null,
        region: form.region || null,
        country: form.country,
        languages: splitList(form.languages),
        collection_scope: form.collection_scope,
        scope_paths: splitList(form.scope_paths),
        crawl_depth: Number(form.crawl_depth),
        permitted_file_types: splitList(form.permitted_file_types),
        collection_schedule: form.collection_schedule || null,
        permission_status: form.permission_status,
        licence: form.licence || null,
        terms_url: form.terms_url || null,
        notes: form.notes || null,
        request_delay_seconds: Number(form.request_delay_seconds),
      }
      const source = await api.createSource(payload)
      setCreated(source)
    } catch (err) {
      setError(err.message)
    } finally {
      setSubmitting(false)
    }
  }

  if (!isAdmin) {
    return (
      <div className="card card-pad">
        <h1 className="text-lg font-semibold text-neutral-900">Website Collector</h1>
        <p className="mt-2 text-sm text-neutral-600">
          Registering a source requires the administrator role. Your account has read-only
          access.
        </p>
      </div>
    )
  }

  if (created) {
    return (
      <div className="space-y-5">
        <h1 className="text-lg font-semibold tracking-tight text-neutral-900">
          Source registered
        </h1>
        <SuccessBanner title={`${created.name} (${created.domain})`}>
          Registered with permission status <strong>{created.permission_status}</strong>. Every
          capability is currently blocked. Record a discovery grant on the source page before
          running an audit.
        </SuccessBanner>
        <div className="card card-pad">
          <h2 className="text-sm font-semibold text-neutral-800">What is blocked right now</h2>
          <ul className="mt-2 space-y-1.5 text-sm text-neutral-600">
            {created.permission_gaps.map((gap) => (
              <li key={gap} className="flex gap-2">
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" />
                <span>{gap}</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="flex gap-3">
          <button
            type="button"
            className="btn-primary"
            onClick={() => navigate(`/sources/${created.id}`)}
          >
            Open source and record permission
          </button>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => {
              setCreated(null)
              setForm(TNAU_DEFAULTS)
            }}
          >
            Register another
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-lg font-semibold tracking-tight text-neutral-900">
          Website Collector
        </h1>
        <p className="mt-1 text-sm text-neutral-500">
          Register an agricultural website for a discovery-only audit. Registration records
          metadata and intent; it never grants permission to extract or republish anything.
        </p>
      </header>

      <form onSubmit={handleSubmit} className="space-y-5">
        <section className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Website</h2>
          </div>
          <div className="grid gap-4 p-5 md:grid-cols-2">
            <div className="md:col-span-2">
              <label className="label" htmlFor="base_url">
                Website URL
              </label>
              <input
                id="base_url"
                className="input font-mono"
                value={form.base_url}
                onChange={(e) => update('base_url', e.target.value)}
                placeholder="https://example.ac.in/"
                required
              />
            </div>
            <div>
              <label className="label" htmlFor="name">
                Source name
              </label>
              <input
                id="name"
                className="input"
                value={form.name}
                onChange={(e) => update('name', e.target.value)}
                required
              />
            </div>
            <div>
              <label className="label" htmlFor="organisation">
                Organisation
              </label>
              <input
                id="organisation"
                className="input"
                value={form.organisation}
                onChange={(e) => update('organisation', e.target.value)}
              />
            </div>
            <div>
              <label className="label" htmlFor="category">
                Knowledge category
              </label>
              <select
                id="category"
                className="input"
                value={form.category}
                onChange={(e) => update('category', e.target.value)}
              >
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {c.replace(/_/g, ' ')}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="label" htmlFor="region">
                Geographic region
              </label>
              <input
                id="region"
                className="input"
                value={form.region}
                onChange={(e) => update('region', e.target.value)}
              />
            </div>
            <div>
              <label className="label" htmlFor="languages">
                Supported languages (comma separated)
              </label>
              <input
                id="languages"
                className="input"
                value={form.languages}
                onChange={(e) => update('languages', e.target.value)}
              />
            </div>
            <div>
              <label className="label" htmlFor="country">
                Country
              </label>
              <input
                id="country"
                className="input"
                value={form.country}
                onChange={(e) => update('country', e.target.value)}
              />
            </div>
          </div>
        </section>

        <section className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Collection scope</h2>
          </div>
          <div className="grid gap-4 p-5 md:grid-cols-2">
            <div>
              <label className="label" htmlFor="collection_scope">
                Scope
              </label>
              <select
                id="collection_scope"
                className="input"
                value={form.collection_scope}
                onChange={(e) => update('collection_scope', e.target.value)}
              >
                <option value="single_page">Single page</option>
                <option value="selected_section">Selected section</option>
                <option value="domain_discovery">Domain discovery</option>
              </select>
            </div>
            <div>
              <label className="label" htmlFor="crawl_depth">
                Crawl depth (0-10)
              </label>
              <input
                id="crawl_depth"
                type="number"
                min="0"
                max="10"
                className="input"
                value={form.crawl_depth}
                onChange={(e) => update('crawl_depth', e.target.value)}
              />
            </div>
            {form.collection_scope === 'selected_section' ? (
              <div className="md:col-span-2">
                <label className="label" htmlFor="scope_paths">
                  Section paths (comma separated, e.g. /horticulture, /agriculture)
                </label>
                <input
                  id="scope_paths"
                  className="input font-mono"
                  value={form.scope_paths}
                  onChange={(e) => update('scope_paths', e.target.value)}
                />
              </div>
            ) : null}
            <div>
              <label className="label" htmlFor="permitted_file_types">
                Permitted file types
              </label>
              <input
                id="permitted_file_types"
                className="input font-mono"
                value={form.permitted_file_types}
                onChange={(e) => update('permitted_file_types', e.target.value)}
              />
            </div>
            <div>
              <label className="label" htmlFor="collection_schedule">
                Collection schedule
              </label>
              <input
                id="collection_schedule"
                className="input"
                value={form.collection_schedule}
                onChange={(e) => update('collection_schedule', e.target.value)}
                placeholder="manual | weekly | monthly"
              />
            </div>
            <div>
              <label className="label" htmlFor="request_delay_seconds">
                Request delay (seconds)
              </label>
              <input
                id="request_delay_seconds"
                type="number"
                min="0"
                max="60"
                step="0.5"
                className="input"
                value={form.request_delay_seconds}
                onChange={(e) => update('request_delay_seconds', e.target.value)}
              />
            </div>
          </div>
        </section>

        <section className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Permission</h2>
          </div>
          <div className="grid gap-4 p-5 md:grid-cols-2">
            <div>
              <label className="label" htmlFor="permission_status">
                Initial permission status
              </label>
              <select
                id="permission_status"
                className="input"
                value={form.permission_status}
                onChange={(e) => update('permission_status', e.target.value)}
              >
                <option value="pending">Pending</option>
                <option value="discovery_allowed">Discovery allowed</option>
                <option value="restricted">Restricted</option>
                <option value="rejected">Rejected</option>
              </select>
              <p className="mt-1.5 text-xs text-neutral-500">
                Extraction, derivative use and redistribution cannot be set here. They require a
                recorded legal basis on the source page.
              </p>
            </div>
            <div>
              <label className="label" htmlFor="licence">
                Known licence
              </label>
              <input
                id="licence"
                className="input"
                value={form.licence}
                onChange={(e) => update('licence', e.target.value)}
                placeholder="unknown"
              />
            </div>
            <div className="md:col-span-2">
              <label className="label" htmlFor="terms_url">
                Terms / disclaimer URL
              </label>
              <input
                id="terms_url"
                className="input font-mono"
                value={form.terms_url}
                onChange={(e) => update('terms_url', e.target.value)}
              />
            </div>
            <div className="md:col-span-2">
              <label className="label" htmlFor="notes">
                Notes
              </label>
              <textarea
                id="notes"
                rows="3"
                className="input"
                value={form.notes}
                onChange={(e) => update('notes', e.target.value)}
              />
            </div>
          </div>
        </section>

        {error ? (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
            {error}
          </div>
        ) : null}

        <div className="flex flex-wrap gap-3">
          <button type="submit" className="btn-primary" disabled={submitting}>
            {submitting ? 'Registering' : 'Register source'}
          </button>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => setForm(TNAU_DEFAULTS)}
          >
            Reset to TNAU defaults
          </button>
        </div>
      </form>
    </div>
  )
}
