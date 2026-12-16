import { Link } from 'react-router-dom'
import { api } from '../lib/api.js'
import { formatNumber, useApi } from '../lib/useApi.js'
import { ErrorState, LoadingState, ModuleStateBadge } from '../components/States.jsx'

/**
 * Screens whose backing pipeline is not built yet.
 *
 * This page deliberately shows no invented figures. It reports the module's
 * real implementation state (from the backend), the real row count for the
 * tables it will use, and what has to happen before data can appear.
 */
export default function ModulePage({ moduleKey, title, countKey, requirement, milestoneWork }) {
  const { data, error, loading, reload } = useApi(() => api.overview(), [])

  if (loading) return <LoadingState label={`Loading ${title}`} />
  if (error) return <ErrorState error={error} onRetry={reload} />

  const module = data.modules.find((m) => m.key === moduleKey)
  const count = countKey ? data.counts[countKey] : null

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-neutral-900">{title}</h1>
          {module ? (
            <p className="mt-1 text-sm text-neutral-500">{module.detail}</p>
          ) : null}
        </div>
        {module ? (
          <ModuleStateBadge state={module.state} milestone={module.milestone} />
        ) : null}
      </header>

      {countKey ? (
        <div className="card card-pad">
          <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
            Records currently stored
          </p>
          <p className="mt-2 text-3xl font-semibold tabular-nums text-neutral-900">
            {formatNumber(count)}
          </p>
          <p className="mt-1 text-sm text-neutral-500">
            Queried live from the {data.database_dialect} database. The schema is migrated and
            queryable; it is empty because nothing has been approved into it yet.
          </p>
        </div>
      ) : null}

      <div className="card card-pad">
        <h2 className="text-sm font-semibold text-neutral-800">What has to happen first</h2>
        <ul className="mt-3 space-y-2 text-sm text-neutral-600">
          {requirement.map((item) => (
            <li key={item} className="flex gap-2">
              <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-foundry-500" />
              <span>{item}</span>
            </li>
          ))}
        </ul>
        {milestoneWork ? (
          <p className="mt-4 rounded-lg bg-neutral-50 p-3 text-sm text-neutral-600">
            <strong>Milestone {module?.milestone}:</strong> {milestoneWork}
          </p>
        ) : null}
      </div>

      <div className="card card-pad">
        <h2 className="text-sm font-semibold text-neutral-800">Available now</h2>
        <p className="mt-2 text-sm text-neutral-600">
          Source registration, the permission gate and discovery-only website auditing are
          implemented and tested.
        </p>
        <div className="mt-3 flex flex-wrap gap-3">
          <Link to="/sources" className="btn-secondary">
            Data Sources
          </Link>
          <Link to="/collector" className="btn-secondary">
            Website Collector
          </Link>
          <Link to="/jobs" className="btn-secondary">
            Ingestion Jobs
          </Link>
        </div>
      </div>
    </div>
  )
}
