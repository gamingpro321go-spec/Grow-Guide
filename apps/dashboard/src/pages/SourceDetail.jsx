import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../lib/api.js'
import { useAuth } from '../lib/auth.jsx'
import { formatDateTime, humanise, useApi } from '../lib/useApi.js'
import { ErrorState, LoadingState, PermissionBadge } from '../components/States.jsx'

const CAPABILITY_LABELS = {
  discover_metadata: 'Discover URL metadata',
  extract_content: 'Extract page content',
  derivative_use: 'Derivative use in the knowledge base',
  redistribute: 'Redistribute in published packages',
  download_images: 'Download image binaries',
}

const GRANTABLE = [
  { value: 'discovery_allowed', label: 'Discovery allowed', needsBasis: false },
  { value: 'extraction_allowed', label: 'Extraction allowed', needsBasis: true },
  { value: 'derivative_use_allowed', label: 'Derivative use allowed', needsBasis: true },
  { value: 'redistribution_allowed', label: 'Redistribution allowed', needsBasis: true },
  { value: 'restricted', label: 'Restricted', needsBasis: false },
  { value: 'rejected', label: 'Rejected', needsBasis: false },
  { value: 'pending', label: 'Pending (revoke)', needsBasis: false },
]

function PermissionForm({ sourceId, onRecorded }) {
  const [status, setStatus] = useState('discovery_allowed')
  const [basis, setBasis] = useState('')
  const [evidenceUrl, setEvidenceUrl] = useState('')
  const [contactName, setContactName] = useState('')
  const [contactEmail, setContactEmail] = useState('')
  const [grantedOn, setGrantedOn] = useState('')
  const [expiresOn, setExpiresOn] = useState('')
  const [imageGrant, setImageGrant] = useState(false)
  const [error, setError] = useState(null)
  const [submitting, setSubmitting] = useState(false)

  const selected = GRANTABLE.find((g) => g.value === status)

  async function handleSubmit(event) {
    event.preventDefault()
    setError(null)
    setSubmitting(true)
    try {
      await api.recordPermission(sourceId, {
        status,
        basis: basis || null,
        evidence_url: evidenceUrl || null,
        contact_name: contactName || null,
        contact_email: contactEmail || null,
        granted_on: grantedOn || null,
        expires_on: expiresOn || null,
        image_level_permission: imageGrant,
      })
      setBasis('')
      setEvidenceUrl('')
      onRecorded()
    } catch (err) {
      setError(err.message)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4 p-5">
      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <label className="label" htmlFor="status">
            Permission status
          </label>
          <select
            id="status"
            className="input"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            {GRANTABLE.map((g) => (
              <option key={g.value} value={g.value}>
                {g.label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="evidence_url">
            Evidence URL
          </label>
          <input
            id="evidence_url"
            className="input font-mono"
            value={evidenceUrl}
            onChange={(e) => setEvidenceUrl(e.target.value)}
            placeholder="Link to the licence page or permission notice"
          />
        </div>
      </div>

      <div>
        <label className="label" htmlFor="basis">
          Legal basis {selected?.needsBasis ? '(required)' : '(recommended)'}
        </label>
        <textarea
          id="basis"
          rows="3"
          className="input"
          value={basis}
          onChange={(e) => setBasis(e.target.value)}
          placeholder="e.g. Written email permission from the portal administrator dated 2026-01-15, covering text content for non-commercial farmer advisory use."
          required={selected?.needsBasis}
        />
        <p className="mt-1.5 text-xs text-neutral-500">
          Extraction, derivative use and redistribution are rejected by the API unless a basis or
          evidence is recorded. A status alone is not permission.
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-4">
        <div>
          <label className="label" htmlFor="contact_name">
            Contact name
          </label>
          <input
            id="contact_name"
            className="input"
            value={contactName}
            onChange={(e) => setContactName(e.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="contact_email">
            Contact email
          </label>
          <input
            id="contact_email"
            type="email"
            className="input"
            value={contactEmail}
            onChange={(e) => setContactEmail(e.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="granted_on">
            Granted on
          </label>
          <input
            id="granted_on"
            type="date"
            className="input"
            value={grantedOn}
            onChange={(e) => setGrantedOn(e.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="expires_on">
            Expires on
          </label>
          <input
            id="expires_on"
            type="date"
            className="input"
            value={expiresOn}
            onChange={(e) => setExpiresOn(e.target.value)}
          />
        </div>
      </div>

      <label className="flex items-start gap-2 text-sm text-neutral-700">
        <input
          type="checkbox"
          className="mt-0.5"
          checked={imageGrant}
          onChange={(e) => setImageGrant(e.target.checked)}
        />
        <span>
          A separate image-level permission exists for photographs. Without this, image binaries
          stay blocked no matter what the site-wide status is.
        </span>
      </label>

      {error ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          {error}
        </div>
      ) : null}

      <button type="submit" className="btn-primary" disabled={submitting}>
        {submitting ? 'Recording' : 'Record permission'}
      </button>
    </form>
  )
}

function DiscoveryLauncher({ source, onStarted }) {
  const [maxDepth, setMaxDepth] = useState(source.crawl_depth)
  const [maxUrls, setMaxUrls] = useState(200)
  const [reference, setReference] = useState('')
  const [error, setError] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  const navigate = useNavigate()

  async function handleStart() {
    setError(null)
    setSubmitting(true)
    try {
      const job = await api.startDiscovery(source.id, {
        reference: reference || null,
        max_depth: Number(maxDepth),
        max_urls: Number(maxUrls),
        run_inline: true,
      })
      onStarted()
      navigate(`/jobs/${job.id}`)
    } catch (err) {
      setError(err.message)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="space-y-4 p-5">
      <p className="text-sm text-neutral-600">
        A discovery audit inspects robots.txt, locates sitemaps, enumerates URLs and classifies
        sections. It records <strong>metadata only</strong> — no page text, tables, PDFs or
        images are retained, whatever the permission status.
      </p>
      <div className="grid gap-4 md:grid-cols-3">
        <div>
          <label className="label" htmlFor="reference">
            Job reference (optional)
          </label>
          <input
            id="reference"
            className="input font-mono"
            placeholder="GG-INGEST-TNAU-001"
            value={reference}
            onChange={(e) => setReference(e.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="max_depth">
            Crawl depth
          </label>
          <input
            id="max_depth"
            type="number"
            min="0"
            max="5"
            className="input"
            value={maxDepth}
            onChange={(e) => setMaxDepth(e.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="max_urls">
            URL limit
          </label>
          <input
            id="max_urls"
            type="number"
            min="1"
            max="5000"
            className="input"
            value={maxUrls}
            onChange={(e) => setMaxUrls(e.target.value)}
          />
        </div>
      </div>
      {error ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          {error}
        </div>
      ) : null}
      <button type="button" className="btn-primary" onClick={handleStart} disabled={submitting}>
        {submitting ? 'Starting audit' : 'Start discovery-only audit'}
      </button>
    </div>
  )
}

export default function SourceDetail() {
  const { sourceId } = useParams()
  const { isAdmin } = useAuth()
  const { data, error, loading, reload } = useApi(() => api.source(sourceId), [sourceId])

  if (loading) return <LoadingState label="Loading source" />
  if (error) return <ErrorState error={error} onRetry={reload} />

  const source = data
  const discoveryAllowed = source.capabilities.find(
    (c) => c.capability === 'discover_metadata',
  )?.allowed

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs text-neutral-500">
            <Link to="/sources" className="hover:underline">
              Data Sources
            </Link>{' '}
            / {source.slug}
          </p>
          <h1 className="mt-1 text-lg font-semibold tracking-tight text-neutral-900">
            {source.name}
          </h1>
          <p className="mt-1 font-mono text-sm text-neutral-500">{source.base_url}</p>
        </div>
        <div className="flex items-center gap-3">
          <PermissionBadge status={source.permission_status} />
          <Link to={`/sources/${source.id}/ingestion`} className="btn-primary">
            Submit URLs / ingestion
          </Link>
          {source.discovered_url_count > 0 ? (
            <Link to={`/sources/${source.id}/inventory`} className="btn-secondary">
              View inventory ({source.discovered_url_count})
            </Link>
          ) : null}
        </div>
      </header>

      <section className="grid gap-4 lg:grid-cols-3">
        <div className="card card-pad lg:col-span-2">
          <h2 className="text-sm font-semibold text-neutral-800">Website information</h2>
          <dl className="mt-3 grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
            {[
              ['Organisation', source.organisation],
              ['Domain', source.domain],
              ['Category', source.category?.replace(/_/g, ' ')],
              ['Region', source.region],
              ['Country', source.country],
              ['Languages', source.languages?.join(', ')],
              ['Collection scope', source.collection_scope?.replace(/_/g, ' ')],
              ['Crawl depth', source.crawl_depth],
              ['Permitted file types', source.permitted_file_types?.join(', ')],
              ['Schedule', source.collection_schedule],
              ['Request delay', `${source.request_delay_seconds}s`],
              ['Licence', source.licence || 'unknown'],
              ['robots.txt', source.robots_url],
              ['Terms URL', source.terms_url],
            ].map(([label, value]) => (
              <div key={label}>
                <dt className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
                  {label}
                </dt>
                <dd className="mt-0.5 break-words text-neutral-800">{value || '--'}</dd>
              </div>
            ))}
          </dl>
          {source.notes ? (
            <p className="mt-4 rounded-lg bg-neutral-50 p-3 text-sm text-neutral-600">
              {source.notes}
            </p>
          ) : null}
        </div>

        <div className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Capabilities</h2>
          </div>
          <ul className="divide-y divide-neutral-100">
            {source.capabilities.map((capability) => (
              <li key={capability.capability} className="px-5 py-3">
                <div className="flex items-start justify-between gap-3">
                  <p className="text-sm font-medium text-neutral-800">
                    {CAPABILITY_LABELS[capability.capability] || capability.capability}
                  </p>
                  <span
                    className={`chip shrink-0 ${
                      capability.allowed
                        ? 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200'
                        : 'bg-amber-50 text-amber-800 ring-1 ring-amber-200'
                    }`}
                  >
                    {capability.allowed ? 'Allowed' : 'Blocked'}
                  </span>
                </div>
                <p className="mt-1 text-xs leading-relaxed text-neutral-500">
                  {capability.reason}
                </p>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section className="card">
        <div className="border-b border-neutral-200 px-5 py-3">
          <h2 className="text-sm font-semibold text-neutral-800">Permission gaps</h2>
        </div>
        <ul className="space-y-2 p-5 text-sm text-neutral-600">
          {source.permission_gaps.map((gap) => (
            <li key={gap} className="flex gap-2">
              <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" />
              <span>{gap}</span>
            </li>
          ))}
        </ul>
      </section>

      {isAdmin ? (
        <section className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Record a permission</h2>
            <p className="mt-0.5 text-xs text-neutral-500">
              Appended to the ledger; the previous grant is retained for audit.
            </p>
          </div>
          <PermissionForm sourceId={source.id} onRecorded={reload} />
        </section>
      ) : null}

      {isAdmin ? (
        <section className="card">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Discovery-only audit</h2>
            <span
              className={`chip ${
                discoveryAllowed
                  ? 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200'
                  : 'bg-amber-50 text-amber-800 ring-1 ring-amber-200'
              }`}
            >
              {discoveryAllowed ? 'Permitted' : 'Blocked by permission gate'}
            </span>
          </div>
          <DiscoveryLauncher source={source} onStarted={reload} />
        </section>
      ) : null}

      <section className="card overflow-hidden">
        <div className="border-b border-neutral-200 px-5 py-3">
          <h2 className="text-sm font-semibold text-neutral-800">Permission history</h2>
        </div>
        {source.permission_history.length === 0 ? (
          <p className="px-5 py-6 text-sm text-neutral-500">
            No permission has been recorded. Every capability is blocked.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-neutral-200">
              <thead className="bg-neutral-50">
                <tr>
                  <th className="th">Status</th>
                  <th className="th">Basis</th>
                  <th className="th">Evidence</th>
                  <th className="th">Contact</th>
                  <th className="th">Granted</th>
                  <th className="th">Expires</th>
                  <th className="th">Recorded</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {source.permission_history.map((grant) => (
                  <tr key={grant.id} className={grant.is_current ? 'bg-foundry-50/40' : ''}>
                    <td className="td">
                      <PermissionBadge status={grant.status} />
                      {grant.is_current ? (
                        <p className="mt-1 text-xs font-medium text-foundry-700">Current</p>
                      ) : null}
                    </td>
                    <td className="td max-w-sm text-xs">{grant.basis || '--'}</td>
                    <td className="td max-w-[14rem] break-all font-mono text-xs">
                      {grant.evidence_url || '--'}
                    </td>
                    <td className="td text-xs">
                      {grant.contact_name || '--'}
                      {grant.contact_email ? (
                        <p className="text-neutral-500">{grant.contact_email}</p>
                      ) : null}
                    </td>
                    <td className="td text-xs">{grant.granted_on || '--'}</td>
                    <td className="td text-xs">{grant.expires_on || '--'}</td>
                    <td className="td whitespace-nowrap text-xs text-neutral-500">
                      {formatDateTime(grant.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}
