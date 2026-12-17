import { Link } from 'react-router-dom'
import { api } from '../lib/api.js'
import { formatNumber, humanise, useApi } from '../lib/useApi.js'
import { AsyncPanel, EmptyState } from '../components/States.jsx'

// One screen, two modes. Every module detects its own duplicates and
// contradictions with rules that suit its data, and a reviewer should not have
// to visit six screens to find out what needs deciding.
//
// Nothing on this page resolves anything. It gathers and links out to wherever
// the decision is actually made, which is the only honest thing it can do:
// picking a winner between two sourced agricultural claims is a judgement, not
// a computation.

const SEVERITY_TONES = {
  high: 'bg-rose-50 text-rose-800 ring-1 ring-rose-200',
  critical: 'bg-rose-600 text-white',
  moderate: 'bg-amber-50 text-amber-900 ring-1 ring-amber-200',
  low: 'bg-neutral-100 text-neutral-700',
}

const SOURCE_LABELS = {
  claims: 'Claims',
  knowledge_graph: 'Knowledge graph',
  documents: 'Documents',
  images: 'Images',
  research: 'Research',
  recorded: 'Recorded earlier',
}

export default function QualityReview({ mode }) {
  const isConflicts = mode === 'conflicts'
  const { data, error, loading, reload } = useApi(
    () => (isConflicts ? api.qualityConflicts() : api.qualityDuplicates()),
    [mode],
  )

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold tracking-tight text-neutral-900">
          {isConflicts ? 'Conflicts' : 'Duplicate Detection'}
        </h1>
        <p className="mt-1 max-w-3xl text-sm text-neutral-600">
          {isConflicts
            ? 'Everything that genuinely contradicts, gathered from the claims, the knowledge graph and the research library. Two statements conflict only when they assert different things under the same conditions — differing region, season, soil or growth stage means differently scoped knowledge, and both are kept.'
            : 'Duplicate candidates from every module: identical document content, byte-identical and perceptually identical images, studies sharing a DOI or a title, and pairs recorded by earlier detection passes.'}
        </p>
      </header>

      <AsyncPanel loading={loading} error={error} data={data} onRetry={reload}>
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="card card-pad">
              <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
                Awaiting a decision
              </p>
              <p className="mt-1 text-2xl font-semibold tabular-nums text-neutral-900">
                {formatNumber(data?.total)}
              </p>
            </div>
            {Object.entries(data?.by_source || {}).map(([source, count]) => (
              <div key={source} className="card card-pad">
                <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
                  {SOURCE_LABELS[source] || humanise(source)}
                </p>
                <p className="mt-1 text-2xl font-semibold tabular-nums text-neutral-900">
                  {formatNumber(count)}
                </p>
              </div>
            ))}
          </div>

          <div className="rounded-lg border border-neutral-200 bg-neutral-50 p-4 text-sm text-neutral-700">
            {data?.notice}
          </div>

          <div className="card">
            {(data?.items?.length ?? 0) === 0 ? (
              <EmptyState
                title={isConflicts ? 'No contradictions found' : 'No duplicate candidates'}
                description={
                  isConflicts
                    ? 'No two active statements assert different values under identical conditions, and no retracted study is still being cited.'
                    : 'Nothing is byte-identical, perceptually identical or sharing an identifier across the collected material.'
                }
              />
            ) : (
              <ul className="divide-y divide-neutral-100">
                {data?.items?.map((item, index) => (
                  <li key={`${item.source}-${item.kind}-${index}`} className="px-5 py-4">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="chip bg-neutral-100 text-neutral-700">
                        {SOURCE_LABELS[item.source] || humanise(item.source)}
                      </span>
                      <span
                        className={`chip ${
                          SEVERITY_TONES[item.severity] || 'bg-neutral-100 text-neutral-700'
                        }`}
                      >
                        {humanise(item.severity)}
                      </span>
                      <span className="text-xs text-neutral-500">{humanise(item.kind)}</span>
                    </div>

                    <p className="mt-2 text-sm font-medium text-neutral-800">{item.summary}</p>
                    <p className="mt-1 text-sm text-neutral-600">{item.reason}</p>

                    {Object.keys(item.details || {}).length ? (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {Object.entries(item.details)
                          .filter(([, value]) => value !== null && value !== undefined)
                          .map(([key, value]) => (
                            <span
                              key={key}
                              className="chip bg-neutral-50 text-neutral-600 ring-1 ring-neutral-200"
                            >
                              {humanise(key)}:{' '}
                              {typeof value === 'object'
                                ? JSON.stringify(value)
                                : String(value)}
                            </span>
                          ))}
                      </div>
                    ) : null}

                    <div className="mt-2 flex flex-wrap items-center gap-3">
                      <span className="font-mono text-xs text-neutral-400">
                        {item.item_ids.map((id) => id.slice(0, 8)).join(' · ')}
                      </span>
                      {item.review_path ? (
                        <Link
                          to={item.review_path}
                          className="text-xs text-foundry-700 underline"
                        >
                          Decide this
                        </Link>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      </AsyncPanel>
    </div>
  )
}
