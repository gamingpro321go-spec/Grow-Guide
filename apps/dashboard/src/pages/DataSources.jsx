import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../lib/api.js'
import { formatDateTime, useApi } from '../lib/useApi.js'
import { EmptyState, ErrorState, LoadingState, PermissionBadge } from '../components/States.jsx'

const FILTERS = [
  { value: '', label: 'All' },
  { value: 'pending', label: 'Pending' },
  { value: 'discovery_allowed', label: 'Discovery allowed' },
  { value: 'extraction_allowed', label: 'Extraction allowed' },
  { value: 'restricted', label: 'Restricted' },
  { value: 'rejected', label: 'Rejected' },
]

export default function DataSources() {
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')
  const { data, error, loading, reload } = useApi(
    () => api.sources({ ...(status && { permission_status: status }), ...(search && { search }) }),
    [status, search],
  )

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-neutral-900">Data Sources</h1>
          <p className="mt-1 text-sm text-neutral-500">
            Registered websites and their current permission position.
          </p>
        </div>
        <Link to="/collector" className="btn-primary">
          Register website
        </Link>
      </header>

      <div className="card card-pad flex flex-wrap items-end gap-4">
        <div className="min-w-[220px] flex-1">
          <label className="label" htmlFor="search">
            Search
          </label>
          <input
            id="search"
            className="input"
            placeholder="Name or domain"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="status">
            Permission
          </label>
          <select
            id="status"
            className="input"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            {FILTERS.map((f) => (
              <option key={f.value} value={f.value}>
                {f.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="card overflow-hidden">
        {loading ? (
          <LoadingState label="Loading sources" />
        ) : error ? (
          <ErrorState error={error} onRetry={reload} />
        ) : data.length === 0 ? (
          <EmptyState
            title={search || status ? 'No sources match this filter' : 'No sources registered yet'}
            description={
              search || status
                ? 'Try clearing the filters.'
                : 'Register an agricultural website to begin a discovery-only audit.'
            }
            action={
              <Link to="/collector" className="btn-primary">
                Register website
              </Link>
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-neutral-200">
              <thead className="bg-neutral-50">
                <tr>
                  <th className="th">Source</th>
                  <th className="th">Domain</th>
                  <th className="th">Category</th>
                  <th className="th">Region</th>
                  <th className="th">Scope</th>
                  <th className="th">Permission</th>
                  <th className="th">Registered</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {data.map((source) => (
                  <tr key={source.id} className="hover:bg-neutral-50">
                    <td className="td">
                      <Link
                        to={`/sources/${source.id}`}
                        className="font-medium text-foundry-700 hover:underline"
                      >
                        {source.name}
                      </Link>
                      {source.organisation ? (
                        <p className="text-xs text-neutral-500">{source.organisation}</p>
                      ) : null}
                    </td>
                    <td className="td font-mono text-xs">{source.domain}</td>
                    <td className="td">{source.category.replace(/_/g, ' ')}</td>
                    <td className="td">{source.region || '--'}</td>
                    <td className="td text-xs">
                      {source.collection_scope.replace(/_/g, ' ')} · depth {source.crawl_depth}
                    </td>
                    <td className="td">
                      <PermissionBadge status={source.permission_status} />
                    </td>
                    <td className="td whitespace-nowrap text-xs text-neutral-500">
                      {formatDateTime(source.created_at)}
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
