import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../lib/api.js'
import { formatBytes, formatNumber, humanise, useApi } from '../lib/useApi.js'
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PermissionBadge,
  StatusBadge,
} from '../components/States.jsx'

const PAGE_SIZE = 50

const STATUS_OPTIONS = [
  '',
  'discovered',
  'robots_disallowed',
  'out_of_scope',
  'external',
  'error',
  'extracted',
]

function UrlTable({ sourceId }) {
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)

  const { data, error, loading, reload } = useApi(
    () =>
      api.pages(sourceId, {
        limit: PAGE_SIZE,
        offset,
        ...(status && { status }),
        ...(search && { search }),
      }),
    [sourceId, status, search, offset],
  )

  return (
    <section className="card overflow-hidden">
      <div className="flex flex-wrap items-end gap-4 border-b border-neutral-200 px-5 py-3">
        <h2 className="mr-auto text-sm font-semibold text-neutral-800">Discovered URL inventory</h2>
        <div>
          <label className="label" htmlFor="url-search">
            Search
          </label>
          <input
            id="url-search"
            className="input"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setOffset(0)
            }}
            placeholder="URL or title"
          />
        </div>
        <div>
          <label className="label" htmlFor="url-status">
            Status
          </label>
          <select
            id="url-status"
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

      {loading ? (
        <LoadingState label="Loading URLs" />
      ) : error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : data.items.length === 0 ? (
        <EmptyState
          title="No URLs match"
          description="Run a discovery audit, or clear the filters."
        />
      ) : (
        <>
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-neutral-200">
              <thead className="bg-neutral-50">
                <tr>
                  <th className="th">URL</th>
                  <th className="th">Section</th>
                  <th className="th">Status</th>
                  <th className="th">HTTP</th>
                  <th className="th">Content type</th>
                  <th className="th text-right">Size</th>
                  <th className="th">Lang</th>
                  <th className="th">Found via</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {data.items.map((page) => (
                  <tr key={page.id} className="hover:bg-neutral-50">
                    <td className="td max-w-md">
                      <p className="break-all font-mono text-xs text-neutral-700">
                        {page.canonical_url}
                      </p>
                      {page.title ? (
                        <p className="mt-0.5 text-xs text-neutral-500">{page.title}</p>
                      ) : null}
                    </td>
                    <td className="td text-xs">{page.section_label || '--'}</td>
                    <td className="td">
                      <StatusBadge status={page.status} />
                    </td>
                    <td className="td text-xs tabular-nums">{page.http_status ?? '--'}</td>
                    <td className="td text-xs">{page.content_type || '--'}</td>
                    <td className="td text-right text-xs tabular-nums">
                      {formatBytes(page.content_length)}
                    </td>
                    <td className="td text-xs">{page.detected_language || '--'}</td>
                    <td className="td text-xs">{page.discovered_via || '--'}</td>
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
    </section>
  )
}

export default function Inventory() {
  const { sourceId } = useParams()
  const { data, error, loading, reload } = useApi(() => api.inventory(sourceId), [sourceId])

  if (loading) return <LoadingState label="Building inventory report" />
  if (error) return <ErrorState error={error} onRetry={reload} />

  const { source, latest_job: job, totals } = data

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs text-neutral-500">
            <Link to={`/sources/${source.id}`} className="hover:underline">
              {source.name}
            </Link>{' '}
            / inventory
          </p>
          <h1 className="mt-1 text-lg font-semibold tracking-tight text-neutral-900">
            Final inventory report
          </h1>
          <p className="mt-1 font-mono text-sm text-neutral-500">{source.base_url}</p>
        </div>
        <div className="flex items-center gap-3">
          <PermissionBadge status={source.permission_status} />
          {job ? (
            <Link to={`/jobs/${job.id}`} className="btn-secondary">
              {job.reference}
            </Link>
          ) : null}
        </div>
      </header>

      {!job ? (
        <EmptyState
          title="No discovery audit has been run"
          description="Start a discovery-only audit from the source page to build the inventory."
          action={
            <Link to={`/sources/${source.id}`} className="btn-primary">
              Open source
            </Link>
          }
        />
      ) : (
        <>
          <section className="grid gap-3 sm:grid-cols-3 xl:grid-cols-6">
            {[
              ['Total URLs', totals.urls_total],
              ['Internal', totals.urls_internal],
              ['External', totals.urls_external],
              ['Documents', totals.documents_detected],
              ['Sections', totals.sections],
              ['External domains', totals.external_domains],
            ].map(([label, value]) => (
              <div key={label} className="card card-pad">
                <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
                  {label}
                </p>
                <p className="mt-1 text-xl font-semibold tabular-nums text-neutral-900">
                  {formatNumber(value)}
                </p>
              </div>
            ))}
          </section>

          <section className="grid gap-4 lg:grid-cols-3">
            <div className="card">
              <div className="border-b border-neutral-200 px-5 py-3">
                <h2 className="text-sm font-semibold text-neutral-800">Status breakdown</h2>
              </div>
              <ul className="divide-y divide-neutral-100">
                {Object.entries(data.status_breakdown).map(([key, count]) => (
                  <li key={key} className="flex items-center justify-between px-5 py-2.5">
                    <StatusBadge status={key} />
                    <span className="text-sm tabular-nums text-neutral-600">{count}</span>
                  </li>
                ))}
              </ul>
            </div>

            <div className="card">
              <div className="border-b border-neutral-200 px-5 py-3">
                <h2 className="text-sm font-semibold text-neutral-800">Content types</h2>
              </div>
              {Object.keys(data.content_types).length === 0 ? (
                <p className="px-5 py-6 text-sm text-neutral-500">No metadata recorded.</p>
              ) : (
                <ul className="divide-y divide-neutral-100">
                  {Object.entries(data.content_types).map(([type, count]) => (
                    <li
                      key={type}
                      className="flex items-center justify-between px-5 py-2.5 text-sm"
                    >
                      <span className="font-mono text-xs text-neutral-700">{type}</span>
                      <span className="tabular-nums text-neutral-600">{count}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="card">
              <div className="border-b border-neutral-200 px-5 py-3">
                <h2 className="text-sm font-semibold text-neutral-800">Languages detected</h2>
              </div>
              {Object.keys(data.languages).length === 0 ? (
                <p className="px-5 py-6 text-sm text-neutral-500">
                  No page declared a language and no Tamil script was detected.
                </p>
              ) : (
                <ul className="divide-y divide-neutral-100">
                  {Object.entries(data.languages).map(([lang, count]) => (
                    <li
                      key={lang}
                      className="flex items-center justify-between px-5 py-2.5 text-sm"
                    >
                      <span className="font-mono text-xs text-neutral-700">{lang}</span>
                      <span className="tabular-nums text-neutral-600">{count}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>

          <section className="card overflow-hidden">
            <div className="border-b border-neutral-200 px-5 py-3">
              <h2 className="text-sm font-semibold text-neutral-800">Section classifications</h2>
            </div>
            {data.sections.length === 0 ? (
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
                      <th className="th text-right">Errors</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-100">
                    {data.sections.map((section) => (
                      <tr key={section.section}>
                        <td className="td font-medium">{section.label}</td>
                        <td className="td text-xs">
                          {section.inferred_category?.replace(/_/g, ' ') || 'unclassified'}
                        </td>
                        <td className="td text-right tabular-nums">{section.url_count}</td>
                        <td className="td text-right tabular-nums">{section.document_count}</td>
                        <td className="td text-right tabular-nums">
                          {section.robots_disallowed}
                        </td>
                        <td className="td text-right tabular-nums">{section.error_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="card overflow-hidden">
            <div className="border-b border-neutral-200 px-5 py-3">
              <h2 className="text-sm font-semibold text-neutral-800">External domains</h2>
              <p className="mt-0.5 text-xs text-neutral-500">
                Each needs its own source registration and its own permission before collection.
              </p>
            </div>
            {data.external_domains.length === 0 ? (
              <p className="px-5 py-6 text-sm text-neutral-500">
                No external domains were referenced.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-neutral-200">
                  <thead className="bg-neutral-50">
                    <tr>
                      <th className="th">Domain</th>
                      <th className="th text-right">References</th>
                      <th className="th">Registered as a source</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-100">
                    {data.external_domains.map((domain) => (
                      <tr key={domain.domain}>
                        <td className="td font-mono text-xs">{domain.domain}</td>
                        <td className="td text-right tabular-nums">{domain.reference_count}</td>
                        <td className="td">
                          <span
                            className={`chip ${
                              domain.is_registered
                                ? 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200'
                                : 'bg-neutral-100 text-neutral-600'
                            }`}
                          >
                            {domain.is_registered ? 'Registered' : 'Candidate'}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="card card-pad">
            <h2 className="text-sm font-semibold text-neutral-800">Permission gaps</h2>
            <ul className="mt-2 space-y-1.5 text-sm text-neutral-600">
              {data.permission_gaps.map((gap) => (
                <li key={gap} className="flex gap-2">
                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" />
                  <span>{gap}</span>
                </li>
              ))}
            </ul>
          </section>

          {data.errors.length ? (
            <section className="card">
              <div className="border-b border-neutral-200 px-5 py-3">
                <h2 className="text-sm font-semibold text-neutral-800">
                  Discovery errors ({data.errors.length})
                </h2>
              </div>
              <ul className="divide-y divide-neutral-100">
                {data.errors.map((err, index) => (
                  <li key={index} className="px-5 py-3">
                    <p className="break-all font-mono text-xs text-neutral-700">{err.url}</p>
                    <p className="mt-1 text-xs text-rose-700">
                      [{err.stage}] {err.message}
                    </p>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          <UrlTable sourceId={source.id} />
        </>
      )}
    </div>
  )
}
