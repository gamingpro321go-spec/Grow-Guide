import { useState } from 'react'
import { api } from '../lib/api.js'
import { useAuth } from '../lib/auth.jsx'
import { formatDateTime, formatNumber, humanise, useApi } from '../lib/useApi.js'
import { EmptyState, ErrorState, LoadingState } from '../components/States.jsx'

const PAGE_SIZE = 25

const VERIFICATION_TONES = {
  unverified: 'bg-neutral-100 text-neutral-600',
  machine_extracted: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  human_reviewed: 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200',
  expert_verified: 'bg-foundry-600 text-white',
  disputed: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
}

function VerificationBadge({ status }) {
  return (
    <span className={`chip ${VERIFICATION_TONES[status] || 'bg-neutral-100 text-neutral-600'}`}>
      {humanise(status)}
    </span>
  )
}

function ImportPanel({ sourceRef, onDone }) {
  const [group, setGroup] = useState('')
  const [family, setFamily] = useState('')
  const [maxSpecies, setMaxSpecies] = useState(200)
  const [vernacularLimit, setVernacularLimit] = useState(20)
  const [includeSynonyms, setIncludeSynonyms] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [result, setResult] = useState(null)

  async function start() {
    setError(null)
    setResult(null)
    setBusy(true)
    try {
      const payload = {
        max_species: Number(maxSpecies),
        vernacular_limit: Number(vernacularLimit),
        include_synonyms: includeSynonyms,
      }
      if (group) payload.groups = [group]
      if (family) payload.families = [family]
      const body = await api.startSpeciesImport(payload)
      setResult(body)
      onDone()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4 p-5">
      <div className="rounded-lg bg-neutral-50 p-3 text-xs text-neutral-600">
        <p>
          <strong>{sourceRef.dataset_title}</strong> — licence{' '}
          <strong>{sourceRef.licence}</strong>{' '}
          <a
            href={sourceRef.licence_url}
            target="_blank"
            rel="noreferrer"
            className="text-foundry-700 underline"
          >
            (terms)
          </a>
        </p>
        <p className="mt-1">{sourceRef.attribution}</p>
        <p className="mt-1">{sourceRef.note}</p>
      </div>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <div>
          <label className="label" htmlFor="imp-group">
            Family group
          </label>
          <select
            id="imp-group"
            className="input"
            value={group}
            onChange={(e) => {
              setGroup(e.target.value)
              if (e.target.value) setFamily('')
            }}
          >
            <option value="">(none)</option>
            {Object.keys(sourceRef.groups || {}).map((g) => (
              <option key={g} value={g}>
                {g} ({sourceRef.groups[g].length} families)
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="imp-family">
            Single family
          </label>
          <select
            id="imp-family"
            className="input"
            value={family}
            onChange={(e) => {
              setFamily(e.target.value)
              if (e.target.value) setGroup('')
            }}
          >
            <option value="">(none)</option>
            {Object.keys(sourceRef.verified_families || {}).map((f) => (
              <option key={f} value={f}>
                {f}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="imp-max">
            Max species
          </label>
          <input
            id="imp-max"
            type="number"
            min="1"
            max="20000"
            className="input"
            value={maxSpecies}
            onChange={(e) => setMaxSpecies(e.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="imp-vern">
            Vernacular names per family
          </label>
          <input
            id="imp-vern"
            type="number"
            min="0"
            max="500"
            className="input"
            value={vernacularLimit}
            onChange={(e) => setVernacularLimit(e.target.value)}
          />
        </div>
      </div>

      <label className="flex items-start gap-2 text-sm text-neutral-700">
        <input
          type="checkbox"
          className="mt-0.5"
          checked={includeSynonyms}
          onChange={(e) => setIncludeSynonyms(e.target.checked)}
        />
        <span>Also fetch synonyms — one extra upstream request per species.</span>
      </label>

      {error ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          {error}
        </div>
      ) : null}

      {result ? (
        <div className="rounded-lg border border-foundry-200 bg-foundry-50 p-3 text-sm text-foundry-800">
          <p className="font-semibold">Import {result.status}</p>
          <p className="mt-1">
            {formatNumber(result.species_created)} created ·{' '}
            {formatNumber(result.species_updated)} updated ·{' '}
            {formatNumber(result.species_skipped)} skipped ·{' '}
            {formatNumber(result.names_created)} names ·{' '}
            {formatNumber(result.synonyms_created)} synonyms
          </p>
          {result.errors?.length ? (
            <p className="mt-1 text-xs text-rose-700">
              {result.errors.length} error(s): {String(result.errors[0]).slice(0, 180)}
            </p>
          ) : null}
        </div>
      ) : null}

      <button type="button" className="btn-primary" disabled={busy} onClick={start}>
        {busy ? 'Importing — this runs synchronously' : 'Start import'}
      </button>
      <p className="text-xs text-neutral-500">
        Re-running is safe: species are matched on their backbone key and updated rather than
        duplicated. Imported records are marked <em>machine extracted</em>, never verified.
      </p>
    </div>
  )
}

export default function Species() {
  const { isAdmin } = useAuth()
  const [search, setSearch] = useState('')
  const [family, setFamily] = useState('')
  const [domain, setDomain] = useState('')
  const [verification, setVerification] = useState('')
  const [offset, setOffset] = useState(0)
  const [showImport, setShowImport] = useState(false)

  const stats = useApi(() => api.taxonomyStatistics(), [])
  const sourceRef = useApi(() => api.taxonomySources(), [])
  const imports = useApi(() => api.taxonomyImports({ limit: 10 }), [])
  const list = useApi(
    () =>
      api.species({
        limit: PAGE_SIZE,
        offset,
        ...(search && { search }),
        ...(family && { family }),
        ...(domain && { domain }),
        ...(verification && { verification_status: verification }),
      }),
    [search, family, domain, verification, offset],
  )

  function reloadAll() {
    stats.reload()
    imports.reload()
    list.reload()
  }

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-neutral-900">
            Species Catalogue
          </h1>
          <p className="mt-1 text-sm text-neutral-500">
            Imported from authoritative taxonomic datasets with their real licences. Counts below
            are actual rows, never a target figure.
          </p>
        </div>
        {isAdmin && sourceRef.data ? (
          <button
            type="button"
            className="btn-primary"
            onClick={() => setShowImport((v) => !v)}
          >
            {showImport ? 'Close importer' : 'Import species'}
          </button>
        ) : null}
      </header>

      {stats.loading ? (
        <LoadingState label="Loading catalogue statistics" />
      ) : stats.error ? (
        <ErrorState error={stats.error} onRetry={stats.reload} />
      ) : (
        <>
          <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {[
              ['Species', stats.data.species_total],
              ['Vernacular names', stats.data.vernacular_names_total],
              ['Synonyms', stats.data.synonyms_total],
              ['Imports run', stats.data.imports?.length ?? 0],
            ].map(([label, value]) => (
              <div key={label} className="card card-pad">
                <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
                  {label}
                </p>
                <p className="mt-1 text-2xl font-semibold tabular-nums text-neutral-900">
                  {formatNumber(value)}
                </p>
              </div>
            ))}
          </section>

          <section className="grid gap-4 lg:grid-cols-3">
            <div className="card">
              <div className="border-b border-neutral-200 px-5 py-3">
                <h2 className="text-sm font-semibold text-neutral-800">Verification status</h2>
                <p className="mt-0.5 text-xs text-neutral-500">
                  Imported is not verified. These are kept distinct on purpose.
                </p>
              </div>
              {Object.keys(stats.data.by_verification_status).length === 0 ? (
                <p className="px-5 py-6 text-sm text-neutral-500">No species imported yet.</p>
              ) : (
                <ul className="divide-y divide-neutral-100">
                  {Object.entries(stats.data.by_verification_status).map(([k, v]) => (
                    <li key={k} className="flex items-center justify-between px-5 py-2.5">
                      <VerificationBadge status={k} />
                      <span className="text-sm tabular-nums text-neutral-600">
                        {formatNumber(v)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="card">
              <div className="border-b border-neutral-200 px-5 py-3">
                <h2 className="text-sm font-semibold text-neutral-800">Kingdoms</h2>
              </div>
              {Object.keys(stats.data.by_kingdom).length === 0 ? (
                <p className="px-5 py-6 text-sm text-neutral-500">No data.</p>
              ) : (
                <ul className="divide-y divide-neutral-100">
                  {Object.entries(stats.data.by_kingdom).map(([k, v]) => (
                    <li
                      key={k}
                      className="flex items-center justify-between px-5 py-2.5 text-sm"
                    >
                      <span className="text-neutral-700">{k}</span>
                      <span className="tabular-nums text-neutral-600">{formatNumber(v)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="card">
              <div className="border-b border-neutral-200 px-5 py-3">
                <h2 className="text-sm font-semibold text-neutral-800">Names by language</h2>
              </div>
              {Object.keys(stats.data.vernacular_names_by_language || {}).length === 0 ? (
                <p className="px-5 py-6 text-sm text-neutral-500">
                  No vernacular names imported yet. Raise the per-family limit when importing to
                  collect them.
                </p>
              ) : (
                <ul className="divide-y divide-neutral-100">
                  {Object.entries(stats.data.vernacular_names_by_language).map(([k, v]) => (
                    <li
                      key={k}
                      className="flex items-center justify-between px-5 py-2.5 text-sm"
                    >
                      <span className="font-mono text-xs text-neutral-700">{k}</span>
                      <span className="tabular-nums text-neutral-600">{formatNumber(v)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        </>
      )}

      {showImport && sourceRef.data ? (
        <section className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">
              Import from {sourceRef.data.authority.toUpperCase()}
            </h2>
          </div>
          <ImportPanel sourceRef={sourceRef.data} onDone={reloadAll} />
        </section>
      ) : null}

      {imports.data?.length ? (
        <section className="card overflow-hidden">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Import history</h2>
            <p className="mt-0.5 text-xs text-neutral-500">
              One row per run, with the dataset, licence and the real counters.
            </p>
          </div>
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-neutral-200">
              <thead className="bg-neutral-50">
                <tr>
                  <th className="th">Authority</th>
                  <th className="th">Dataset</th>
                  <th className="th">Licence</th>
                  <th className="th">Status</th>
                  <th className="th text-right">Created</th>
                  <th className="th text-right">Updated</th>
                  <th className="th text-right">Names</th>
                  <th className="th text-right">Errors</th>
                  <th className="th">Started</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {imports.data.map((row) => (
                  <tr key={row.id}>
                    <td className="td text-xs font-medium">{row.authority}</td>
                    <td className="td text-xs">
                      {row.dataset_title || '--'}
                      {row.dataset_version ? (
                        <p className="text-neutral-500">v{row.dataset_version}</p>
                      ) : null}
                    </td>
                    <td className="td text-xs">{row.licence || 'unknown'}</td>
                    <td className="td">
                      <span
                        className={`chip ${
                          row.status === 'completed'
                            ? 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200'
                            : row.status === 'failed'
                              ? 'bg-rose-50 text-rose-700 ring-1 ring-rose-200'
                              : 'bg-amber-50 text-amber-800 ring-1 ring-amber-200'
                        }`}
                      >
                        {row.status}
                      </span>
                    </td>
                    <td className="td text-right tabular-nums">
                      {formatNumber(row.species_created)}
                    </td>
                    <td className="td text-right tabular-nums">
                      {formatNumber(row.species_updated)}
                    </td>
                    <td className="td text-right tabular-nums">
                      {formatNumber(row.names_created)}
                    </td>
                    <td className="td text-right tabular-nums">
                      {formatNumber(row.error_count)}
                    </td>
                    <td className="td whitespace-nowrap text-xs text-neutral-500">
                      {formatDateTime(row.started_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      <div className="card card-pad flex flex-wrap items-end gap-4">
        <div className="min-w-[220px] flex-1">
          <label className="label" htmlFor="sp-search">
            Search
          </label>
          <input
            id="sp-search"
            className="input"
            placeholder="Scientific, Tamil, English or synonym"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setOffset(0)
            }}
          />
        </div>
        <div>
          <label className="label" htmlFor="sp-family">
            Family
          </label>
          <select
            id="sp-family"
            className="input"
            value={family}
            onChange={(e) => {
              setFamily(e.target.value)
              setOffset(0)
            }}
          >
            <option value="">All</option>
            {Object.keys(stats.data?.by_family || {}).map((f) => (
              <option key={f} value={f}>
                {f} ({stats.data.by_family[f]})
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="sp-domain">
            Domain
          </label>
          <select
            id="sp-domain"
            className="input"
            value={domain}
            onChange={(e) => {
              setDomain(e.target.value)
              setOffset(0)
            }}
          >
            {['', 'crop', 'cereal', 'millet', 'pulse', 'fruit', 'vegetable', 'spice', 'medicinal', 'tree', 'pest', 'pathogen', 'livestock', 'aquatic'].map(
              (d) => (
                <option key={d} value={d}>
                  {d ? humanise(d) : 'All'}
                </option>
              ),
            )}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="sp-verif">
            Verification
          </label>
          <select
            id="sp-verif"
            className="input"
            value={verification}
            onChange={(e) => {
              setVerification(e.target.value)
              setOffset(0)
            }}
          >
            {['', 'unverified', 'machine_extracted', 'human_reviewed', 'expert_verified', 'disputed'].map(
              (v) => (
                <option key={v} value={v}>
                  {v ? humanise(v) : 'All'}
                </option>
              ),
            )}
          </select>
        </div>
      </div>

      <div className="card overflow-hidden">
        {list.loading ? (
          <LoadingState label="Loading species" />
        ) : list.error ? (
          <ErrorState error={list.error} onRetry={list.reload} />
        ) : list.data.items.length === 0 ? (
          <EmptyState
            title={
              search || family || domain || verification
                ? 'No species match'
                : 'The catalogue is empty'
            }
            description={
              search || family || domain || verification
                ? 'Try clearing the filters.'
                : 'Run an import from a licensed taxonomic dataset to populate the catalogue. Species are never fabricated to hit a target count.'
            }
          />
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-neutral-200">
                <thead className="bg-neutral-50">
                  <tr>
                    <th className="th">Scientific name</th>
                    <th className="th">Family</th>
                    <th className="th">Rank</th>
                    <th className="th">Domains</th>
                    <th className="th text-right">Names</th>
                    <th className="th text-right">Synonyms</th>
                    <th className="th">Verification</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {list.data.items.map((s) => (
                    <tr key={s.id} className="hover:bg-neutral-50">
                      <td className="td">
                        <p className="font-medium italic text-neutral-800">
                          {s.scientific_name}
                        </p>
                        {s.external_ids?.gbif ? (
                          <p className="font-mono text-xs text-neutral-500">
                            gbif:{s.external_ids.gbif}
                          </p>
                        ) : null}
                      </td>
                      <td className="td text-xs">{s.family || '--'}</td>
                      <td className="td text-xs">{s.rank || '--'}</td>
                      <td className="td text-xs">{(s.domains || []).join(', ') || '--'}</td>
                      <td className="td text-right tabular-nums">{s.name_count}</td>
                      <td className="td text-right tabular-nums">{s.synonym_count}</td>
                      <td className="td">
                        <VerificationBadge status={s.verification_status} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="flex items-center justify-between border-t border-neutral-200 px-5 py-3 text-sm text-neutral-600">
              <span>
                {offset + 1}–{Math.min(offset + PAGE_SIZE, list.data.total)} of{' '}
                {formatNumber(list.data.total)}
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                >
                  Previous
                </button>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={offset + PAGE_SIZE >= list.data.total}
                  onClick={() => setOffset(offset + PAGE_SIZE)}
                >
                  Next
                </button>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
