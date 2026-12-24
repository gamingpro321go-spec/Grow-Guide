import { PERMISSION_LABELS, PERMISSION_TONES, STATUS_TONES, humanise } from '../lib/useApi.js'
import { FallowPlot, WormBurrowScene, WormSpinner } from './Farm.jsx'

/* ===========================================================================
   The four async states, as farm work.

   Loading is a worm turning soil, empty is a bed nobody has sown yet, and an
   error is weather. Every page in the studio renders its waits and failures
   through these, so theming them themes the site.
   =========================================================================== */

/**
 * Inline spinner. Same call signature as before -- a worm circling its burrow
 * rather than an arc chasing a circle.
 */
export function Spinner({ className = 'h-4 w-4' }) {
  return <WormSpinner className={className} />
}

export function LoadingState({ label = 'Working the soil' }) {
  return (
    <div className="animate-fade-up space-y-4 py-4">
      <div className="flex items-center gap-2.5 px-1">
        <WormBurrowScene className="h-4 w-32 shrink-0 rounded-full" />
        <span className="text-[12.5px] font-medium text-soil-700">{label}…</span>
      </div>

      {/* Unsown beds, waiting for the data to come up. */}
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
      <div className="overflow-hidden rounded-2xl border border-rose-200/80 bg-rose-50/85 shadow-apple backdrop-blur-xl">
        <div className="p-4">
          <div className="flex items-start gap-3">
            <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-rose-100 text-rose-700">
              {/* Rain over a bent crop. */}
              <svg viewBox="0 0 24 24" className="h-4.5 w-4.5" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
                <path d="M7 10a3 3 0 010-6 4 4 0 017.5-1A3.5 3.5 0 0118 10H7z" strokeLinejoin="round" />
                <path d="M8 13l-1 3M12 13l-1 3M16 13l-1 3" />
                <path d="M12 21v-3M12 18c-2 0-3-1.5-3-3" />
              </svg>
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-[13px] font-semibold text-rose-900">Bad weather over this field</p>
              <p className="mt-0.5 text-[13px] text-rose-700">{message}</p>
              {status ? (
                <p className="mt-1 font-mono text-[11px] text-rose-600">HTTP {status}</p>
              ) : null}
              {onRetry ? (
                <button type="button" className="btn-secondary mt-3" onClick={onRetry}>
                  Work it again
                </button>
              ) : null}
            </div>
          </div>
        </div>
        {/* A thin strip of soil holds the panel to the ground. */}
        <div className="soil-band soil-grain h-1.5 w-full opacity-60" />
      </div>
    </div>
  )
}

export function EmptyState({ title, description, action }) {
  return (
    <div className="animate-fade-up px-5 py-12 text-center">
      <div className="mx-auto mb-3 flex h-14 w-14 items-center justify-center rounded-2xl border border-soil-200/80 bg-soil-50 shadow-apple-pill">
        <FallowPlot className="h-9 w-9" />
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
        {/* A seedling up and open: the farm version of a tick. */}
        <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-foundry-600 text-white">
          <svg viewBox="0 0 16 16" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round">
            <path d="M8 13V6" />
            <path d="M8 8.5C5 8.5 4 6.5 4 4.5c2.5 0 4 1.5 4 4z" fill="currentColor" stroke="none" />
            <path d="M8 7C11 7 12 5 12 3c-2.5 0-4 1.5-4 4z" fill="currentColor" stroke="none" />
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
    in_progress: 'bg-harvest-50 text-harvest-800 ring-1 ring-harvest-200',
    planned: 'bg-soil-100 text-soil-700',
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
  if (!data) return <EmptyState title="Nothing in this bed yet" />
  if (isEmpty) return empty ?? <EmptyState title="Nothing in this bed yet" />
  return children
}
