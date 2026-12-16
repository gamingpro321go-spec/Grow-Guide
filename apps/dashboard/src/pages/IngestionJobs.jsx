import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../lib/api.js'
import { formatDateTime, formatNumber, humanise, useApi } from '../lib/useApi.js'
import { EmptyState, ErrorState, LoadingState, StatusBadge } from '../components/States.jsx'

const STATUSES = [
  '',
  'queued',
  'running',
  'completed',
  'failed',
  'blocked_by_permission',
  'cancelled',
]

export default function IngestionJobs() {
  const [status, setStatus] = useState('')
  const { data, error, loading, reload } = useApi(
    () => api.jobs({ ...(status && { status }) }),
    [status],
  )

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-neutral-900">
            Ingestion Jobs
          </h1>
          <p className="mt-1 text-sm text-neutral-500">
            Every collection run, including attempts blocked by the permission gate.
          </p>
        </div>
        <div className="flex items-end gap-3">
          <div>
            <label className="label" htmlFor="status">
              Status
            </label>
            <select
              id="status"
              className="input"
              value={status}
              onChange={(e) => setStatus(e.target.value)}
            >
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s ? humanise(s) : 'All'}
                </option>
              ))}
            </select>
          </div>
          <button type="button" className="btn-secondary" onClick={reload}>
            Refresh
          </button>
        </div>
      </header>

      <div className="card overflow-hidden">
        {loading ? (
          <LoadingState label="Loading jobs" />
        ) : error ? (
          <ErrorState error={error} onRetry={reload} />
        ) : data.length === 0 ? (
          <EmptyState
            title={status ? 'No jobs with this status' : 'No ingestion jobs yet'}
            description="Start a discovery-only audit from a registered source."
            action={
              <Link to="/sources" className="btn-primary">
                Go to data sources
              </Link>
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-neutral-200">
              <thead className="bg-neutral-50">
                <tr>
                  <th className="th">Reference</th>
                  <th className="th">Type</th>
                  <th className="th">Status</th>
                  <th className="th">Scope</th>
                  <th className="th text-right">URLs</th>
                  <th className="th text-right">Fetched</th>
                  <th className="th text-right">Disallowed</th>
                  <th className="th text-right">Errors</th>
                  <th className="th">Started</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {data.map((job) => (
                  <tr key={job.id} className="hover:bg-neutral-50">
                    <td className="td">
                      <Link
                        to={`/jobs/${job.id}`}
                        className="font-mono text-xs font-medium text-foundry-700 hover:underline"
                      >
                        {job.reference}
                      </Link>
                    </td>
                    <td className="td text-xs">{humanise(job.job_type)}</td>
                    <td className="td">
                      <StatusBadge status={job.status} />
                    </td>
                    <td className="td text-xs">{humanise(job.scope)}</td>
                    <td className="td text-right tabular-nums">
                      {formatNumber(job.urls_discovered)}
                    </td>
                    <td className="td text-right tabular-nums">
                      {formatNumber(job.urls_fetched)}
                    </td>
                    <td className="td text-right tabular-nums">
                      {formatNumber(job.urls_disallowed)}
                    </td>
                    <td className="td text-right tabular-nums">
                      {formatNumber(job.error_count)}
                    </td>
                    <td className="td whitespace-nowrap text-xs text-neutral-500">
                      {formatDateTime(job.started_at || job.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
