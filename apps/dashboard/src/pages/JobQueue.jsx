import { useEffect, useState } from 'react'
import { api } from '../lib/api.js'
import { useAuth } from '../lib/auth.jsx'
import { formatDateTime, formatNumber, humanise, useApi } from '../lib/useApi.js'
import { EmptyState, ErrorState, LoadingState } from '../components/States.jsx'

const PAGE_SIZE = 25

const STATE_TONES = {
  queued: 'bg-neutral-100 text-neutral-600',
  running: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  retrying: 'bg-amber-50 text-amber-800 ring-1 ring-amber-200',
  completed: 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200',
  failed: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
  cancelled: 'bg-neutral-200 text-neutral-700',
  dead_lettered: 'bg-rose-600 text-white',
}

function StateBadge({ state }) {
  return (
    <span className={`chip ${STATE_TONES[state] || 'bg-neutral-100 text-neutral-600'}`}>
      {humanise(state)}
    </span>
  )
}

function Stat({ label, value, tone, hint }) {
  return (
    <div className="card card-pad">
      <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">{label}</p>
      <p
        className={`mt-1 text-2xl font-semibold tabular-nums ${
          tone === 'warn' && value > 0 ? 'text-amber-700' : 'text-neutral-900'
        }`}
      >
        {formatNumber(value)}
      </p>
      {hint ? <p className="mt-1 text-xs text-neutral-500">{hint}</p> : null}
    </div>
  )
}

