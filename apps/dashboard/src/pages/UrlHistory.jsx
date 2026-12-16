import { Link, useParams } from 'react-router-dom'
import { api } from '../lib/api.js'
import { formatBytes, formatDateTime, useApi } from '../lib/useApi.js'
import { ErrorState, LoadingState, StatusBadge } from '../components/States.jsx'

function Field({ label, children }) {
  return (
    <div>
      <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">{label}</p>
      <p className="mt-1 break-all text-sm text-neutral-800">{children ?? '--'}</p>
    </div>
  )
}

/**
 * Every discovery job's observation of one URL, oldest first.
 *
 * This screen exists because a URL's findings change between audits: a page
 * can start returning 404, switch language, or move section. Each audit's own
 * answer is kept, so the timeline is readable rather than overwritten.
 */
export default function UrlHistory() {
  const { pageId } = useParams()
  const { data, error, loading, reload } = useApi(
    () => api.pageObservations(pageId),
    [pageId],
  )

  if (loading) return <LoadingState label="Loading URL history" />
  if (error) return <ErrorState error={error} onRetry={reload} />

  const { page, observations, note } = data

  return (
    <div className="space-y-5">
      <header>
        <p className="text-xs text-neutral-500">
          <Link to="/jobs" className="hover:underline">
            Ingestion Jobs
          </Link>{' '}
          / URL history
        </p>
        <h1 className="mt-1 break-all font-mono text-base font-semibold text-neutral-900">
          {page.canonical_url}
        </h1>
        <p className="mt-1 text-sm text-neutral-500">{note}</p>
      </header>

      <section className="card card-pad">
        <h2 className="text-sm font-semibold text-neutral-800">Current record</h2>
        <div className="mt-3 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Latest status">
            <StatusBadge status={page.status} />
          </Field>
          <Field label="Section">{page.section_label || page.section}</Field>
          <Field label="Observations">{page.observation_count}</Field>
          <Field label="Classifier rules">
            {page.section_rule_version ? `v${page.section_rule_version}` : null}
          </Field>
          <Field label="First seen">{formatDateTime(page.first_seen_at)}</Field>
          <Field label="Last seen">{formatDateTime(page.last_seen_at)}</Field>
          <Field label="Latest content type">{page.content_type}</Field>
          <Field label="Latest language">{page.detected_language}</Field>
        </div>
      </section>

      <section className="card overflow-hidden">
        <div className="border-b border-neutral-200 px-5 py-3">
          <h2 className="text-sm font-semibold text-neutral-800">
            Observation timeline ({observations.length})
          </h2>
          <p className="mt-0.5 text-xs text-neutral-500">
            One row per discovery job. Rows are immutable once written.
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-neutral-200">
            <thead className="bg-neutral-50">
              <tr>
                <th className="th">Observed</th>
                <th className="th">Job</th>
                <th className="th">Status</th>
                <th className="th">HTTP</th>
                <th className="th">Type</th>
                <th className="th">Size</th>
                <th className="th">Lang</th>
                <th className="th">Section</th>
                <th className="th">Title</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-100">
              {observations.map((item) => (
                <tr key={item.id} className="hover:bg-neutral-50">
                  <td className="td whitespace-nowrap text-xs text-neutral-500">
                    {formatDateTime(item.observed_at)}
                  </td>
                  <td className="td text-xs">
                    <Link
                      to={`/jobs/${item.job_id}`}
                      className="font-mono text-foundry-700 hover:underline"
                    >
                      {item.job_reference || item.job_id.slice(0, 8)}
                    </Link>
                  </td>
                  <td className="td">
                    <StatusBadge status={item.status} />
                  </td>
                  <td className="td text-xs tabular-nums">{item.http_status ?? '--'}</td>
                  <td className="td text-xs">{item.content_type || '--'}</td>
                  <td className="td text-xs tabular-nums">
                    {item.content_length === null || item.content_length === undefined
                      ? '--'
                      : formatBytes(item.content_length)}
                  </td>
                  <td className="td text-xs">{item.detected_language || '--'}</td>
                  <td className="td text-xs">
                    {item.section_label || item.section || '--'}
                    {item.section_rule_version ? (
                      <span className="mt-0.5 block font-mono text-[11px] text-neutral-400">
                        v{item.section_rule_version}
                      </span>
                    ) : null}
                  </td>
                  <td className="td max-w-xs text-xs text-neutral-600">{item.title || '--'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
