import { api } from '../lib/api.js'
import { formatBytes, humanise, useApi } from '../lib/useApi.js'
import InfrastructureHealth from '../components/InfrastructureHealth.jsx'
import { ErrorState, LoadingState } from '../components/States.jsx'

function Row({ label, value }) {
  const display =
    typeof value === 'boolean' ? (
      <span
        className={`chip ${
          value
            ? 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200'
            : 'bg-neutral-100 text-neutral-600'
        }`}
      >
        {value ? 'Yes' : 'No'}
      </span>
    ) : (
      <span className="break-all font-mono text-xs text-neutral-700">{String(value)}</span>
    )
  return (
    <div className="flex items-start justify-between gap-6 px-5 py-2.5">
      <span className="text-sm text-neutral-600">{label}</span>
      {display}
    </div>
  )
}

function Panel({ title, description, children }) {
  return (
    <div className="card">
      <div className="border-b border-neutral-200 px-5 py-3">
        <h2 className="text-sm font-semibold text-neutral-800">{title}</h2>
        {description ? <p className="mt-0.5 text-xs text-neutral-500">{description}</p> : null}
      </div>
      <div className="divide-y divide-neutral-100">{children}</div>
    </div>
  )
}

export default function SystemSettings() {
  const { data, error, loading, reload } = useApi(() => api.settings(), [])

  if (loading) return <LoadingState label="Loading settings" />
  if (error) return <ErrorState error={error} onRetry={reload} />

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-lg font-semibold tracking-tight text-neutral-900">System Settings</h1>
        <p className="mt-1 text-sm text-neutral-500">
          Runtime configuration read from the server environment. Secrets are never sent to this
          dashboard — only whether they are configured.
        </p>
      </header>

      <InfrastructureHealth />

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Application">
          <Row label="Name" value={data.app_name} />
          <Row label="Environment" value={humanise(data.environment)} />
          <Row label="Database dialect" value={data.database_dialect} />
          <Row label="API prefix" value={data.api_prefix} />
        </Panel>

        <Panel
          title="Collector safety"
          description="Applied to every outbound request without exception."
        >
          <Row label="User agent" value={data.collector.user_agent} />
          <Row label="Request timeout" value={`${data.collector.request_timeout_seconds}s`} />
          <Row label="Default delay" value={`${data.collector.default_delay_seconds}s`} />
          <Row label="Max redirects" value={data.collector.max_redirects} />
          <Row label="Max response size" value={formatBytes(data.collector.max_response_bytes)} />
          <Row label="Max URLs per audit" value={data.collector.max_discovery_urls} />
          <Row label="Private networks allowed" value={data.collector.private_networks_allowed} />
        </Panel>

        <Panel title="Background jobs">
          <Row label="Run inline (no Redis)" value={data.jobs.run_inline} />
          <Row label="Redis URL configured" value={data.jobs.redis_configured} />
        </Panel>

        <Panel
          title="Storage"
          description="Every bucket is private. Clients receive short-lived signed URLs or streamed bytes, never a storage credential."
        >
          <Row label="Backend" value={data.storage.backend} />
          <Row label="Supabase URL configured" value={data.storage.supabase_url_configured} />
          <Row
            label="Supabase secret key configured"
            value={data.storage.supabase_secret_key_configured}
          />
          <Row
            label="Signed URL lifetime"
            value={`${data.storage.signed_url_expiry_seconds}s`}
          />
          <Row label="Buckets" value={(data.storage.buckets || []).join(', ')} />
          <Row label="All buckets private" value={data.storage.all_buckets_private} />
          <Row label="S3 / R2 configured" value={data.storage.s3_configured} />
        </Panel>

        <Panel
          title="AI providers"
          description="Keys live only in the server environment; they are never exposed to the browser or an APK."
        >
          <Row label="Claude key configured" value={data.ai_providers.claude_key_configured} />
          <Row label="Gemini key configured" value={data.ai_providers.gemini_key_configured} />
          <Row label="Default provider" value={data.ai_providers.default_provider} />
        </Panel>

        <Panel title="Publishing">
          <Row label="Signing key configured" value={data.publishing.signing_key_configured} />
        </Panel>
      </div>
    </div>
  )
}
