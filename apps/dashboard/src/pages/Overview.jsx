import { Link } from 'react-router-dom'
import { api } from '../lib/api.js'
import { formatDateTime, formatNumber, humanise, useApi } from '../lib/useApi.js'
import {
  ErrorState,
  LoadingState,
  ModuleStateBadge,
  PermissionBadge,
  StatusBadge,
} from '../components/States.jsx'

function Metric({ label, value, hint, to }) {
  const body = (
    <div className="card card-pad h-full">
      <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">{label}</p>
      <p className="mt-2 text-2xl font-semibold tabular-nums text-neutral-900">
        {formatNumber(value)}
      </p>
      {hint ? <p className="mt-1 text-xs text-neutral-500">{hint}</p> : null}
    </div>
  )
  return to ? (
    <Link to={to} className="block transition hover:opacity-90">
      {body}
    </Link>
  ) : (
    body
  )
}

export default function Overview() {
  const { data, error, loading, reload } = useApi(() => api.overview(), [])

  if (loading) return <LoadingState label="Loading platform metrics" />
  if (error) return <ErrorState error={error} onRetry={reload} />

  const { counts, modules } = data

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-lg font-semibold tracking-tight text-neutral-900">Overview</h1>
        <p className="mt-1 text-sm text-neutral-500">
          Every figure below is queried from the {data.database_dialect} database at request
          time. Nothing on this screen is hardcoded, and zero means zero.
        </p>
      </header>

      <section>
        <h2 className="mb-3 text-sm font-semibold text-neutral-700">Collection</h2>
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Metric label="Registered sources" value={counts.sources} to="/sources" />
          <Metric
            label="Discovered URLs"
            value={counts.discovered_urls}
            hint={`${formatNumber(counts.internal_urls)} internal · ${formatNumber(
              counts.external_urls,
            )} external`}
          />
          <Metric
            label="Retained documents"
            value={counts.documents}
            hint="Requires extraction_allowed"
            to="/documents"
          />
          <Metric label="Ingestion jobs" value={counts.jobs} to="/jobs" />
        </div>
      </section>

      <section>
        <h2 className="mb-3 text-sm font-semibold text-neutral-700">Knowledge base</h2>
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Metric label="Species" value={counts.species} to="/species" />
          <Metric label="Crops" value={counts.crops} to="/crops" />
          <Metric label="Knowledge claims" value={counts.knowledge_claims} />
          <Metric
            label="Human-verified claims"
            value={counts.approved_claims}
            hint="Reviewed or expert-verified"
          />
        </div>
      </section>

      <section>
        <h2 className="mb-3 text-sm font-semibold text-neutral-700">
          Verification and distribution
        </h2>
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Metric label="Review queue" value={counts.review_queue_pending} to="/review-queue" />
          <Metric label="Open conflicts" value={counts.conflicts_open} to="/conflicts" />
          <Metric
            label="Published packages"
            value={counts.published_versions}
            to="/packages"
          />
          <Metric label="Audit events" value={counts.audit_events} to="/audit-logs" />
        </div>
      </section>

      <section className="grid gap-4 lg:grid-cols-2">
        <div className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Sources by permission</h2>
          </div>
          <div className="card-pad">
            {Object.keys(counts.sources_by_permission).length === 0 ? (
              <p className="text-sm text-neutral-500">
                No sources registered yet.{' '}
                <Link to="/collector" className="font-medium text-foundry-700 underline">
                  Register a website
                </Link>
                .
              </p>
            ) : (
              <ul className="space-y-2">
                {Object.entries(counts.sources_by_permission).map(([status, count]) => (
                  <li key={status} className="flex items-center justify-between gap-3">
                    <PermissionBadge status={status} />
                    <span className="text-sm font-medium tabular-nums text-neutral-700">
                      {formatNumber(count)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>

        <div className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Jobs by status</h2>
          </div>
          <div className="card-pad">
            {Object.keys(counts.jobs_by_status).length === 0 ? (
              <p className="text-sm text-neutral-500">No ingestion jobs have been run.</p>
            ) : (
              <ul className="space-y-2">
                {Object.entries(counts.jobs_by_status).map(([status, count]) => (
                  <li key={status} className="flex items-center justify-between gap-3">
                    <StatusBadge status={status} />
                    <span className="text-sm font-medium tabular-nums text-neutral-700">
                      {formatNumber(count)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </section>

      <section className="card">
        <div className="border-b border-neutral-200 px-5 py-3">
          <h2 className="text-sm font-semibold text-neutral-800">Implementation state</h2>
          <p className="mt-0.5 text-xs text-neutral-500">
            Reported by the backend so no screen presents data it does not have.
          </p>
        </div>
        <div className="grid gap-3 p-5 sm:grid-cols-2 xl:grid-cols-3">
          {modules.map((module) => (
            <div key={module.key} className="rounded-lg border border-neutral-200 p-3">
              <div className="flex items-start justify-between gap-2">
                <p className="text-sm font-medium text-neutral-800">{module.label}</p>
                <ModuleStateBadge state={module.state} milestone={module.milestone} />
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-neutral-500">{module.detail}</p>
            </div>
          ))}
        </div>
      </section>

      <p className="text-xs text-neutral-500">
        Environment: {humanise(data.environment)} · Database: {data.database_dialect} · Content
        extraction: {data.content_extraction_enabled ? 'enabled' : 'disabled'} · Publishing:{' '}
        {data.publishing_enabled ? 'enabled' : 'disabled'} · Generated{' '}
        {formatDateTime(data.generated_at)}
      </p>
    </div>
  )
}
