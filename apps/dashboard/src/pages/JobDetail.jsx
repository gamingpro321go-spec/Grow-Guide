import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../lib/api.js'
import { useAuth } from '../lib/auth.jsx'
import { formatDateTime, formatNumber, humanise, useApi } from '../lib/useApi.js'
import JobUrlTable from '../components/JobUrlTable.jsx'
import { ErrorState, LoadingState, StatusBadge } from '../components/States.jsx'

function Stat({ label, value }) {
  return (
    <div className="rounded-lg border border-neutral-200 p-3">
      <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">{label}</p>
      <p className="mt-1 text-lg font-semibold tabular-nums text-neutral-900">
        {formatNumber(value)}
      </p>
    </div>
  )
}

export default function JobDetail() {
  const { jobId } = useParams()
  const { isAdmin } = useAuth()
  const { data, error, loading, reload } = useApi(() => api.job(jobId), [jobId])
  const [running, setRunning] = useState(false)
  const [runError, setRunError] = useState(null)

  // A job started inline finishes in a background task, so poll while it runs.
  useEffect(() => {
    if (data?.status !== 'running' && data?.status !== 'queued') return undefined
    const timer = setInterval(reload, 2500)
    return () => clearInterval(timer)
  }, [data?.status, reload])

  if (loading) return <LoadingState label="Loading job" />
  if (error) return <ErrorState error={error} onRetry={reload} />

  const job = data
  const report = job.report || {}
  const summary = report.summary || {}
  const robots = report.robots || {}
  const gate = report.permission_gate

  async function handleRun() {
    setRunError(null)
    setRunning(true)
    try {
      await api.runJob(job.id)
      reload()
    } catch (err) {
      setRunError(err.message)
    } finally {
      setRunning(false)
    }
  }

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs text-neutral-500">
            <Link to="/jobs" className="hover:underline">
              Ingestion Jobs
            </Link>{' '}
            / {job.reference}
          </p>
          <h1 className="mt-1 font-mono text-lg font-semibold tracking-tight text-neutral-900">
            {job.reference}
          </h1>
          <p className="mt-1 text-sm text-neutral-500">
            {job.source_name} · {humanise(job.job_type)} · {humanise(job.scope)} · depth{' '}
            {job.max_depth} · limit {formatNumber(job.max_urls)}
          </p>
        </div>
        <div className="flex items-center gap-3">
          <StatusBadge status={job.status} />
          <Link to={`/sources/${job.source_id}/inventory`} className="btn-secondary">
            Inventory report
          </Link>
          {isAdmin && job.status !== 'running' ? (
            <button type="button" className="btn-primary" onClick={handleRun} disabled={running}>
              {running ? 'Running' : job.status === 'completed' ? 'Re-run audit' : 'Run audit'}
            </button>
          ) : null}
        </div>
      </header>

      {runError ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          {runError}
        </div>
      ) : null}

      {job.status === 'blocked_by_permission' ? (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-4">
          <p className="text-sm font-semibold text-amber-900">Blocked by the permission gate</p>
          <p className="mt-1 text-sm text-amber-800">{job.failure_reason}</p>
          {gate ? (
            <p className="mt-2 text-xs text-amber-700">
              Capability <code className="font-mono">{gate.capability}</code> · recorded status{' '}
              <code className="font-mono">{gate.status}</code>
            </p>
          ) : null}
          <Link to={`/sources/${job.source_id}`} className="btn-secondary mt-3">
            Record a permission
          </Link>
        </div>
      ) : null}

      {job.status === 'failed' ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
          <p className="font-semibold">Job failed</p>
          <p className="mt-1">{job.failure_reason}</p>
        </div>
      ) : null}

      {report.content_retained === false ? (
        <div className="rounded-lg border border-foundry-200 bg-foundry-50 px-4 py-3 text-sm text-foundry-800">
          <strong>No content retained.</strong> This audit stored URL metadata only — no page
          text, tables, PDFs or images were saved.
        </div>
      ) : null}

      {job.status === 'completed' ? (
        <>
          <section>
            <h2 className="mb-3 text-sm font-semibold text-neutral-700">Discovery summary</h2>
            <div className="grid gap-3 sm:grid-cols-3 xl:grid-cols-6">
              <Stat label="URLs discovered" value={summary.urls_discovered} />
              <Stat label="Internal" value={summary.internal_urls} />
              <Stat label="External" value={summary.external_urls} />
              <Stat label="Metadata fetched" value={summary.urls_with_metadata} />
              <Stat label="Robots disallowed" value={summary.robots_disallowed} />
              <Stat label="Documents found" value={summary.documents_detected} />
            </div>
          </section>

          <section className="grid gap-4 lg:grid-cols-2">
            <div className="card">
              <div className="border-b border-neutral-200 px-5 py-3">
                <h2 className="text-sm font-semibold text-neutral-800">robots.txt</h2>
              </div>
              <div className="card-pad space-y-3 text-sm">
                <p className="break-all font-mono text-xs text-neutral-600">{robots.url}</p>
                <p>
                  Status:{' '}
                  <span className="font-medium">
                    {robots.exists ? `found (HTTP ${robots.http_status})` : 'not available'}
                  </span>
                </p>
                {robots.crawl_delay_for_us !== null &&
                robots.crawl_delay_for_us !== undefined ? (
                  <p>Crawl-delay honoured: {robots.crawl_delay_for_us}s</p>
                ) : null}
                {(robots.groups || []).map((group, index) => (
                  <div key={index} className="rounded-lg bg-neutral-50 p-3 text-xs">
                    <p className="font-semibold text-neutral-700">
                      User-agent: {group.user_agents.join(', ')}
                    </p>
                    {group.disallow?.length ? (
                      <p className="mt-1 font-mono text-neutral-600">
                        Disallow: {group.disallow.join(' · ')}
                      </p>
                    ) : null}
                    {group.allow?.length ? (
                      <p className="font-mono text-neutral-600">
                        Allow: {group.allow.join(' · ')}
                      </p>
                    ) : null}
                  </div>
                ))}
                {robots.interpretation ? (
                  <p className="rounded-lg bg-amber-50 p-3 text-xs text-amber-800">
                    {robots.interpretation}
                  </p>
                ) : null}
              </div>
            </div>

            <div className="card">
              <div className="border-b border-neutral-200 px-5 py-3">
                <h2 className="text-sm font-semibold text-neutral-800">Sitemaps</h2>
              </div>
              {(report.sitemaps || []).length === 0 ? (
                <p className="px-5 py-6 text-sm text-neutral-500">
                  No sitemap was located at the declared or conventional locations.
                </p>
              ) : (
                <ul className="divide-y divide-neutral-100">
                  {report.sitemaps.map((sitemap) => (
                    <li key={sitemap.url} className="px-5 py-3">
                      <p className="break-all font-mono text-xs text-neutral-700">
                        {sitemap.url}
                      </p>
                      <p className="mt-1 text-xs text-neutral-500">
                        HTTP {sitemap.http_status ?? '--'} ·{' '}
                        {sitemap.is_index ? 'sitemap index' : `${sitemap.entry_count} entries`}
                        {sitemap.declared_in_robots ? ' · declared in robots.txt' : ''}
                        {sitemap.error ? ` · ${sitemap.error}` : ''}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>

          <section className="card overflow-hidden">
            <div className="border-b border-neutral-200 px-5 py-3">
              <h2 className="text-sm font-semibold text-neutral-800">Section classification</h2>
            </div>
            {Object.keys(report.sections || {}).length === 0 ? (
              <p className="px-5 py-6 text-sm text-neutral-500">No sections classified.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-neutral-200">
                  <thead className="bg-neutral-50">
                    <tr>
                      <th className="th">Section</th>
                      <th className="th">Inferred category</th>
                      <th className="th text-right">URLs</th>
                      <th className="th text-right">Documents</th>
                      <th className="th text-right">Disallowed</th>
                      <th className="th">Languages</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-100">
                    {Object.entries(report.sections).map(([key, section]) => (
                      <tr key={key}>
                        <td className="td font-medium">{section.label}</td>
                        <td className="td text-xs">
                          {section.inferred_category
                            ? section.inferred_category.replace(/_/g, ' ')
                            : 'unclassified'}
                        </td>
                        <td className="td text-right tabular-nums">{section.url_count}</td>
                        <td className="td text-right tabular-nums">{section.documents}</td>
                        <td className="td text-right tabular-nums">
                          {section.robots_disallowed}
                        </td>
                        <td className="td text-xs">
                          {Object.entries(section.languages || {})
                            .map(([lang, count]) => `${lang} (${count})`)
                            .join(', ') || '--'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="grid gap-4 lg:grid-cols-2">
            <div className="card">
              <div className="border-b border-neutral-200 px-5 py-3">
                <h2 className="text-sm font-semibold text-neutral-800">External domains</h2>
                <p className="mt-0.5 text-xs text-neutral-500">
                  Catalogued as candidates. Never fetched by this job.
                </p>
              </div>
              {Object.keys(report.external_domains || {}).length === 0 ? (
                <p className="px-5 py-6 text-sm text-neutral-500">
                  No external domains were referenced.
                </p>
              ) : (
                <ul className="divide-y divide-neutral-100">
                  {Object.entries(report.external_domains).map(([domain, count]) => (
                    <li
                      key={domain}
                      className="flex items-center justify-between px-5 py-2.5 text-sm"
                    >
                      <span className="font-mono text-xs text-neutral-700">{domain}</span>
                      <span className="tabular-nums text-neutral-500">{count} refs</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="card">
              <div className="border-b border-neutral-200 px-5 py-3">
                <h2 className="text-sm font-semibold text-neutral-800">
                  Policy documents to read
                </h2>
              </div>
              {(report.policy_documents || []).length === 0 ? (
                <p className="px-5 py-6 text-sm text-neutral-500">
                  No disclaimer or terms pages were located during this audit.
                </p>
              ) : (
                <ul className="divide-y divide-neutral-100">
                  {report.policy_documents.map((doc) => (
                    <li key={doc.url} className="px-5 py-3">
                      <p className="break-all font-mono text-xs text-neutral-700">{doc.url}</p>
                      <p className="mt-1 text-xs text-amber-700">{doc.note}</p>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>

          <JobUrlTable jobId={job.id} jobReference={job.reference} />

          <section className="card">
            <div className="border-b border-neutral-200 px-5 py-3">
              <h2 className="text-sm font-semibold text-neutral-800">
                Discovery errors ({(report.errors || []).length})
              </h2>
            </div>
            {(report.errors || []).length === 0 ? (
              <p className="px-5 py-6 text-sm text-neutral-500">No errors were recorded.</p>
            ) : (
              <ul className="divide-y divide-neutral-100">
                {report.errors.map((err, index) => (
                  <li key={index} className="px-5 py-3">
                    <p className="break-all font-mono text-xs text-neutral-700">{err.url}</p>
                    <p className="mt-1 text-xs text-rose-700">
                      [{err.stage}] {err.message}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {(report.notes || []).length ? (
            <section className="card card-pad">
              <h2 className="text-sm font-semibold text-neutral-800">Audit notes</h2>
              <ul className="mt-2 space-y-1.5 text-sm text-neutral-600">
                {report.notes.map((note) => (
                  <li key={note} className="flex gap-2">
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-neutral-400" />
                    <span>{note}</span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </>
      ) : null}

      <p className="text-xs text-neutral-500">
        Created {formatDateTime(job.created_at)} · Started {formatDateTime(job.started_at)} ·
        Finished {formatDateTime(job.finished_at)}
      </p>
    </div>
  )
}
