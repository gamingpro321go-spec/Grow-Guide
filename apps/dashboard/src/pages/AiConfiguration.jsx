import { useState } from 'react'
import { api } from '../lib/api.js'
import { humanise, useApi } from '../lib/useApi.js'
import { AsyncPanel } from '../components/States.jsx'

// The effective AI configuration, read from the server rather than from a form
// somebody filled in once.
//
// The field this page exists to make unmissable is where inference actually
// runs. A model reachable from the operator's laptop is NOT reachable from the
// deployed API, and that single fact decides whether production generates
// answers or quotes them. Everything else here is secondary.
//
// No key is ever displayed. The server sends booleans for "configured", and
// there is deliberately no field on this page that could render one.

function Row({ label, value, mono }) {
  return (
    <div>
      <dt className="text-xs uppercase tracking-wide text-neutral-500">{label}</dt>
      <dd className={`text-neutral-800 ${mono ? 'font-mono text-xs' : ''}`}>{value ?? '--'}</dd>
    </div>
  )
}

export default function AiConfiguration() {
  const [refreshing, setRefreshing] = useState(false)
  const { data, error, loading, reload } = useApi(() => api.aiConfiguration(), [])

  async function reprobe() {
    setRefreshing(true)
    try {
      await api.aiConfiguration({ refresh: true })
      reload()
    } finally {
      setRefreshing(false)
    }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-neutral-900">
            AI Configuration
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-neutral-600">
            The configuration the server is actually running, probed live. No API key is
            required anywhere in this platform, and none is ever shown on this page.
          </p>
        </div>
        <button type="button" className="btn-secondary" onClick={reprobe} disabled={refreshing}>
          {refreshing ? 'Probing…' : 'Re-probe'}
        </button>
      </header>

      <AsyncPanel loading={loading} error={error} data={data} onRetry={reload}>
        <>
          {/* The headline fact, first and unavoidable. */}
          <div
            className={`rounded-lg border p-4 ${
              data?.available
                ? 'border-foundry-200 bg-foundry-50'
                : 'border-sky-200 bg-sky-50'
            }`}
          >
            <p
              className={`text-sm font-semibold ${
                data?.available ? 'text-foundry-900' : 'text-sky-900'
              }`}
            >
              Where inference runs: {data?.inference_location}
            </p>
            <p
              className={`mt-1 text-sm ${
                data?.available ? 'text-foundry-800' : 'text-sky-800'
              }`}
            >
              {data?.production_behaviour}
            </p>
          </div>

          <div className="card">
            <div className="border-b border-neutral-200 px-5 py-3">
              <h2 className="text-sm font-semibold text-neutral-800">Effective settings</h2>
            </div>
            <dl className="grid gap-x-6 gap-y-3 px-5 py-4 text-sm sm:grid-cols-2 lg:grid-cols-3">
              <Row label="Provider" value={humanise(data?.provider)} />
              <Row label="Model" value={data?.model} mono />
              <Row label="Endpoint" value={data?.endpoint} mono />
              <Row
                label="Reachable"
                value={data?.available ? 'Yes' : 'No'}
              />
              <Row label="Request timeout" value={`${data?.timeout_seconds}s`} />
              <Row label="Probe cache" value={`${data?.probe_cache_seconds}s`} />
            </dl>
            <p className="border-t border-neutral-200 px-5 py-3 text-sm text-neutral-700">
              {data?.detail}
            </p>
            {data?.models_installed?.length ? (
              <p className="border-t border-neutral-200 px-5 py-2 text-xs text-neutral-500">
                Installed on the model host: {data.models_installed.join(', ')}
              </p>
            ) : null}
          </div>

          <div className="card">
            <div className="border-b border-neutral-200 px-5 py-3">
              <h2 className="text-sm font-semibold text-neutral-800">Hosted provider keys</h2>
              <p className="mt-0.5 text-xs text-neutral-500">
                Presence only. A key is never returned by the API, logged, or rendered here.
              </p>
            </div>
            <dl className="grid gap-x-6 gap-y-3 px-5 py-4 text-sm sm:grid-cols-2">
              <Row
                label="Anthropic"
                value={data?.anthropic_key_configured ? 'Configured' : 'Not configured'}
              />
              <Row
                label="Google"
                value={data?.google_key_configured ? 'Configured' : 'Not configured'}
              />
            </dl>
            {!data?.anthropic_key_configured && !data?.google_key_configured ? (
              <p className="border-t border-neutral-200 bg-neutral-50 px-5 py-3 text-xs text-neutral-600">
                No paid provider is configured, so no request can be made to one and nothing
                can be billed. The platform is designed to run this way.
              </p>
            ) : null}
          </div>

          <div className="card">
            <div className="border-b border-neutral-200 px-5 py-3">
              <h2 className="text-sm font-semibold text-neutral-800">Rules that always apply</h2>
            </div>
            <ul className="space-y-2 px-5 py-4 text-sm text-neutral-700">
              {data?.notices?.map((notice) => (
                <li key={notice} className="flex gap-2">
                  <span aria-hidden className="text-neutral-400">
                    —
                  </span>
                  <span>{notice}</span>
                </li>
              ))}
            </ul>
          </div>
        </>
      </AsyncPanel>
    </div>
  )
}
