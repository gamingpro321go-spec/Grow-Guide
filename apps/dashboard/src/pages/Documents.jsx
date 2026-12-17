import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../lib/api.js'
import { useAuth } from '../lib/auth.jsx'
import { formatBytes, formatDateTime, formatNumber, humanise, useApi } from '../lib/useApi.js'
import { EmptyState, ErrorState, LoadingState, StatusBadge } from '../components/States.jsx'

const PAGE_SIZE = 25

const STATUS_OPTIONS = [
  '',
  'discovered',
  'fetched',
  'extracted',
  'needs_review',
  'approved',
  'rejected',
  'extraction_failed',
  'permission_blocked',
  'archived',
]

function Stat({ label, value, tone }) {
  return (
    <div className="card card-pad">
      <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">{label}</p>
      <p
        className={`mt-1 text-2xl font-semibold tabular-nums ${
          tone === 'warn' && value > 0 ? 'text-amber-700' : 'text-neutral-900'
        }`}
      >
        {formatNumber(value)}
      </p>
    </div>
  )
}

export default function Documents() {
  const { isAdmin } = useAuth()
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const [busyId, setBusyId] = useState(null)
  const [actionError, setActionError] = useState(null)

  const stats = useApi(() => api.documentStatistics(), [])
  const list = useApi(
    () =>
      api.documents({
        limit: PAGE_SIZE,
        offset,
        ...(status && { status }),
        ...(search && { search }),
      }),
    [status, search, offset],
  )

  async function runAction(id, action) {
    setActionError(null)
    setBusyId(id)
    try {
      if (action === 'ingest') await api.ingestDocument(id)
      else await api.reprocessDocument(id)
      list.reload()
      stats.reload()
    } catch (err) {
      setActionError(err.message)
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-lg font-semibold tracking-tight text-neutral-900">Documents</h1>
        <p className="mt-1 text-sm text-neutral-500">
          Retained source documents and their extraction state. A document can only be fetched
          once its source records <code className="font-mono">extraction_allowed</code> with a
          legal basis.
        </p>
      </header>

      {stats.loading ? (
        <LoadingState label="Loading document statistics" />
      ) : stats.error ? (
        <ErrorState error={stats.error} onRetry={stats.reload} />
      ) : (
        <section className="grid gap-3 sm:grid-cols-3 xl:grid-cols-5">
          <Stat label="Documents" value={stats.data.total} />
          <Stat label="Sections" value={stats.data.sections} />
          <Stat label="Awaiting review" value={stats.data.needs_review} tone="warn" />
          <Stat label="Extraction failed" value={stats.data.failed} tone="warn" />
          <Stat
            label="Blocked by permission"
            value={stats.data.blocked_by_permission}
            tone="warn"
          />
        </section>
      )}

      {stats.data && Object.keys(stats.data.by_category || {}).length > 0 ? (
        <section className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Agricultural categories</h2>
          </div>
          <div className="flex flex-wrap gap-2 p-5">
            {Object.entries(stats.data.by_category).map(([key, count]) => (
              <span key={key} className="chip bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200">
                {humanise(key)} · {count}
              </span>
            ))}
          </div>
        </section>
      ) : null}

      <div className="card card-pad flex flex-wrap items-end gap-4">
        <div className="min-w-[220px] flex-1">
          <label className="label" htmlFor="doc-search">
            Search
          </label>
          <input
            id="doc-search"
            className="input"
            placeholder="Title, URL or author"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setOffset(0)
            }}
          />
        </div>
        <div>
          <label className="label" htmlFor="doc-status">
            Status
          </label>
          <select
            id="doc-status"
            className="input"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value)
              setOffset(0)
            }}
          >
            {STATUS_OPTIONS.map((s) => (
              <option key={s} value={s}>
                {s ? humanise(s) : 'All'}
              </option>
            ))}
          </select>
        </div>
      </div>

      {actionError ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          {actionError}
        </div>
      ) : null}

      <div className="card overflow-hidden">
        {list.loading ? (
          <LoadingState label="Loading documents" />
        ) : list.error ? (
          <ErrorState error={list.error} onRetry={list.reload} />
        ) : list.data.items.length === 0 ? (
          <EmptyState
            title={search || status ? 'No documents match' : 'No documents retained yet'}
            description={
              search || status
                ? 'Try clearing the filters.'
                : 'Documents appear once a source has extraction permission and a document has been registered from the discovery inventory.'
            }
            action={
              <Link to="/sources" className="btn-primary">
                Go to data sources
              </Link>
            }
          />
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-neutral-200">
                <thead className="bg-neutral-50">
                  <tr>
                    <th className="th">Document</th>
                    <th className="th">Status</th>
                    <th className="th">Type</th>
                    <th className="th">Lang</th>
                    <th className="th text-right">Sections</th>
                    <th className="th text-right">Quality</th>
                    <th className="th text-right">Rev</th>
                    <th className="th">Extracted</th>
                    {isAdmin ? <th className="th">Actions</th> : null}
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {list.data.items.map((doc) => (
                    <tr key={doc.id} className="hover:bg-neutral-50">
                      <td className="td max-w-md">
                        <Link
                          to={`/documents/${doc.id}`}
                          className="font-medium text-foundry-700 hover:underline"
                        >
                          {doc.title || '(untitled)'}
                        </Link>
                        <p className="break-all font-mono text-xs text-neutral-500">{doc.url}</p>
                        {doc.source_name ? (
                          <p className="text-xs text-neutral-500">{doc.source_name}</p>
                        ) : null}
                      </td>
                      <td className="td">
                        <StatusBadge status={doc.status} />
                        {doc.status_reason ? (
                          <p className="mt-1 max-w-xs text-xs text-amber-700">
                            {doc.status_reason}
                          </p>
                        ) : null}
                      </td>
                      <td className="td text-xs">
                        {doc.document_type || '--'}
                        {doc.byte_size ? (
                          <p className="text-neutral-500">{formatBytes(doc.byte_size)}</p>
                        ) : null}
                      </td>
                      <td className="td text-xs">{doc.language || '--'}</td>
                      <td className="td text-right tabular-nums">{doc.section_count}</td>
                      <td className="td text-right tabular-nums text-xs">
                        {doc.extraction_quality === null ||
                        doc.extraction_quality === undefined
                          ? '--'
                          : doc.extraction_quality.toFixed(2)}
                      </td>
                      <td className="td text-right tabular-nums text-xs">{doc.revision}</td>
                      <td className="td whitespace-nowrap text-xs text-neutral-500">
                        {formatDateTime(doc.extracted_at)}
                      </td>
                      {isAdmin ? (
                        <td className="td">
                          <div className="flex gap-2">
                            <button
                              type="button"
                              className="btn-secondary px-2 py-1 text-xs"
                              disabled={busyId === doc.id}
                              onClick={() => runAction(doc.id, 'ingest')}
                            >
                              {busyId === doc.id ? '…' : 'Ingest'}
                            </button>
                            {doc.extracted_at ? (
                              <button
                                type="button"
                                className="btn-secondary px-2 py-1 text-xs"
                                disabled={busyId === doc.id}
                                onClick={() => runAction(doc.id, 'reprocess')}
                              >
                                Re-extract
                              </button>
                            ) : null}
                          </div>
                        </td>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="flex items-center justify-between border-t border-neutral-200 px-5 py-3 text-sm text-neutral-600">
              <span>
                {offset + 1}–{Math.min(offset + PAGE_SIZE, list.data.total)} of{' '}
                {formatNumber(list.data.total)}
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
                  disabled={offset + PAGE_SIZE >= list.data.total}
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
