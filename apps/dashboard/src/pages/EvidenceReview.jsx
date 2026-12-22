import { useState } from 'react'
import { api } from '../lib/api.js'
import { useAuth } from '../lib/auth.jsx'
import { formatDateTime, formatNumber, humanise, useApi } from '../lib/useApi.js'
import { EmptyState, ErrorState, LoadingState, Spinner } from '../components/States.jsx'

const PAGE_SIZE = 25

const VERIFICATION_TONES = {
  unverified: 'bg-neutral-100 text-neutral-600',
  machine_extracted: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  human_reviewed: 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200',
  expert_verified: 'bg-foundry-600 text-white',
  disputed: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
}

const STANCE_TONES = {
  supports: 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200',
  contradicts: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
  qualifies: 'bg-amber-50 text-amber-800 ring-1 ring-amber-200',
  context: 'bg-neutral-100 text-neutral-600',
}

function Badge({ map, value }) {
  return (
    <span className={`chip ${map[value] || 'bg-neutral-100 text-neutral-600'}`}>
      {humanise(value)}
    </span>
  )
}

function EvidencePanel({ evidence, onChanged, canReview, isExpert }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [showDetach, setShowDetach] = useState(false)
  const [reason, setReason] = useState('')
  const [strength, setStrength] = useState(evidence.strength)
  const [notes, setNotes] = useState('')

  async function run(fn) {
    setError(null)
    setBusy(true)
    try {
      await fn()
      onChanged()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <li className={`px-5 py-4 ${evidence.is_active ? '' : 'bg-neutral-50/70'}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge map={STANCE_TONES} value={evidence.stance} />
            <Badge map={VERIFICATION_TONES} value={evidence.verification_status} />
            <span className="chip bg-neutral-100 text-neutral-600">
              {humanise(evidence.evidence_class)}
            </span>
            <span className="chip bg-neutral-100 text-neutral-600">
              {humanise(evidence.strength)}
            </span>
            {evidence.extraction_method !== 'manual' ? (
              <span className="chip bg-sky-50 text-sky-700 ring-1 ring-sky-200">
                {evidence.extraction_method}
              </span>
            ) : null}
            {!evidence.is_active ? (
              <span className="chip bg-neutral-200 text-neutral-700">detached</span>
            ) : null}
          </div>

          {evidence.quoted_excerpt ? (
            <blockquote className="mt-2 border-l-2 border-neutral-300 pl-3 text-sm italic text-neutral-700">
              {evidence.quoted_excerpt}
            </blockquote>
          ) : null}

          <p className="mt-2 break-all font-mono text-xs text-neutral-500">
            {evidence.source_url || '(no URL)'}
            {evidence.page_number ? ` · page ${evidence.page_number}` : ''}
            {evidence.section_reference ? ` · ${evidence.section_reference}` : ''}
          </p>
          {evidence.citation ? (
            <p className="mt-1 text-xs text-neutral-600">{evidence.citation}</p>
          ) : null}
          {evidence.detached_reason ? (
            <p className="mt-1 text-xs text-amber-700">
              Detached: {evidence.detached_reason}
            </p>
          ) : null}
          {evidence.model_confidence !== null && evidence.model_confidence !== undefined ? (
            <p className="mt-1 text-xs text-neutral-500">
              Model confidence {evidence.model_confidence.toFixed(2)} — diagnostic only, not
              verification.
            </p>
          ) : null}
          {evidence.review_notes ? (
            <p className="mt-1 text-xs text-neutral-600">Review: {evidence.review_notes}</p>
          ) : null}
        </div>
      </div>

      {error ? (
        <div className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          {error}
        </div>
      ) : null}

      {canReview && evidence.is_active ? (
        <div className="mt-3 space-y-2">
          <div className="flex flex-wrap items-end gap-2">
            <div>
              <label className="label" htmlFor={`str-${evidence.id}`}>
                Strength
              </label>
              <select
                id={`str-${evidence.id}`}
                className="input py-1 text-xs"
                value={strength}
                onChange={(e) => setStrength(e.target.value)}
              >
                {['ungraded', 'weak', 'moderate', 'strong'].map((s) => (
                  <option key={s} value={s}>
                    {humanise(s)}
                  </option>
                ))}
              </select>
            </div>
            <div className="min-w-[180px] flex-1">
              <label className="label" htmlFor={`notes-${evidence.id}`}>
                Review notes
              </label>
              <input
                id={`notes-${evidence.id}`}
                className="input py-1 text-xs"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="What you checked"
              />
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className="btn-primary px-3 py-1 text-xs"
              disabled={busy}
              onClick={() =>
                run(() =>
                  api.reviewEvidence(evidence.id, {
                    verified: true,
                    strength,
                    notes: notes || null,
                  }),
                )
              }
            >
              Verify
            </button>
            {isExpert ? (
              <button
                type="button"
                className="btn-primary px-3 py-1 text-xs"
                disabled={busy}
                onClick={() =>
                  run(() =>
                    api.reviewEvidence(evidence.id, {
                      verified: true,
                      expert: true,
                      strength,
                      notes: notes || null,
                    }),
                  )
                }
              >
                Expert verify
              </button>
            ) : null}
            <button
              type="button"
              className="btn-secondary px-3 py-1 text-xs"
              disabled={busy}
              onClick={() =>
                run(() =>
                  api.reviewEvidence(evidence.id, {
                    verified: false,
                    notes: notes || null,
                  }),
                )
              }
            >
              Dispute
            </button>
            <button
              type="button"
              className="btn-secondary px-3 py-1 text-xs"
              onClick={() => setShowDetach((v) => !v)}
            >
              Detach
            </button>
          </div>

          {showDetach ? (
            <div className="flex flex-wrap items-end gap-2 rounded-lg bg-neutral-50 p-3">
              <div className="min-w-[240px] flex-1">
                <label className="label" htmlFor={`det-${evidence.id}`}>
                  Reason (required — the record is kept, not deleted)
                </label>
                <input
                  id={`det-${evidence.id}`}
                  className="input py-1 text-xs"
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                />
              </div>
              <button
                type="button"
                className="btn-secondary px-3 py-1 text-xs"
                disabled={busy || reason.trim().length < 3}
                onClick={() =>
                  run(async () => {
                    await api.detachEvidence(evidence.id, { reason })
                    setShowDetach(false)
                    setReason('')
                  })
                }
              >
                Confirm detach
              </button>
            </div>
          ) : null}
        </div>
      ) : null}
    </li>
  )
}


/**
 * The decision controls for one claim.
 *
 * A high-risk claim can be rejected or sent back by anyone who can review, but
 * approved only by a subject-matter reviewer. Refusing something is never the
 * dangerous direction, so the gate is one-sided on purpose. The button is
 * disabled rather than hidden, with the reason shown, because a reviewer who
 * cannot see why they are blocked assumes the system is broken.
 */
function ClaimDecision({ claim, onDone }) {
  const { canReview, canReviewHighRisk } = useAuth()
  const [notes, setNotes] = useState('')
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)
  const [done, setDone] = useState(null)

  if (!canReview) return null

  const highRisk = claim.risk_level === 'high'
  const blocked = highRisk && !canReviewHighRisk
  const decided = ['human_reviewed', 'expert_verified', 'disputed'].includes(
    claim.verification_status,
  )

  async function submit(decision) {
    setBusy(decision)
    setError(null)
    try {
      const result = await api.reviewClaim(claim.id, {
        decision,
        notes: notes.trim() || null,
      })
      setDone(result)
      setNotes('')
      onDone()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="card card-pad space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-neutral-800">Your decision</h3>
        {highRisk ? (
          <span className="chip bg-red-50 text-red-700">high risk</span>
        ) : null}
      </div>

      {decided ? (
        <p className="text-xs text-neutral-600">
          Already reviewed — status <strong>{claim.verification_status}</strong>.
          Submitting again records a new decision; the trail keeps both.
        </p>
      ) : null}

      {blocked ? (
        <p className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
          This claim is marked high risk, so approving it needs a subject-matter
          reviewer. Being an administrator does not grant that. You can still
          reject it or ask for a correction.
        </p>
      ) : null}

      <textarea
        className="input min-h-20 w-full text-sm"
        placeholder="What you checked — which page you opened, and what it said."
        value={notes}
        onChange={(e) => setNotes(e.target.value)}
      />

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className="btn-primary"
          disabled={blocked || busy !== null}
          title={blocked ? 'Needs a subject-matter reviewer' : 'Approve this claim'}
          onClick={() => submit('approve')}
        >
          {busy === 'approve' ? <Spinner /> : null}
          Approve claim
        </button>
        <button
          type="button"
          className="btn-secondary"
          disabled={busy !== null}
          onClick={() => submit('needs_correction')}
        >
          Request correction
        </button>
        <button
          type="button"
          className="btn-secondary"
          disabled={busy !== null}
          onClick={() => submit('reject')}
        >
          Reject
        </button>
      </div>

      {error ? <p className="text-xs text-red-700">{error}</p> : null}
      {done ? (
        <p className="text-xs text-foundry-800">
          Recorded: <strong>{done.decision}</strong> — status now{' '}
          <strong>{done.verification_status}</strong>
          {done.expert_review ? ' (expert verified)' : ''}. Saved to the audit log.
        </p>
      ) : null}
    </div>
  )
}

function ClaimPanel({ claimId, onChanged }) {
  const { canReview, user } = useAuth()
  const [includeDetached, setIncludeDetached] = useState(false)
  const claim = useApi(
    () => api.claim(claimId, includeDetached ? { include_detached: true } : {}),
    [claimId, includeDetached],
  )

  if (claim.loading) return <LoadingState label="Loading claim" />
  if (claim.error) return <ErrorState error={claim.error} onRetry={claim.reload} />

  const c = claim.data
  const r = c.readiness

  function reloadAll() {
    claim.reload()
    onChanged()
  }

  return (
    <div className="space-y-4">
      <div className="card card-pad">
        <p className="text-sm text-neutral-800">{c.statement}</p>
        <div className="mt-2 flex flex-wrap gap-2 text-xs">
          {[
            ['crop', c.crop_name],
            ['region', c.region],
            ['season', c.season],
            ['soil', c.soil_type],
            ['stage', c.growth_stage],
          ]
            .filter(([, v]) => v)
            .map(([k, v]) => (
              <span key={k} className="chip bg-neutral-100 text-neutral-600">
                {k}: {v}
              </span>
            ))}
          <Badge map={VERIFICATION_TONES} value={c.verification_status} />
          <span className="chip bg-neutral-100 text-neutral-600">rev {c.revision}</span>
        </div>
        {c.original_value_text ? (
          <p className="mt-2 text-xs text-neutral-600">
            As published: <strong>{c.original_value_text}</strong>
            {c.original_unit ? ` (${c.original_unit})` : ''}
          </p>
        ) : null}
      </div>

      <ClaimDecision claim={c} onDone={reloadAll} />

      {r ? (
        <div
          className={`rounded-lg border p-4 ${
            r.publishable
              ? 'border-foundry-200 bg-foundry-50'
              : 'border-amber-200 bg-amber-50'
          }`}
        >
          <p
            className={`text-sm font-semibold ${
              r.publishable ? 'text-foundry-800' : 'text-amber-900'
            }`}
          >
            {r.publishable ? 'Ready to publish' : 'Not publishable yet'}
          </p>
          <p className="mt-1 text-xs text-neutral-600">
            {r.supporting_active} supporting · {r.contradicting_active} contradicting ·{' '}
            {r.human_verified_evidence} human-verified · {r.authoritative_evidence}{' '}
            authoritative · {r.open_conflicts} open conflict(s)
          </p>
          {r.blockers.length ? (
            <ul className="mt-2 space-y-1 text-sm text-amber-900">
              {r.blockers.map((b) => (
                <li key={b} className="flex gap-2">
                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" />
                  <span>{b}</span>
                </li>
              ))}
            </ul>
          ) : null}
          {r.notes.length ? (
            <ul className="mt-2 space-y-1 text-xs text-neutral-600">
              {r.notes.map((n) => (
                <li key={n}>• {n}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      <div className="card overflow-hidden">
        <div className="flex items-center justify-between border-b border-neutral-200 px-5 py-3">
          <h3 className="text-sm font-semibold text-neutral-800">
            Evidence ({c.evidence.length})
          </h3>
          <label className="flex items-center gap-2 text-xs text-neutral-600">
            <input
              type="checkbox"
              checked={includeDetached}
              onChange={(e) => setIncludeDetached(e.target.checked)}
            />
            Show detached
          </label>
        </div>
        {c.evidence.length === 0 ? (
          <EmptyState
            title="No evidence attached"
            description="A claim with nothing behind it cannot be published."
          />
        ) : (
          <ul className="divide-y divide-neutral-100">
            {c.evidence.map((e) => (
              <EvidencePanel
                key={e.id}
                evidence={e}
                canReview={canReview}
                isExpert={user?.role === 'subject_matter_reviewer'}
                onChanged={reloadAll}
              />
            ))}
          </ul>
        )}
      </div>

      {c.conflicts?.length ? (
        <div className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h3 className="text-sm font-semibold text-neutral-800">Conflicts</h3>
            <p className="mt-0.5 text-xs text-neutral-500">
              Contradicting recommendations are preserved, never auto-resolved.
            </p>
          </div>
          <ul className="divide-y divide-neutral-100">
            {c.conflicts.map((k) => (
              <li key={k.id} className="px-5 py-2.5 text-sm">
                <span className="font-medium">{humanise(k.conflict_type)}</span>
                <span className="ml-2 text-xs text-neutral-500">
                  severity {k.severity} ·{' '}
                  {k.resolved ? `resolved (${k.resolution || 'n/a'})` : 'open'}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {c.revisions?.length ? (
        <div className="card overflow-hidden">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h3 className="text-sm font-semibold text-neutral-800">Revision history</h3>
          </div>
          <ul className="divide-y divide-neutral-100">
            {c.revisions.map((rev) => (
              <li key={rev.id} className="px-5 py-2.5 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-neutral-700">rev {rev.revision}</span>
                  <span className="text-neutral-500">{formatDateTime(rev.created_at)}</span>
                </div>
                <p className="mt-0.5 text-neutral-600">
                  changed: {(rev.changed_fields || []).join(', ') || '--'}
                  {rev.actor_label ? ` · by ${rev.actor_label}` : ''}
                </p>
                {rev.change_reason ? (
                  <p className="mt-0.5 text-neutral-500">{rev.change_reason}</p>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  )
}

export default function EvidenceReview() {
  const [selected, setSelected] = useState(null)
  const [search, setSearch] = useState('')
  const [withoutEvidence, setWithoutEvidence] = useState(false)
  const [offset, setOffset] = useState(0)

  const stats = useApi(() => api.evidenceStatistics(), [])
  const claims = useApi(
    () =>
      api.claims({
        limit: PAGE_SIZE,
        offset,
        ...(search && { search }),
        ...(withoutEvidence && { without_evidence: true }),
      }),
    [search, withoutEvidence, offset],
  )

  function reloadAll() {
    stats.reload()
    claims.reload()
  }

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-lg font-semibold tracking-tight text-neutral-900">
          Evidence Review
        </h1>
        <p className="mt-1 text-sm text-neutral-500">
          Every published agricultural fact must trace to a source document section. A model's
          confidence is never verification — only a person can verify evidence.
        </p>
      </header>

      {stats.loading ? (
        <LoadingState label="Loading evidence statistics" />
      ) : stats.error ? (
        <ErrorState error={stats.error} onRetry={stats.reload} />
      ) : (
        <section className="grid gap-3 sm:grid-cols-3 xl:grid-cols-6">
          {[
            ['Claims', stats.data.claims_total, false],
            ['Active evidence', stats.data.evidence_active, false],
            ['Awaiting review', stats.data.awaiting_review, true],
            ['No evidence', stats.data.claims_without_evidence, true],
            ['Open conflicts', stats.data.open_conflicts, true],
            ['Detached', stats.data.evidence_detached, false],
          ].map(([label, value, warn]) => (
            <div key={label} className="card card-pad">
              <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
                {label}
              </p>
              <p
                className={`mt-1 text-2xl font-semibold tabular-nums ${
                  warn && value > 0 ? 'text-amber-700' : 'text-neutral-900'
                }`}
              >
                {formatNumber(value)}
              </p>
            </div>
          ))}
        </section>
      )}

      <div className="card card-pad flex flex-wrap items-end gap-4">
        <div className="min-w-[220px] flex-1">
          <label className="label" htmlFor="claim-search">
            Search claims
          </label>
          <input
            id="claim-search"
            className="input"
            placeholder="Statement or crop"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setOffset(0)
            }}
          />
        </div>
        <label className="flex items-center gap-2 pb-2 text-sm text-neutral-700">
          <input
            type="checkbox"
            checked={withoutEvidence}
            onChange={(e) => {
              setWithoutEvidence(e.target.checked)
              setOffset(0)
            }}
          />
          Only claims with no evidence
        </label>
      </div>

      <div className="grid gap-4 lg:grid-cols-5">
        <div className="card overflow-hidden lg:col-span-2">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Claims</h2>
          </div>
          {claims.loading ? (
            <LoadingState label="Loading claims" />
          ) : claims.error ? (
            <ErrorState error={claims.error} onRetry={claims.reload} />
          ) : claims.data.items.length === 0 ? (
            <EmptyState
              title={search || withoutEvidence ? 'No claims match' : 'No claims yet'}
              description="Claims appear once documents are extracted and structured into knowledge."
            />
          ) : (
            <>
              <ul className="divide-y divide-neutral-100">
                {claims.data.items.map((c) => (
                  <li key={c.id}>
                    <button
                      type="button"
                      onClick={() => setSelected(c.id)}
                      className={`block w-full px-5 py-3 text-left transition hover:bg-neutral-50 ${
                        selected === c.id ? 'bg-foundry-50/60' : ''
                      }`}
                    >
                      <p className="line-clamp-2 text-sm text-neutral-800">{c.statement}</p>
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-xs">
                        <Badge map={VERIFICATION_TONES} value={c.verification_status} />
                        <span className="text-neutral-500">
                          {c.evidence_count} evidence
                          {c.contradicting_count > 0
                            ? ` · ${c.contradicting_count} contradicting`
                            : ''}
                        </span>
                      </div>
                    </button>
                  </li>
                ))}
              </ul>
              <div className="flex items-center justify-between border-t border-neutral-200 px-5 py-3 text-xs text-neutral-600">
                <span>
                  {offset + 1}–{Math.min(offset + PAGE_SIZE, claims.data.total)} of{' '}
                  {formatNumber(claims.data.total)}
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
                    disabled={offset + PAGE_SIZE >= claims.data.total}
                    onClick={() => setOffset(offset + PAGE_SIZE)}
                  >
                    Next
                  </button>
                </div>
              </div>
            </>
          )}
        </div>

        <div className="lg:col-span-3">
          {selected ? (
            <ClaimPanel claimId={selected} onChanged={reloadAll} />
          ) : (
            <div className="card">
              <EmptyState
                title="Select a claim"
                description="Choose a claim on the left to review its evidence, conflicts and revision history."
              />
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