function JobDetail({ jobId, onChanged }) {
  const { isAdmin } = useAuth()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [reason, setReason] = useState('')
  const job = useApi(() => api.queueJob(jobId), [jobId])

  if (job.loading) return <LoadingState label="Loading job" />
  if (job.error) return <ErrorState error={job.error} onRetry={job.reload} />
  const j = job.data

  async function run(fn) {
    setError(null)
    setBusy(true)
    try {
      await fn()
      job.reload()
      onChanged()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const canCancel = !['completed', 'cancelled', 'dead_lettered'].includes(j.state)
  const canRetry = ['failed', 'cancelled', 'dead_lettered'].includes(j.state)

  return (
    <div className="space-y-4">
      <div className="card card-pad">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <p className="font-mono text-sm font-medium text-neutral-800">{j.task}</p>
            <p className="mt-0.5 font-mono text-xs text-neutral-500">{j.id}</p>
          </div>
          <StateBadge state={j.state} />
        </div>

        <dl className="mt-3 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
          {[
            ['Queue', j.queue],
            ['Priority', j.priority],
            ['Attempts', `${j.attempts} of ${j.max_attempts}`],
            ['Worker', j.locked_by],
            ['Scheduled', formatDateTime(j.scheduled_at)],
            ['Started', formatDateTime(j.started_at)],
            ['Finished', formatDateTime(j.finished_at)],
            ['Lease expires', formatDateTime(j.lease_expires_at)],
            ['Dedupe key', j.dedupe_key],
          ].map(([label, value]) => (
            <div key={label}>
              <dt className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
                {label}
              </dt>
              <dd className="mt-0.5 break-all text-neutral-800">{value ?? '--'}</dd>
            </div>
          ))}
        </dl>

        {j.state === 'running' ? (
          <div className="mt-3">
            <div className="h-2 w-full overflow-hidden rounded bg-neutral-200">
              <div
                className="h-full bg-foundry-500 transition-all"
                style={{ width: `${j.progress_percent}%` }}
              />
            </div>
            <p className="mt-1 text-xs text-neutral-600">
              {j.progress_percent.toFixed(0)}%
              {j.progress_message ? ` — ${j.progress_message}` : ''}
            </p>
          </div>
        ) : null}

        {j.cancel_requested && j.state === 'running' ? (
          <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
            Cancellation requested — the worker will stop at its next checkpoint rather than
            abandoning a partial write. {j.cancel_reason}
          </p>
        ) : null}

        {j.error ? (
          <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-3">
            <p className="text-sm font-semibold text-rose-800">Error</p>
            <p className="mt-1 text-sm text-rose-700">{j.error}</p>
            {j.error_detail ? (
              <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap text-xs text-rose-700">
                {j.error_detail}
              </pre>
            ) : null}
          </div>
        ) : null}

        {Object.keys(j.result || {}).length ? (
          <div className="mt-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
              Result
            </p>
            <pre className="mt-1 max-h-48 overflow-auto rounded bg-neutral-50 p-2 text-xs">
              {JSON.stringify(j.result, null, 2)}
            </pre>
          </div>
        ) : null}

        {error ? (
          <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
            {error}
          </div>
        ) : null}

        {isAdmin ? (
          <div className="mt-4 space-y-2">
            {canCancel ? (
              <div className="flex flex-wrap items-end gap-2">
                <div className="min-w-[200px] flex-1">
                  <label className="label" htmlFor="cancel-reason">
                    Cancel reason
                  </label>
                  <input
                    id="cancel-reason"
                    className="input py-1 text-xs"
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                  />
                </div>
                <button
                  type="button"
                  className="btn-secondary px-3 py-1 text-xs"
                  disabled={busy || reason.trim().length < 3}
                  onClick={() => run(() => api.cancelQueueJob(j.id, { reason }))}
                >
                  Cancel job
                </button>
              </div>
            ) : null}
            {canRetry ? (
              <button
                type="button"
                className="btn-primary px-3 py-1 text-xs"
                disabled={busy}
                onClick={() => run(() => api.retryQueueJob(j.id))}
              >
                Retry (grants one more attempt)
              </button>
            ) : null}
          </div>
        ) : null}
      </div>

      <div className="card overflow-hidden">
        <div className="border-b border-neutral-200 px-5 py-3">
          <h3 className="text-sm font-semibold text-neutral-800">
            History ({j.events?.length ?? 0})
          </h3>
        </div>
        <ul className="divide-y divide-neutral-100">
          {(j.events || []).map((e) => (
            <li key={e.id} className="px-5 py-2.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-neutral-800">{humanise(e.action)}</span>
                <span className="text-neutral-500">{formatDateTime(e.created_at)}</span>
              </div>
              <p className="mt-0.5 text-neutral-600">
                {e.worker ? `${e.worker} · ` : ''}
                {e.attempt != null ? `attempt ${e.attempt}` : ''}
              </p>
              {e.message ? <p className="mt-0.5 text-neutral-600">{e.message}</p> : null}
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}

export default function JobQueue() {
  const { isAdmin } = useAuth()
  const [stateFilter, setStateFilter] = useState('')
  const [selected, setSelected] = useState(null)
  const [offset, setOffset] = useState(0)
  const [sweepResult, setSweepResult] = useState(null)
  const [autoRefresh, setAutoRefresh] = useState(true)

  const stats = useApi(() => api.queueStatistics(), [])
  const workers = useApi(() => api.queueWorkers(), [])
  const execution = useApi(() => api.queueExecutionModel(), [])
  const [drainResult, setDrainResult] = useState(null)
  const jobs = useApi(
    () =>
      api.queueJobs({
        limit: PAGE_SIZE,
        offset,
        ...(stateFilter && { state: stateFilter }),
      }),
    [stateFilter, offset],
  )

  function reloadAll() {
    stats.reload()
    workers.reload()
    execution.reload()
    jobs.reload()
  }

  // A queue view is only useful if it is current; poll while anything is live.
  useEffect(() => {
    if (!autoRefresh) return undefined
    const timer = setInterval(reloadAll, 5000)
    return () => clearInterval(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoRefresh, stateFilter, offset])

  const s = stats.data
  const noWorkers = s && s.workers_alive === 0 && s.ready_now > 0

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-neutral-900">Job Queue</h1>
          <p className="mt-1 text-sm text-neutral-500">
            Durable background work. A job survives a worker being killed: its lease lapses and
            another worker picks it up.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-2 text-xs text-neutral-600">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={(e) => setAutoRefresh(e.target.checked)}
            />
            Auto-refresh
          </label>
          {isAdmin ? (
            <button
              type="button"
              className="btn-secondary"
              onClick={async () => {
                const body = await api.sweepQueue()
                setSweepResult(body)
                reloadAll()
              }}
            >
              Run recovery sweep
            </button>
          ) : null}
          {isAdmin ? (
            <button
              type="button"
              className="btn-primary"
              onClick={async () => {
                setDrainResult(null)
                setDrainResult(await api.drainQueue())
                reloadAll()
              }}
            >
              Drain now
            </button>
          ) : null}
        </div>
      </header>

      {/* How work actually gets run here. Shown unconditionally rather than
          only when something looks wrong: an operator who does not know this
          deployment has no background worker will read every queue figure
          below incorrectly. */}
      {execution.data && !execution.data.continuous_processing ? (
        <div className="rounded-lg border border-sky-200 bg-sky-50 p-4">
          <p className="text-sm font-semibold text-sky-900">
            This deployment has no background worker
          </p>
          <p className="mt-1 text-sm text-sky-800">
            Queued work runs only while this service is awake, in bounded drains of up to{' '}
            {execution.data.max_jobs_per_drain} job(s). Nothing is lost — the queue is database
            rows, and a job interrupted by the service sleeping is reclaimed when its lease
            lapses — but <strong>no job is guaranteed to run within any particular time</strong>,
            and there is no scheduler.
          </p>
          <ul className="mt-2 space-y-1 text-xs text-sky-800">
            {execution.data.to_get_continuous_processing?.map((line) => (
              <li key={line}>— {line}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {drainResult ? (
        <div className="rounded-lg border border-foundry-200 bg-foundry-50 px-4 py-3 text-sm text-foundry-800">
          Drain: {drainResult.jobs_processed} job(s) in {drainResult.duration_seconds}s, stopped
          because {humanise(drainResult.stopped_because).toLowerCase()}.
          {drainResult.recovered_stale > 0
            ? ` ${drainResult.recovered_stale} stale job(s) reclaimed first.`
            : ''}
          {drainResult.warnings?.map((warning) => (
            <p key={warning} className="mt-1 text-amber-800">
              {warning}
            </p>
          ))}
        </div>
      ) : null}

      {noWorkers ? (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-4">
          <p className="text-sm font-semibold text-amber-900">
            Jobs are waiting and nothing is consuming the queue
          </p>
          <p className="mt-1 text-sm text-amber-800">
            {formatNumber(s.ready_now)} job(s) are ready to run. Use “Drain now” to take a
            bounded batch, start a worker with{' '}
            <code className="font-mono">python -m app.workers.runner</code> on a machine that
            stays awake, or leave them: they are durable and will keep.
          </p>
        </div>
      ) : null}

      {sweepResult ? (
        <div className="rounded-lg border border-foundry-200 bg-foundry-50 px-4 py-3 text-sm text-foundry-800">
          Sweep: {sweepResult.jobs_recovered} job(s) reclaimed,{' '}
          {sweepResult.workers_marked_lost} worker(s) marked lost. {sweepResult.note}
        </div>
      ) : null}

      {stats.loading ? (
        <LoadingState label="Loading queue statistics" />
      ) : stats.error ? (
        <ErrorState error={stats.error} onRetry={stats.reload} />
      ) : (
        <section className="grid gap-3 sm:grid-cols-3 xl:grid-cols-6">
          <Stat label="Ready now" value={s.ready_now} />
          <Stat label="Running" value={s.running} />
          <Stat label="Retrying" value={s.by_state?.retrying ?? 0} tone="warn" />
          <Stat label="Dead-lettered" value={s.dead_lettered} tone="warn" />
          <Stat label="Workers alive" value={s.workers_alive} />
          <Stat
            label="Oldest wait"
            value={Math.round(s.oldest_ready_age_seconds ?? 0)}
            hint="seconds"
            tone={s.oldest_ready_age_seconds > 300 ? 'warn' : undefined}
          />
        </section>
      )}

      <section className="card overflow-hidden">
        <div className="border-b border-neutral-200 px-5 py-3">
          <h2 className="text-sm font-semibold text-neutral-800">Workers</h2>
          <p className="mt-0.5 text-xs text-neutral-500">
            Liveness is derived from the heartbeat, not the stored state — a crashed worker
            never gets to update its own row.
          </p>
        </div>
        {workers.loading ? (
          <LoadingState label="Loading workers" />
        ) : workers.error ? (
          <ErrorState error={workers.error} onRetry={workers.reload} />
        ) : workers.data.items.length === 0 ? (
          <EmptyState
            title="No workers have registered"
            description="Start one with: python -m app.workers.runner --queues default,ingestion"
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-neutral-200">
              <thead className="bg-neutral-50">
                <tr>
                  <th className="th">Worker</th>
                  <th className="th">State</th>
                  <th className="th">Queues</th>
                  <th className="th text-right">Heartbeat</th>
                  <th className="th">Alive</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {workers.data.items.map((w) => (
                  <tr key={w.id}>
                    <td className="td">
                      <p className="font-mono text-xs text-neutral-800">{w.name}</p>
                      {w.hostname ? (
                        <p className="text-xs text-neutral-500">
                          {w.hostname}
                          {w.pid ? ` · pid ${w.pid}` : ''}
                        </p>
                      ) : null}
                    </td>
                    <td className="td text-xs">{humanise(w.state)}</td>
                    <td className="td text-xs">{(w.queues || []).join(', ')}</td>
                    <td className="td text-right text-xs tabular-nums">
                      {w.seconds_since_heartbeat == null
                        ? '--'
                        : `${Math.round(w.seconds_since_heartbeat)}s ago`}
                    </td>
                    <td className="td">
                      <span
                        className={`chip ${
                          w.is_alive
                            ? 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200'
                            : 'bg-rose-50 text-rose-700 ring-1 ring-rose-200'
                        }`}
                      >
                        {w.is_alive ? 'alive' : 'not responding'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <div className="card card-pad flex flex-wrap items-end gap-4">
        <div>
          <label className="label" htmlFor="state">
            State
          </label>
          <select
            id="state"
            className="input"
            value={stateFilter}
            onChange={(e) => {
              setStateFilter(e.target.value)
              setOffset(0)
            }}
          >
            {[
              '',
              'queued',
              'running',
              'retrying',
              'completed',
              'failed',
              'cancelled',
              'dead_lettered',
            ].map((v) => (
              <option key={v} value={v}>
                {v ? humanise(v) : 'All'}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-5">
        <div className="card overflow-hidden lg:col-span-3">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Jobs</h2>
          </div>
          {jobs.loading ? (
            <LoadingState label="Loading jobs" />
          ) : jobs.error ? (
            <ErrorState error={jobs.error} onRetry={jobs.reload} />
          ) : jobs.data.items.length === 0 ? (
            <EmptyState
              title={stateFilter ? 'No jobs in this state' : 'No jobs yet'}
              description="Jobs appear when a discovery audit, ingest or maintenance task is queued."
            />
          ) : (
            <>
              <ul className="divide-y divide-neutral-100">
                {jobs.data.items.map((j) => (
                  <li key={j.id}>
                    <button
                      type="button"
                      onClick={() => setSelected(j.id)}
                      className={`block w-full px-5 py-3 text-left transition hover:bg-neutral-50 ${
                        selected === j.id ? 'bg-foundry-50/60' : ''
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-xs font-medium text-neutral-800">
                          {j.task}
                        </span>
                        <StateBadge state={j.state} />
                      </div>
                      <p className="mt-1 text-xs text-neutral-500">
                        {j.queue} · priority {j.priority} · attempt {j.attempts}/
                        {j.max_attempts}
                        {j.locked_by ? ` · ${j.locked_by}` : ''}
                      </p>
                      {j.error ? (
                        <p className="mt-1 line-clamp-1 text-xs text-rose-700">{j.error}</p>
                      ) : null}
                    </button>
                  </li>
                ))}
              </ul>
              <div className="flex items-center justify-between border-t border-neutral-200 px-5 py-3 text-xs text-neutral-600">
                <span>
                  {offset + 1}–{Math.min(offset + PAGE_SIZE, jobs.data.total)} of{' '}
                  {formatNumber(jobs.data.total)}
                </span>
                <div className="flex gap-2">
                  <button
                    type="button"
                    className="btn-secondary px-2 py-1 text-xs"
                    disabled={offset === 0}
                    onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                  >
                    Prev
                  </button>
                  <button
                    type="button"
                    className="btn-secondary px-2 py-1 text-xs"
                    disabled={offset + PAGE_SIZE >= jobs.data.total}
                    onClick={() => setOffset(offset + PAGE_SIZE)}
                  >
                    Next
                  </button>
                </div>
              </div>
            </>
          )}
        </div>

        <div className="lg:col-span-2">
          {selected ? (
            <JobDetail jobId={selected} onChanged={reloadAll} />
          ) : (
            <div className="card">
              <EmptyState
                title="Select a job"
                description="Choose a job to see its progress, result, error and full history."
              />
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
