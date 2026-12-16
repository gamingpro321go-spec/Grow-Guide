import { api } from '../lib/api.js'
import { formatBytes, useApi } from '../lib/useApi.js'
import { ErrorState, LoadingState } from './States.jsx'

function Verdict({ ok, okLabel = 'OK', failLabel = 'Failed' }) {
  return (
    <span
      className={`chip ${
        ok
          ? 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200'
          : 'bg-rose-50 text-rose-700 ring-1 ring-rose-200'
      }`}
    >
      {ok ? okLabel : failLabel}
    </span>
  )
}

/**
 * Live database and storage connectivity, plus which environment variables
 * are configured.
 *
 * Everything here comes from the backend's own health checks. Secret values
 * are never transmitted: a credential appears only as configured yes/no.
 */
export default function InfrastructureHealth() {
  const { data, error, loading, reload } = useApi(() => api.detailedHealth(), [])

  if (loading) return <LoadingState label="Checking infrastructure" />
  if (error) return <ErrorState error={error} onRetry={reload} />

  const database = data.checks.find((c) => c.component === 'database') || {}
  const storage = data.checks.find((c) => c.component === 'storage') || {}
  const config = data.configuration || {}
  const buckets = storage.info?.buckets || {}

  return (
    <div className="space-y-4">
      <div className="card card-pad">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-neutral-800">Infrastructure health</h2>
            <p className="mt-0.5 text-xs text-neutral-500">
              Checked live on every request. No secret value is sent to this dashboard.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Verdict ok={data.ok} okLabel="All checks passing" failLabel="Action needed" />
            <button type="button" className="btn-secondary" onClick={reload}>
              Re-check
            </button>
          </div>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="card">
          <div className="flex items-center justify-between border-b border-neutral-200 px-5 py-3">
            <h3 className="text-sm font-semibold text-neutral-800">Database</h3>
            <Verdict ok={database.ok} />
          </div>
          <div className="space-y-2 px-5 py-3 text-sm">
            <p className="text-neutral-600">{database.detail}</p>
            <dl className="space-y-1.5 text-xs">
              {Object.entries(database.info || {}).map(([key, value]) => (
                <div key={key} className="flex justify-between gap-4">
                  <dt className="text-neutral-500">{key.replace(/_/g, ' ')}</dt>
                  <dd className="break-all text-right font-mono text-neutral-700">
                    {String(value)}
                  </dd>
                </div>
              ))}
              {database.latency_ms !== null && database.latency_ms !== undefined ? (
                <div className="flex justify-between gap-4">
                  <dt className="text-neutral-500">round trip</dt>
                  <dd className="font-mono text-neutral-700">{database.latency_ms} ms</dd>
                </div>
              ) : null}
            </dl>
          </div>
        </div>

        <div className="card">
          <div className="flex items-center justify-between border-b border-neutral-200 px-5 py-3">
            <h3 className="text-sm font-semibold text-neutral-800">Object storage</h3>
            <Verdict ok={storage.ok} />
          </div>
          <div className="px-5 py-3">
            <p className="text-sm text-neutral-600">{storage.detail}</p>
            <p className="mt-1 text-xs text-neutral-500">
              Backend: <span className="font-mono">{storage.info?.backend}</span>
            </p>
            <ul className="mt-3 space-y-2">
              {Object.entries(buckets).map(([name, info]) => (
                <li key={name} className="rounded-lg border border-neutral-200 px-3 py-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-xs text-neutral-700">{name}</span>
                    <div className="flex gap-1.5">
                      <Verdict ok={Boolean(info.exists)} okLabel="Exists" failLabel="Missing" />
                      <Verdict
                        ok={!info.public}
                        okLabel="Private"
                        failLabel="PUBLIC — fix this"
                      />
                    </div>
                  </div>
                  {info.file_size_limit ? (
                    <p className="mt-1 text-xs text-neutral-500">
                      Size limit {formatBytes(info.file_size_limit)}
                    </p>
                  ) : null}
                  {info.error ? (
                    <p className="mt-1 text-xs text-rose-700">{info.error}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>

      <div className="card overflow-hidden">
        <div className="flex items-center justify-between border-b border-neutral-200 px-5 py-3">
          <div>
            <h3 className="text-sm font-semibold text-neutral-800">Environment variables</h3>
            <p className="mt-0.5 text-xs text-neutral-500">{config.note}</p>
          </div>
          <Verdict ok={config.ok} okLabel="Complete" failLabel="Missing required" />
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-neutral-200">
            <thead className="bg-neutral-50">
              <tr>
                <th className="th">Variable</th>
                <th className="th">Required</th>
                <th className="th">Configured</th>
                <th className="th">Value</th>
                <th className="th">Purpose</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-100">
              {(config.variables || []).map((entry) => (
                <tr key={entry.name} className="hover:bg-neutral-50">
                  <td className="td font-mono text-xs">{entry.name}</td>
                  <td className="td text-xs">{entry.required ? 'Yes' : 'Optional'}</td>
                  <td className="td">
                    <Verdict
                      ok={entry.configured || !entry.required}
                      okLabel={entry.configured ? 'Set' : 'Unset'}
                      failLabel="Missing"
                    />
                  </td>
                  <td className="td max-w-xs break-all font-mono text-xs text-neutral-600">
                    {entry.secret && !entry.value ? (
                      <span className="text-neutral-400">hidden</span>
                    ) : (
                      entry.value || '--'
                    )}
                  </td>
                  <td className="td max-w-sm text-xs text-neutral-500">{entry.purpose}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {(config.warnings || []).length ? (
          <ul className="space-y-1.5 border-t border-neutral-200 bg-amber-50 px-5 py-3 text-xs text-amber-800">
            {config.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        ) : null}
      </div>
    </div>
  )
}
