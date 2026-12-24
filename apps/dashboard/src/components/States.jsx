import { PERMISSION_LABELS, PERMISSION_TONES, STATUS_TONES, humanise } from '../lib/useApi.js'

export function Spinner({ className = 'h-4 w-4' }) {
  return (
    <svg className={`animate-spin ${className}`} viewBox="0 0 24 24" fill="none">
      <circle className="opacity-20" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3.5" />
      <path
        className="opacity-90"
        fill="currentColor"
        d="M4 12a8 8 0 018-8v3.5A4.5 4.5 0 007.5 12H4z"
      />
    </svg>
  )
}

export function LoadingState({ label = 'Loading' }) {
  return (
    <div className="animate-fade-up space-y-4 py-4">
      <div className="flex items-center gap-2.5 px-1 text-[13px] font-medium text-neutral-500">
        <Spinner className="h-3.5 w-3.5 text-foundry-600" />
        <span>{label}…</span>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="card card-pad space-y-3">
            <div className="skeleton h-3 w-24" />
            <div className="skeleton h-7 w-16" />
            <div className="skeleton h-2.5 w-32" />
          </div>
        ))}
      </div>
      <div className="card card-pad space-y-3">
        <div className="skeleton h-4 w-40" />
        <div className="skeleton h-10 w-full" />
        <div className="skeleton h-10 w-5/6" />
      </div>
    </div>
  )
}

export function ErrorState({ error, onRetry }) {
  const message = typeof error === 'string' ? error : error?.message || 'Unknown error'
  const status = typeof error === 'object' ? error?.status : null
  return (
    <div className="animate-scale-in py-4">
      <div className="rounded-2xl border border-rose-200/80 bg-rose-50/85 p-4 backdrop-blur-xl shadow-apple">
        <div className="flex items-start gap-3">
          <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-rose-100 text-rose-600">
            <svg viewBox="0 0 20 20" className="h-4 w-4" fill="currentColor">
              <path
                fillRule="evenodd"
                d="M10 18a8 8 0 100-16 8 8 0 000 16zm-.75-11.25a.75.75 0 011.5 0v4a.75.75 0 01-1.5 0v-4zm.75 7.5a1 1 0 100-2 1 1 0 000 2z"
                clipRule="evenodd"
              />
            </svg>
          </span>
          <div className="min-w-0 flex-1">
            <p className="text-[13px] font-semibold text-rose-900">Something went wrong</p>
            <p className="mt-0.5 text-[13px] text-rose-700">{message}</p>
            {status ? (
              <p className="mt-1 font-mono text-[11px] text-rose-600">HTTP {status}</p>
            ) : null}
            {onRetry ? (
              <button type="button" className="btn-secondary mt-3" onClick={onRetry}>
                Try again
              </button>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  )
}

export function EmptyState({ title, description, action }) {
  return (
    <div className="animate-fade-up px-5 py-12 text-center">
      <div className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-2xl border border-black/[0.06] bg-white shadow-apple-pill text-neutral-400">
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.6">
          <path strokeLinecap="round" strokeLinejoin="round" d="M20 13V7a2 2 0 00-2-2H6a2 2 0 00-2 2v6m16 0l-2 6H6l-2-6m16 0h-4l-1.5 2h-5L8 13H4" />
        </svg>
      </div>
      <p className="text-[13px] font-semibold text-neutral-800">{title}</p>
      {description ? (
        <p className="mx-auto mt-1 max-w-md text-[12px] leading-relaxed text-neutral-500">
          {description}
        </p>
      ) : null}
      {action ? <div className="mt-4 flex justify-center">{action}</div> : null}
    </div>
  )
}

export function SuccessBanner({ title, message, children }) {
  return (
    <div className="animate-scale-in rounded-2xl border border-foundry-200/80 bg-foundry-50/90 p-3.5 shadow-apple-pill backdrop-blur-xl">
      <div className="flex items-start gap-2.5">
        <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-foundry-600 text-white">
          <svg viewBox="0 0 16 16" className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth="2.2">
            <path strokeLinecap="round" strokeLinejoin="round" d="M3.5 8.5l3 3 6-6" />
          </svg>
        </span>
        <div className="min-w-0 flex-1">
          {title ? <p className="text-[13px] font-semibold text-foundry-900">{title}</p> : null}
          {message ? <p className="text-[13px] text-foundry-800">{message}</p> : null}
          {children ? <div className="mt-1 text-[13px] text-foundry-700">{children}</div> : null}
        </div>
      </div>
    </div>
  )
}

export function PermissionBadge({ status }) {
  const tone = PERMISSION_TONES[status] || 'bg-neutral-100 text-neutral-600'
  return <span className={`chip ${tone}`}>{PERMISSION_LABELS[status] || humanise(status)}</span>
}

export function StatusBadge({ status }) {
  const tone = STATUS_TONES[status] || 'bg-neutral-100 text-neutral-600'
  return (
    <span className={`chip ${tone}`}>
      <span className="h-1.5 w-1.5 rounded-full bg-current opacity-70" />
      {humanise(status)}
    </span>
  )
}

export function ModuleStateBadge({ state, milestone }) {
  const tones = {
    available: 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200',
    in_progress: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
    planned: 'bg-neutral-100 text-neutral-600',
  }
  const labels = {
    available: 'Live',
    in_progress: 'In progress',
    planned: `M${milestone}`,
  }
  return (
    <span className={`chip ${tones[state] || tones.planned}`}>
      {state === 'available' ? <span className="h-1.5 w-1.5 rounded-full bg-foundry-500" /> : null}
      {labels[state]}
    </span>
  )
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
