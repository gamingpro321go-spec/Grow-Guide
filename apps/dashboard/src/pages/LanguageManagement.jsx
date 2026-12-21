import { api } from '../lib/api.js'
import { formatNumber, useApi } from '../lib/useApi.js'
import { AsyncPanel, EmptyState } from '../components/States.jsx'

// A coverage report, not a translation tool — and the page says so rather than
// letting a reader infer otherwise from a row of healthy-looking counts.
//
// The column that matters is "approved claims". A language can show dozens of
// documents and still be unable to answer a single question, because documents
// are raw material and only approved claims are answers. A screen that showed
// "Tamil: enabled" would hide exactly the difference that decides whether the
// app is usable in a field.

export default function LanguageManagement() {
  const { data, error, loading, reload } = useApi(() => api.languageCoverage(), [])

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold tracking-tight text-neutral-900">
          Language Management
        </h1>
        <p className="mt-1 max-w-3xl text-sm text-neutral-600">
          What the platform holds in each language, counted from stored content. This is a
          coverage report: there is no translation pipeline, and nothing on this screen
          translates anything.
        </p>
      </header>

      <AsyncPanel loading={loading} error={error} data={data} onRetry={reload}>
        <>
          <div className="rounded-lg border border-sky-200 bg-sky-50 p-4 text-sm text-sky-900">
            {data?.notice}
          </div>

          <div className="card overflow-x-auto">
            <table className="min-w-full divide-y divide-neutral-200">
              <thead>
                <tr>
                  <th className="th">Language</th>
                  <th className="th text-right">Documents</th>
                  <th className="th text-right">Sections</th>
                  <th className="th text-right">Claims</th>
                  <th className="th text-right">Approved claims</th>
                  <th className="th text-right">Species names</th>
                  <th className="th text-right">Translations</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {data?.languages?.map((row) => {
                  const answerable = row.approved_claims > 0
                  return (
                    <tr key={row.code} className={answerable ? '' : 'bg-amber-50/40'}>
                      <td className="td">
                        <span className="text-sm font-medium text-neutral-800">{row.label}</span>
                        <span className="ml-1.5 font-mono text-xs text-neutral-500">
                          {row.code}
                        </span>
                        {row.is_target ? (
                          <span className="ml-2 chip bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200">
                            Target language
                          </span>
                        ) : null}
                        {!answerable ? (
                          <p className="mt-1 text-xs text-amber-800">
                            Cannot answer a question in this language yet: no approved claims.
                          </p>
                        ) : null}
                      </td>
                      <td className="td text-right tabular-nums">
                        {formatNumber(row.documents)}
                      </td>
                      <td className="td text-right tabular-nums">
                        {formatNumber(row.sections)}
                      </td>
                      <td className="td text-right tabular-nums">{formatNumber(row.claims)}</td>
                      <td
                        className={`td text-right tabular-nums ${
                          answerable ? 'font-semibold text-foundry-800' : 'text-amber-800'
                        }`}
                      >
                        {formatNumber(row.approved_claims)}
                      </td>
                      <td className="td text-right tabular-nums">
                        {formatNumber(row.species_names)}
                      </td>
                      <td className="td text-right tabular-nums">
                        {formatNumber(row.translations)}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          {(data?.languages?.length ?? 0) === 0 ? (
            <EmptyState title="No language data yet" />
          ) : null}

          <div className="grid gap-4 sm:grid-cols-3">
            <div className="card card-pad">
              <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
                Translation rows
              </p>
              <p className="mt-1 text-2xl font-semibold tabular-nums text-neutral-900">
                {formatNumber(data?.total_translations)}
              </p>
            </div>
            <div className="card card-pad">
              <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
                Machine translated
              </p>
              <p className="mt-1 text-2xl font-semibold tabular-nums text-neutral-900">
                {formatNumber(data?.machine_translations)}
              </p>
            </div>
            <div className="card card-pad">
              <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
                Awaiting expert review
              </p>
              <p
                className={`mt-1 text-2xl font-semibold tabular-nums ${
                  data?.translations_needing_expert_review > 0
                    ? 'text-amber-700'
                    : 'text-neutral-900'
                }`}
              >
                {formatNumber(data?.translations_needing_expert_review)}
              </p>
            </div>
          </div>

          <div className="card">
            <div className="border-b border-neutral-200 px-5 py-3">
              <h2 className="text-sm font-semibold text-neutral-800">
                What these numbers do and do not mean
              </h2>
            </div>
            <ul className="space-y-2 px-5 py-4 text-sm text-neutral-700">
              {data?.caveats?.map((caveat) => (
                <li key={caveat} className="flex gap-2">
                  <span aria-hidden className="text-neutral-400">
                    —
                  </span>
                  <span>{caveat}</span>
                </li>
              ))}
            </ul>
          </div>
        </>
      </AsyncPanel>
    </div>
  )
}
