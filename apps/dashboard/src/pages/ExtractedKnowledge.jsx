import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../lib/api.js'
import { formatNumber, humanise, useApi } from '../lib/useApi.js'
import { AsyncPanel, EmptyState } from '../components/States.jsx'

// Claims as extracted, with the one thing that actually matters about each
// one: whether anything supports it. A claim with no active evidence is
// surfaced first rather than buried, because an unsupported claim that looks
// like every other row is how unsourced advice reaches a package.

const VERIFICATION_TONES = {
  unverified: 'bg-neutral-100 text-neutral-600',
  machine_extracted: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  human_reviewed: 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200',
  expert_verified: 'bg-foundry-600 text-white',
  disputed: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
}

function Stat({ label, value, hint, tone }) {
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

export default function ExtractedKnowledge() {
  const [search, setSearch] = useState('')
  const [verification, setVerification] = useState('')
  const [unsupportedOnly, setUnsupportedOnly] = useState(false)

  const stats = useApi(() => api.evidenceStatistics(), [])
  const claims = useApi(
    () =>
      api.claims({
        ...(search.trim() ? { search: search.trim() } : {}),
        ...(verification ? { verification_status: verification } : {}),
        ...(unsupportedOnly ? { without_evidence: true } : {}),
        limit: 100,
      }),
    [search, verification, unsupportedOnly],
  )

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold tracking-tight text-neutral-900">
          Extracted Knowledge
        </h1>
        <p className="mt-1 max-w-3xl text-sm text-neutral-600">
          Claims as extracted from collected documents, with their original wording and units
          preserved exactly. Nothing here is approved knowledge: a claim is publishable only
          once a person has reviewed it and active, human-verified evidence supports it.
        </p>
      </header>

      <AsyncPanel
        loading={stats.loading}
        error={stats.error}
        data={stats.data}
        onRetry={stats.reload}
      >
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Stat label="Claims" value={stats.data?.claims_total} />
          <Stat
            label="Active evidence"
            value={stats.data?.evidence_active}
            hint={`${formatNumber(stats.data?.evidence_detached)} detached, kept with its reason`}
          />
          <Stat
            label="Without evidence"
            value={stats.data?.claims_without_evidence}
            hint="Cannot be published in this state"
            tone="warn"
          />
          <Stat
            label="Awaiting review"
            value={stats.data?.awaiting_review}
            hint="Model confidence does not clear these"
            tone="warn"
          />
        </div>
      </AsyncPanel>

      <div className="card card-pad">
        <div className="grid gap-4 md:grid-cols-3">
          <div>
            <label className="label" htmlFor="ek-search">
              Search
            </label>
            <input
              id="ek-search"
              className="input"
              placeholder="Statement or crop"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </div>
          <div>
            <label className="label" htmlFor="ek-verification">
              Verification
            </label>
            <select
              id="ek-verification"
              className="input"
              value={verification}
              onChange={(event) => setVerification(event.target.value)}
            >
              <option value="">Any state</option>
              {Object.keys(VERIFICATION_TONES).map((state) => (
                <option key={state} value={state}>
                  {humanise(state)}
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-end">
            <label className="flex items-center gap-2 pb-2 text-xs text-neutral-600">
              <input
                type="checkbox"
                checked={unsupportedOnly}
                onChange={(event) => setUnsupportedOnly(event.target.checked)}
              />
              Only claims with no active evidence
            </label>
          </div>
        </div>
      </div>

      <div className="card">
        <AsyncPanel
          loading={claims.loading}
          error={claims.error}
          data={claims.data}
          isEmpty={(claims.data?.items?.length ?? 0) === 0}
          onRetry={claims.reload}
          empty={
            <EmptyState
              title={
                search || verification || unsupportedOnly
                  ? 'No matches'
                  : 'No claims extracted yet'
              }
              description={
                search || verification || unsupportedOnly
                  ? 'No claim matches these filters.'
                  : 'Claims appear once a document from a source with recorded extraction permission has been processed. Nothing is seeded.'
              }
              action={
                <Link to="/documents" className="btn-secondary">
                  Open documents
                </Link>
              }
            />
          }
        >
          <>
            <p className="px-5 pt-3 text-xs text-neutral-500">
              {formatNumber(claims.data?.total)} claim{claims.data?.total === 1 ? '' : 's'}
            </p>
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-neutral-200">
                <thead>
                  <tr>
                    <th className="th">Statement</th>
                    <th className="th">Applies to</th>
                    <th className="th">Value as written</th>
                    <th className="th">Evidence</th>
                    <th className="th">Review</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {claims.data?.items?.map((claim) => (
                    <tr
                      key={claim.id}
                      className={claim.evidence_count === 0 ? 'bg-amber-50/40' : ''}
                    >
                      <td className="td">
                        <span className="block max-w-md text-sm text-neutral-800">
                          {claim.statement}
                        </span>
                        <span className="mt-0.5 block text-xs text-neutral-500">
                          {humanise(claim.claim_type)}
                        </span>
                      </td>
                      <td className="td text-xs">
                        {[claim.crop_name, claim.region, claim.season]
                          .filter(Boolean)
                          .map((value) => (
                            <span
                              key={value}
                              className="mr-1.5 chip bg-neutral-100 text-neutral-600"
                            >
                              {value}
                            </span>
                          ))}
                        {!claim.crop_name && !claim.region && !claim.season ? (
                          <span className="text-neutral-400">Unscoped</span>
                        ) : null}
                      </td>
                      <td className="td font-mono text-xs">
                        {claim.original_value_text || '--'}
                      </td>
                      <td className="td">
                        {claim.evidence_count === 0 ? (
                          <span className="chip bg-amber-100 text-amber-900">
                            No evidence
                          </span>
                        ) : (
                          <>
                            <span className="tabular-nums text-sm text-neutral-800">
                              {formatNumber(claim.evidence_count)}
                            </span>
                            {claim.contradicting_count > 0 ? (
                              <span className="ml-1.5 chip bg-rose-50 text-rose-700 ring-1 ring-rose-200">
                                {claim.contradicting_count} contradicting
                              </span>
                            ) : null}
                          </>
                        )}
                      </td>
                      <td className="td">
                        <span
                          className={`chip ${
                            VERIFICATION_TONES[claim.verification_status] ||
                            'bg-neutral-100 text-neutral-600'
                          }`}
                        >
                          {humanise(claim.verification_status)}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="border-t border-neutral-200 px-5 py-3 text-xs text-neutral-500">
              Decisions are recorded in the{' '}
              <Link to="/review-queue" className="text-foundry-700 underline">
                review queue
              </Link>
              , where a claim's evidence, revisions and publication readiness are shown
              together.
            </p>
          </>
        </AsyncPanel>
      </div>
    </div>
  )
}
