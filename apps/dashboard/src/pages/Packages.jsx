import { api } from '../lib/api.js'
import { useApi } from '../lib/useApi.js'
import { EmptyState, ErrorState, LoadingState } from '../components/States.jsx'

const ANDROID_ENDPOINTS = [
  ['GET', '/api/v1/packages', 'List packages with a published version'],
  ['GET', '/api/v1/packages/latest', 'Latest published version per package'],
  ['GET', '/api/v1/packages/{id}/manifest', 'Signed manifest with checksum and compatibility'],
  ['GET', '/api/v1/packages/{id}/download', 'SQLite artefact (Milestone 5)'],
  ['GET', '/api/v1/sync/changes', 'Incremental change feed (Milestone 6)'],
  ['POST', '/api/v1/sync/acknowledge', 'Client acknowledges an applied package (Milestone 6)'],
]

export default function Packages() {
  const { data, error, loading, reload } = useApi(() => api.packages(), [])

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-lg font-semibold tracking-tight text-neutral-900">
          Knowledge Packages
        </h1>
        <p className="mt-1 text-sm text-neutral-500">
          Versioned SQLite bundles distributed to the GrowGuide Android application.
        </p>
      </header>

      <div className="card overflow-hidden">
        <div className="border-b border-neutral-200 px-5 py-3">
          <h2 className="text-sm font-semibold text-neutral-800">Published packages</h2>
        </div>
        {loading ? (
          <LoadingState label="Loading packages" />
        ) : error ? (
          <ErrorState error={error} onRetry={reload} />
        ) : data.packages.length === 0 ? (
          <EmptyState
            title="No published packages"
            description={data.note}
          />
        ) : (
          <ul className="divide-y divide-neutral-100">
            {data.packages.map((pkg) => (
              <li key={pkg.package_id} className="px-5 py-3">
                <p className="font-medium text-neutral-800">{pkg.display_name}</p>
                <p className="font-mono text-xs text-neutral-500">
                  {pkg.package_id} · v{pkg.version} · schema {pkg.schema_version}
                </p>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="card overflow-hidden">
        <div className="border-b border-neutral-200 px-5 py-3">
          <h2 className="text-sm font-semibold text-neutral-800">
            Android distribution contract
          </h2>
          <p className="mt-0.5 text-xs text-neutral-500">
            The app verifies the SHA-256 checksum and signature before activating a database, and
            never connects to PostgreSQL.
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-neutral-200">
            <thead className="bg-neutral-50">
              <tr>
                <th className="th">Method</th>
                <th className="th">Endpoint</th>
                <th className="th">Purpose</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-100">
              {ANDROID_ENDPOINTS.map(([method, path, purpose]) => (
                <tr key={path}>
                  <td className="td font-mono text-xs font-semibold">{method}</td>
                  <td className="td font-mono text-xs">{path}</td>
                  <td className="td text-xs">{purpose}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card card-pad">
        <h2 className="text-sm font-semibold text-neutral-800">Publishing safeguards</h2>
        <ul className="mt-3 space-y-2 text-sm text-neutral-600">
          {[
            'Only human-approved knowledge enters a package; model output alone is never published.',
            'A new version is built, validated and only then promoted — the live version is never overwritten before validation succeeds.',
            'Every package ships a source manifest and a licence manifest, so each claim remains traceable to its origin.',
            'Redistribution requires redistribution_allowed on every contributing source.',
          ].map((item) => (
            <li key={item} className="flex gap-2">
              <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-foundry-500" />
              <span>{item}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
