import { useState } from 'react'
import { api } from '../lib/api.js'
import { formatNumber, humanise, useApi } from '../lib/useApi.js'
import { AsyncPanel, EmptyState } from '../components/States.jsx'

const STATUS_BADGE = {
  pending: 'bg-amber-50 text-amber-900 ring-1 ring-amber-200',
  reviewed: 'bg-sky-50 text-sky-900 ring-1 ring-sky-200',
  accepted: 'bg-emerald-50 text-emerald-900 ring-1 ring-emerald-200',
  rejected: 'bg-rose-50 text-rose-800 ring-1 ring-rose-200',
}

const TYPE_LABEL = {
  observation: 'Observation',
  question: 'Question',
  correction: 'Correction',
  pest_report: 'Pest / Disease',
}

export default function Submissions() {
  const [statusFilter, setStatusFilter] = useState('')
  const [busyId, setBusyId] = useState(null)
  const [notes, setNotes] = useState({})
  const [actionError, setActionError] = useState(null)

  const { data, error, loading, reload } = useApi(
    () => api.submissions(statusFilter ? { status: statusFilter } : {}),
    [statusFilter],
  )

  async function decide(item, nextStatus) {
    setActionError(null)
    setBusyId(item.id)
    try {
      await api.reviewSubmission(item.id, {
        status: nextStatus,
        reviewer_notes: notes[item.id] ?? item.reviewer_notes ?? '',
      })
      reload()
    } catch (e) {
      setActionError(e?.message || 'Could not update submission.')
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold tracking-tight text-neutral-900">
          Field Submissions
        </h1>
        <p className="mt-1 max-w-3xl text-sm text-neutral-600">
          Observations, unanswered questions, pest reports and corrections sent by
          farmers from the Grow Guide mobile app. Submissions never enter the
          published knowledge base automatically — a reviewer decides what is
          worth investigating or adding.
        </p>
      </header>

      <div className="flex flex-wrap gap-2">
        {[
          { value: '', label: 'All' },
          { value: 'pending', label: 'Pending' },
          { value: 'reviewed', label: 'Reviewed' },
          { value: 'accepted', label: 'Accepted' },
          { value: 'rejected', label: 'Rejected' },
        ].map((tab) => (
          <button
            key={tab.value || 'all'}
            type="button"
            onClick={() => setStatusFilter(tab.value)}
            className={`rounded-lg px-3 py-1.5 text-sm font-medium transition ${
              statusFilter === tab.value
                ? 'bg-foundry-700 text-white'
                : 'bg-white text-neutral-700 ring-1 ring-neutral-200 hover:bg-neutral-50'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {actionError && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {actionError}
        </div>
      )}

      <AsyncPanel loading={loading} error={error} data={data} onRetry={reload}>
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <div className="card card-pad">
              <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
                Total received
              </p>
              <p className="mt-1 text-2xl font-semibold tabular-nums text-neutral-900">
                {formatNumber(data?.total)}
              </p>
            </div>
            {['pending', 'reviewed', 'accepted', 'rejected'].map((s) => (
              <div key={s} className="card card-pad">
                <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
                  {humanise(s)}
                </p>
                <p className="mt-1 text-2xl font-semibold tabular-nums text-neutral-900">
                  {formatNumber(data?.by_status?.[s] ?? 0)}
                </p>
              </div>
            ))}
          </div>

          <div className="card divide-y divide-neutral-200">
            {(data?.items?.length ?? 0) === 0 ? (
              <EmptyState
                title="No submissions yet"
                body="Reports and questions sent from the Grow Guide mobile app will appear here for review."
              />
            ) : (
              data.items.map((item) => (
                <div key={item.id} className="p-5 space-y-3">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="rounded bg-neutral-100 px-2 py-0.5 text-xs font-medium text-neutral-700">
                          {TYPE_LABEL[item.submission_type] || humanise(item.submission_type)}
                        </span>
                        <span
                          className={`rounded px-2 py-0.5 text-xs font-medium ${
                            STATUS_BADGE[item.status] || 'bg-neutral-100 text-neutral-700'
                          }`}
                        >
                          {humanise(item.status)}
                        </span>
                        {item.crop_or_subject && (
                          <span className="text-xs font-medium text-foundry-700">
                            {item.crop_or_subject}
                          </span>
                        )}
                      </div>
                      <h2 className="mt-1.5 text-base font-semibold text-neutral-900">
                        {item.title}
                      </h2>
                    </div>
                    <div className="text-right text-xs text-neutral-500">
                      <div>{item.region || 'Region not given'}</div>
                      <div>
                        {item.reporter_name || 'Anonymous'}
                        {item.language_code ? ` · ${item.language_code}` : ''}
                      </div>
                    </div>
                  </div>

                  <p className="whitespace-pre-wrap text-sm text-neutral-700">
                    {item.details}
                  </p>

                  <div className="flex flex-col gap-2 pt-2 sm:flex-row sm:items-center">
                    <input
                      type="text"
                      placeholder="Reviewer notes (optional)"
                      value={notes[item.id] ?? item.reviewer_notes ?? ''}
                      onChange={(e) =>
                        setNotes((prev) => ({ ...prev, [item.id]: e.target.value }))
                      }
                      className="flex-1 rounded-lg border border-neutral-300 px-3 py-1.5 text-sm text-neutral-900 focus:border-foundry-600 focus:outline-none"
                    />
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={busyId === item.id}
                        onClick={() => decide(item, 'accepted')}
                        className="rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-800 disabled:opacity-50"
                      >
                        Accept
                      </button>
                      <button
                        type="button"
                        disabled={busyId === item.id}
                        onClick={() => decide(item, 'reviewed')}
                        className="rounded-lg bg-sky-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-800 disabled:opacity-50"
                      >
                        Mark reviewed
                      </button>
                      <button
                        type="button"
                        disabled={busyId === item.id}
                        onClick={() => decide(item, 'rejected')}
                        className="rounded-lg bg-rose-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-800 disabled:opacity-50"
                      >
                        Reject
                      </button>
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        </>
      </AsyncPanel>
    </div>
  )
}
