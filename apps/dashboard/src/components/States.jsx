import { PERMISSION_LABELS, PERMISSION_TONES, STATUS_TONES, humanise } from '../lib/useApi.js'

export function Spinner({ className = 'h-4 w-4' }) {
  return (
    <svg className={`animate-spin ${className}`} viewBox="0 0 24 24" fill="none">
      <circle className="opacity-20" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path
        className="opacity-80"
        fill="currentColor"
        d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z"
      />
    </svg>
  )
}

export function LoadingState({ label = 'Loading' }) {
  return (
    <div className="flex items-center gap-3 px-5 py-10 text-sm text-neutral-500">
      <Spinner className="h-4 w-4 text-foundry-600" />
      <span>{label}…</span>
    </div>
  )
}

export function ErrorState({ error, onRetry }) {
  return (
    <div className="px-5 py-8">
      <div className="rounded-lg border border-rose-200 bg-rose-50 p-4">
        <p className="text-sm font-semibold text-rose-800">Request failed</p>
        <p className="mt-1 text-sm text-rose-700">{error?.message || 'Unknown error'}</p>
        {error?.status ? (
          <p className="mt-1 font-mono text-xs text-rose-600">HTTP {error.status}</p>
        ) : null}
        {onRetry ? (
          <button type="button" className="btn-secondary mt-3" onClick={onRetry}>
            Try again
          </button>
        ) : null}
      </div>
    </div>
  )
}

export function EmptyState({ title, description, action }) {
  return (
    <div className="px-5 py-12 text-center">
      <p className="text-sm font-semibold text-neutral-700">{title}</p>
      {description ? (
        <p className="mx-auto mt-1.5 max-w-lg text-sm text-neutral-500">{description}</p>
      ) : null}
      {action ? <div className="mt-4 flex justify-center">{action}</div> : null}
    </div>
  )
}

export function SuccessBanner({ title, children }) {
  return (
    <div className="rounded-lg border border-foundry-200 bg-foundry-50 p-4">
      <p className="text-sm font-semibold text-foundry-800">{title}</p>
      {children ? <div className="mt-1 text-sm text-foundry-700">{children}</div> : null}
    </div>
  )
}

export function PermissionBadge({ status }) {
  const tone = PERMISSION_TONES[status] || 'bg-neutral-100 text-neutral-600'
  return <span className={`chip ${tone}`}>{PERMISSION_LABELS[status] || humanise(status)}</span>
}

export function StatusBadge({ status }) {
  const tone = STATUS_TONES[status] || 'bg-neutral-100 text-neutral-600'
  return <span className={`chip ${tone}`}>{humanise(status)}</span>
}

export function ModuleStateBadge({ state, milestone }) {
  const tones = {
    available: 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200',
    in_progress: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
    planned: 'bg-neutral-100 text-neutral-600',
  }
  const labels = {
    available: 'Available',
    in_progress: 'In progress',
    planned: `Planned · Milestone ${milestone}`,
  }
  return <span className={`chip ${tones[state]}`}>{labels[state]}</span>
}

/**
 * Renders the standard four-state contract for an async panel.
 */
export function AsyncPanel({ loading, error, data, isEmpty, empty, onRetry, children }) {
  if (loading) return <LoadingState />
  if (error) return <ErrorState error={error} onRetry={onRetry} />
  if (!data) return <EmptyState title="No data" />
  if (isEmpty) return empty ?? <EmptyState title="Nothing here yet" />
  return children
}
