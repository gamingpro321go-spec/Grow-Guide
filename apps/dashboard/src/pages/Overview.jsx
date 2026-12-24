import { useEffect, useState } from 'react'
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

function AnimatedNumber({ value }) {
  const target = Number(value) || 0
  const [display, setDisplay] = useState(0)

  useEffect(() => {
    let frame
    const start = performance.now()
    const duration = 520
    const from = 0
    function tick(now) {
      const t = Math.min(1, (now - start) / duration)
      const eased = 1 - Math.pow(1 - t, 3)
      setDisplay(Math.round(from + (target - from) * eased))
      if (t < 1) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [target])

  return <>{formatNumber(display)}</>
}

const ACCENTS = {
  emerald: {
    iconBg: 'bg-foundry-50 text-foundry-700 ring-foundry-200/70',
    bar: 'from-foundry-400 to-foundry-600',
  },
  sky: {
    iconBg: 'bg-sky-50 text-sky-700 ring-sky-200/70',
    bar: 'from-sky-400 to-sky-600',
  },
  violet: {
    iconBg: 'bg-violet-50 text-violet-700 ring-violet-200/70',
    bar: 'from-violet-400 to-violet-600',
  },
  amber: {
    iconBg: 'bg-amber-50 text-amber-700 ring-amber-200/70',
    bar: 'from-amber-400 to-amber-500',
  },
}

function Metric({ label, value, hint, to, accent = 'emerald', icon, delay = 0 }) {
  const a = ACCENTS[accent] || ACCENTS.emerald
  const body = (
    <div
      style={{ animationDelay: `${delay}ms` }}
      className={`${to ? 'card-interactive' : 'card'} animate-fade-up group relative h-full overflow-hidden p-4`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-[11px] font-semibold uppercase tracking-[0.06em] text-neutral-500">
            {label}
          </p>
          <p className="mt-1.5 text-[26px] font-bold leading-none tracking-tight tabular-nums text-neutral-900">
            <AnimatedNumber value={value} />
          </p>
        </div>
        <span
          className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-xl ring-1 ring-inset transition-transform duration-200 group-hover:scale-105 ${a.iconBg}`}
        >
          <svg
            viewBox="0 0 24 24"
            className="h-4 w-4"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d={icon} />
          </svg>
        </span>
      </div>
      <div className="mt-3 flex items-center justify-between gap-2">
        <p className="truncate text-[11.5px] text-neutral-500">{hint || 'Live database count'}</p>
        {to ? (
          <svg
            viewBox="0 0 20 20"
            className="h-3.5 w-3.5 shrink-0 text-neutral-300 transition-all duration-150 group-hover:translate-x-0.5 group-hover:text-foundry-600"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
          >
            <path strokeLinecap="round" strokeLinejoin="round" d="M7.5 5l5 5-5 5" />
          </svg>
        ) : null}
      </div>
      <div
        className={`absolute inset-x-0 bottom-0 h-[2px] bg-gradient-to-r opacity-0 transition-opacity duration-200 group-hover:opacity-100 ${a.bar}`}
      />
    </div>
  )
  return to ? (
    <Link to={to} className="block h-full">
      {body}
    </Link>
  ) : (
    body
  )
}

function DistributionBar({ entries, total, renderBadge, colorClass }) {
  return (
    <ul className="space-y-2.5">
      {entries.map(([status, count]) => {
        const pct = total > 0 ? Math.max(4, Math.round((count / total) * 100)) : 0
        return (
          <li key={status} className="space-y-1">
            <div className="flex items-center justify-between gap-3">
              {renderBadge(status)}
              <span className="text-[12px] font-semibold tabular-nums text-neutral-800">
                {formatNumber(count)}
                <span className="ml-1.5 font-normal text-neutral-400">
                  {total > 0 ? `${Math.round((count / total) * 100)}%` : '0%'}
                </span>
              </span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-black/[0.05]">
              <div
                className={`h-full rounded-full transition-all duration-700 ease-spring ${colorClass}`}
                style={{ width: `${pct}%` }}
              />
            </div>
          </li>
        )
      })}
    </ul>
  )
}

export default function Overview() {
  const { data, error, loading, reload } = useApi(() => api.overview(), [])
  const [refreshing, setRefreshing] = useState(false)

  async function handleRefresh() {
    setRefreshing(true)
    try {
      await reload()
    } finally {
      setTimeout(() => setRefreshing(false), 450)
    }
  }

  if (loading) return <LoadingState label="Syncing live platform metrics" />
  if (error) return <ErrorState error={error} onRetry={reload} />

  const { counts, modules } = data
  const permEntries = Object.entries(counts.sources_by_permission || {})
  const permTotal = permEntries.reduce((s, [, c]) => s + c, 0)
  const jobEntries = Object.entries(counts.jobs_by_status || {})
  const jobTotal = jobEntries.reduce((s, [, c]) => s + c, 0)

  const quickActions = [
    { to: '/sources', label: 'Add Source', primary: true },
    { to: '/collector', label: 'Collect URLs' },
    { to: '/documents', label: 'Review Docs' },
    { to: '/ai-configuration', label: 'Gemini 3.5 Key' },
    { to: '/publishing', label: 'Publish Live' },
  ]

  return (
    <div className="space-y-5">
      {/* Hero Bento Banner */}
      <section className="relative overflow-hidden rounded-3xl border border-foundry-200/70 bg-gradient-to-br from-white via-foundry-50/70 to-emerald-50/60 p-5 shadow-apple sm:p-6">
        <div className="pointer-events-none absolute -right-12 -top-12 h-48 w-48 rounded-full bg-foundry-300/25 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-16 left-20 h-40 w-40 rounded-full bg-sky-300/20 blur-3xl" />

        <div className="relative flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-xl">
            <div className="inline-flex items-center gap-1.5 rounded-full border border-foundry-200/80 bg-white/80 px-2.5 py-0.5 text-[11px] font-semibold text-foundry-800 shadow-apple-pill">
              <span className="h-1.5 w-1.5 animate-pulse-soft rounded-full bg-foundry-500" />
              Live · {humanise(data.environment)} · {data.database_dialect}
            </div>
            <h1 className="mt-2.5 text-2xl font-bold tracking-tight text-neutral-900 sm:text-[26px]">
              Foundry Control Center
            </h1>
            <p className="mt-1 text-[13px] leading-relaxed text-neutral-600">
              Collect public agricultural knowledge, extract structured facts with AI, review
              in seconds, and publish live to GrowGuide.
            </p>
          </div>

          <button
            type="button"
            onClick={handleRefresh}
            className="btn-secondary shrink-0 !rounded-full"
          >
            <svg
              viewBox="0 0 24 24"
              className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`}
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path strokeLinecap="round" strokeLinejoin="round" d="M4 4v5h5M20 20v-5h-5" />
              <path strokeLinecap="round" strokeLinejoin="round" d="M20 9A8 8 0 006.3 5.3L4 9m0 6a8 8 0 0013.7 3.7L20 15" />
            </svg>
            Refresh
          </button>
        </div>

        <div className="relative mt-4 flex flex-wrap gap-2">
          {quickActions.map((a) => (
            <Link
              key={a.to}
              to={a.to}
              className={a.primary ? 'btn-primary !rounded-full !py-1.5' : 'btn-secondary !rounded-full !py-1.5'}
            >
              {a.label}
            </Link>
          ))}
        </div>
      </section>

      {/* Collection Metrics */}
      <section>
        <div className="mb-2.5 flex items-center justify-between px-1">
          <h2 className="text-[12px] font-semibold uppercase tracking-[0.06em] text-neutral-500">
            Collection Pipeline
          </h2>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Metric
            label="Sources"
            value={counts.sources}
            hint="Registered websites & portals"
            to="/sources"
            accent="emerald"
            delay={20}
            icon="M4 7c0 1.7 3.6 3 8 3s8-1.3 8-3-3.6-3-8-3-8 1.3-8 3zm0 5c0 1.7 3.6 3 8 3s8-1.3 8-3M4 7v10c0 1.7 3.6 3 8 3s8-1.3 8-3V7"
          />
          <Metric
            label="Discovered URLs"
            value={counts.discovered_urls}
            hint={`${formatNumber(counts.internal_urls)} internal · ${formatNumber(counts.external_urls)} external`}
            accent="sky"
            delay={60}
            icon="M12 21a9 9 0 100-18 9 9 0 000 18zM3.6 9h16.8M3.6 15h16.8"
          />
          <Metric
            label="Documents"
            value={counts.documents}
            hint="Ready to extract & review"
            to="/documents"
            accent="violet"
            delay={100}
            icon="M7 3h7l5 5v13a1 1 0 01-1 1H7a1 1 0 01-1-1V4a1 1 0 011-1zm7 0v5h5"
          />
          <Metric
            label="Ingestion Jobs"
            value={counts.jobs}
            hint="Discovery & sync runs"
            to="/jobs"
            accent="amber"
            delay={140}
            icon="M12 3l9 5-9 5-9-5 9-5zm-9 9l9 5 9-5"
          />
        </div>
      </section>

      {/* Knowledge & Verification */}
      <section>
        <div className="mb-2.5 px-1">
          <h2 className="text-[12px] font-semibold uppercase tracking-[0.06em] text-neutral-500">
            Knowledge &amp; Publishing
          </h2>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Metric
            label="Species"
            value={counts.species}
            hint="Taxonomy catalogue"
            to="/species"
            accent="emerald"
            delay={40}
            icon="M5 19c0-7 5-13 14-14 0 9-6 14-14 14z"
          />
          <Metric
            label="Knowledge Claims"
            value={counts.knowledge_claims}
            hint={`${formatNumber(counts.approved_claims)} verified`}
            to="/knowledge"
            accent="violet"
            delay={80}
            icon="M12 3l1.5 4.5L18 9l-4.5 1.5L12 15l-1.5-4.5L6 9l4.5-1.5L12 3z"
          />
          <Metric
            label="Review Queue"
            value={counts.review_queue_pending}
            hint={`${formatNumber(counts.conflicts_open)} open conflicts`}
            to="/review-queue"
            accent="amber"
            delay={120}
            icon="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z"
          />
          <Metric
            label="Published Packs"
            value={counts.published_versions}
            hint={`${formatNumber(counts.audit_events)} audit events`}
            to="/packages"
            accent="sky"
            delay={160}
            icon="M12 3l8 4.5v9L12 21l-8-4.5v-9L12 3zm0 9l8-4.5M12 12v9"
          />
        </div>
      </section>

      {/* Distribution Mini-Charts */}
      <section className="grid gap-4 lg:grid-cols-2">
        <div className="card">
          <div className="flex items-center justify-between border-b border-black/[0.05] px-5 py-3">
            <h2 className="text-[13px] font-semibold text-neutral-900">Sources by status</h2>
            <span className="text-[11px] font-medium text-neutral-400">
              {formatNumber(permTotal)} total
            </span>
          </div>
          <div className="card-pad">
            {permEntries.length === 0 ? (
              <p className="text-[13px] text-neutral-500">
                No sources yet.{' '}
                <Link to="/collector" className="font-semibold text-foundry-700 hover:underline">
                  Add your first website →
                </Link>
              </p>
            ) : (
              <DistributionBar
                entries={permEntries}
                total={permTotal}
                renderBadge={(s) => <PermissionBadge status={s} />}
                colorClass="bg-gradient-to-r from-foundry-400 to-foundry-600"
              />
            )}
          </div>
        </div>

        <div className="card">
          <div className="flex items-center justify-between border-b border-black/[0.05] px-5 py-3">
            <h2 className="text-[13px] font-semibold text-neutral-900">Jobs by status</h2>
            <span className="text-[11px] font-medium text-neutral-400">
              {formatNumber(jobTotal)} total
            </span>
          </div>
          <div className="card-pad">
            {jobEntries.length === 0 ? (
              <p className="text-[13px] text-neutral-500">No ingestion jobs run yet.</p>
            ) : (
              <DistributionBar
                entries={jobEntries}
                total={jobTotal}
                renderBadge={(s) => <StatusBadge status={s} />}
                colorClass="bg-gradient-to-r from-sky-400 to-indigo-500"
              />
            )}
          </div>
        </div>
      </section>

      {/* Module Grid */}
      <section className="card">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-black/[0.05] px-5 py-3.5">
          <div>
            <h2 className="text-[13px] font-semibold text-neutral-900">Platform modules</h2>
            <p className="text-[11.5px] text-neutral-500">Live capability status from backend</p>
          </div>
          <span className="chip bg-foundry-50 text-foundry-700 ring-foundry-200/70">
            {modules.filter((m) => m.state === 'available').length} / {modules.length} live
          </span>
        </div>
        <div className="grid gap-2.5 p-4 sm:grid-cols-2 xl:grid-cols-3">
          {modules.map((module) => (
            <div
              key={module.key}
              className="rounded-xl border border-black/[0.05] bg-white/70 p-3 transition hover:border-foundry-200 hover:bg-white hover:shadow-apple-pill"
            >
              <div className="flex items-start justify-between gap-2">
                <p className="text-[12.5px] font-semibold text-neutral-800">{module.label}</p>
                <ModuleStateBadge state={module.state} milestone={module.milestone} />
              </div>
              <p className="mt-1 text-[11.5px] leading-relaxed text-neutral-500">{module.detail}</p>
            </div>
          ))}
        </div>
      </section>

      <p className="px-1 text-[11px] text-neutral-400">
        {humanise(data.environment)} · {data.database_dialect} · Updated{' '}
        {formatDateTime(data.generated_at)}
      </p>
    </div>
  )
}
