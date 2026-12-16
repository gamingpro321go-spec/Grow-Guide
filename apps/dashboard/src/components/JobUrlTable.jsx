import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../lib/api.js'
import { formatBytes, formatNumber, humanise, useApi } from '../lib/useApi.js'
import { EmptyState, ErrorState, LoadingState, StatusBadge } from './States.jsx'

const PAGE_SIZE = 50

/**
 * The URLs ONE discovery job observed, with the metadata that job recorded.
 *
 * These rows belong to this job permanently. A later audit of the same site
 * writes its own rows and never edits these, so re-running an audit no longer
 * takes the earlier job's URLs away from it.
 */
export default function JobUrlTable({ jobId, jobReference }) {
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [offset, setOffset] = useState(0)

  const { data, error, loading, reload } = useApi(
    () =>
      api.jobPages(jobId, {
        limit: PAGE_SIZE,
        offset,
        ...(status && { status }),
        ...(search && { search }),
      }),
    [jobId, status, search, offset],
  )

  return (
    <section className="card overflow-hidden">
      <div className="flex flex-wrap items-end gap-4 border-b border-neutral-200 px-5 py-3">
        <div className="mr-auto">
          <h2 className="text-sm font-semibold text-neutral-800">
            URLs observed by this job
          </h2>
          <p className="mt-0.5 text-xs text-neutral-500">
            Recorded by {jobReference || 'this audit'} at the time it ran. Metadata only — no
            page content is retained.
          </p>
        </div>
        <div>
          <label className="label" htmlFor="job-url-search">
            Search
          </label>
          <input
            id="job-url-search"
            className="input"
            placeholder="URL or title"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setOffset(0)
            }}
          />
        </div>
        <div>
          <label className="label" htmlFor="job-url-status">
            Status
          </label>
          <select
            id="job-url-status"
            className="input"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value)
              setOffset(0)
            }}
          >
            {['', 'discovered', 'robots_disallowed', 'out_of_scope', 'external', 'error'].map(
              (value) => (
                <option key={value} value={value}>
                  {value ? humanise(value) : 'All'}
                </option>
              ),
            )}
          </select>
        </div>
      </div>

      {loading ? (
        <LoadingState label="Loading this job's URLs" />
      ) : error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : data.items.length === 0 ? (
        <EmptyState
          title={search || status ? 'No URLs match this filter' : 'No URLs recorded'}
          description="This job has no URL observations attributed to it."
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
                  <th className="th">Type</th>
                  <th className="th">Size</th>
                  <th className="th">Lang</th>
                  <th className="th">Depth</th>
                  <th className="th">History</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {data.items.map((item) => (
                  <tr key={item.id} className="hover:bg-neutral-50">
                    <td className="td max-w-md">
                      <span className="block break-all font-mono text-xs text-neutral-700">
                        {item.canonical_url}
                      </span>
                      {item.title ? (
                        <span className="mt-0.5 block text-xs text-neutral-500">
                          {item.title}
                        </span>
                      ) : null}
                    </td>
                    <td className="td text-xs">
                      {item.section_label || item.section || '--'}
                      {item.section_rule_version ? (
                        <span className="mt-0.5 block font-mono text-[11px] text-neutral-400">
                          rules v{item.section_rule_version}
                        </span>
                      ) : null}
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
                    <td className="td text-xs tabular-nums">{item.discovery_depth}</td>
                    <td className="td text-xs">
                      <Link
                        to={`/urls/${item.page_id}`}
                        className="text-foundry-700 hover:underline"
                      >
                        History
                      </Link>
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
    </section>
  )
}
