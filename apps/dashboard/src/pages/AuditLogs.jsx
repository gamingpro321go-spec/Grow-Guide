import { useState } from 'react'
import { api } from '../lib/api.js'
import { formatDateTime, formatNumber, useApi } from '../lib/useApi.js'
import { EmptyState, ErrorState, LoadingState } from '../components/States.jsx'

const PAGE_SIZE = 50

export default function AuditLogs() {
  const [action, setAction] = useState('')
  const [offset, setOffset] = useState(0)
  const { data, error, loading, reload } = useApi(
    () => api.auditLogs({ limit: PAGE_SIZE, offset, ...(action && { action }) }),
    [action, offset],
  )

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-neutral-900">Audit Logs</h1>
          <p className="mt-1 text-sm text-neutral-500">
            Append-only record of every administrative action. Rows are never modified or deleted.
          </p>
        </div>
        <div>
          <label className="label" htmlFor="action">
            Action
          </label>
          <input
            id="action"
            className="input font-mono"
            placeholder="e.g. source.permission_recorded"
            value={action}
            onChange={(e) => {
              setAction(e.target.value)
              setOffset(0)
            }}
          />
        </div>
      </header>

      <div className="card overflow-hidden">
        {loading ? (
          <LoadingState label="Loading audit trail" />
        ) : error ? (
          <ErrorState error={error} onRetry={reload} />
        ) : data.items.length === 0 ? (
          <EmptyState
            title={action ? 'No events match this action' : 'No audit events recorded'}
            description="Events appear as soon as an administrator registers a source or records a permission."
          />
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-neutral-200">
                <thead className="bg-neutral-50">
                  <tr>
                    <th className="th">When</th>
                    <th className="th">Action</th>
                    <th className="th">Actor</th>
                    <th className="th">Entity</th>
                    <th className="th">Summary</th>
                    <th className="th">Outcome</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {data.items.map((entry) => (
                    <tr key={entry.id} className="hover:bg-neutral-50">
                      <td className="td whitespace-nowrap text-xs text-neutral-500">
                        {formatDateTime(entry.created_at)}
                      </td>
                      <td className="td font-mono text-xs">{entry.action}</td>
                      <td className="td text-xs">{entry.actor_email || 'anonymous'}</td>
                      <td className="td text-xs">{entry.entity_type || '--'}</td>
                      <td className="td max-w-md text-xs">{entry.summary || '--'}</td>
                      <td className="td">
                        <span
                          className={`chip ${
                            entry.outcome === 'success'
                              ? 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200'
                              : entry.outcome === 'blocked'
                                ? 'bg-amber-50 text-amber-800 ring-1 ring-amber-200'
                                : 'bg-rose-50 text-rose-700 ring-1 ring-rose-200'
                          }`}
                        >
                          {entry.outcome}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="flex items-center justify-between border-t border-neutral-200 px-5 py-3 text-sm text-neutral-600">
              <span>
                {offset + 1}–{Math.min(offset + PAGE_SIZE, data.total)} of{' '}
                {formatNumber(data.total)}
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                >
                  Previous
                </button>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={offset + PAGE_SIZE >= data.total}
                  onClick={() => setOffset(offset + PAGE_SIZE)}
                >
                  Next
                </button>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
