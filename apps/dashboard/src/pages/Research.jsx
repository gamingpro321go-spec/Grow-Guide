import { useState } from 'react'
import { api } from '../lib/api.js'
import { formatDateTime, formatNumber, humanise, useApi } from '../lib/useApi.js'
import { AsyncPanel, EmptyState, ErrorState, SuccessBanner } from '../components/States.jsx'

// The distinction this screen has to keep visible: a research finding is not
// an extension recommendation. The evidence class is shown on every row and a
// claim backed only by primary research is labelled as a finding, because
// presenting a single trial as settled guidance is the most consequential
// mistake this platform could make.

const EVIDENCE_TONES = {
  peer_reviewed: 'bg-sky-50 text-sky-800 ring-1 ring-sky-200',
  experimental_research: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  government_extension: 'bg-foundry-50 text-foundry-800 ring-1 ring-foundry-200',
  university_extension: 'bg-foundry-50 text-foundry-800 ring-1 ring-foundry-200',
  industry: 'bg-amber-50 text-amber-800 ring-1 ring-amber-200',
  traditional_practice: 'bg-neutral-100 text-neutral-700',
  unsourced: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
}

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
          tone === 'warn' && value > 0 ? 'text-rose-700' : 'text-neutral-900'
        }`}
      >
        {formatNumber(value)}
      </p>
      {hint ? <p className="mt-1 text-xs text-neutral-500">{hint}</p> : null}
    </div>
  )
}

function DoiChecker() {
  const [value, setValue] = useState('')
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)

  async function check(event) {
    event.preventDefault()
    setBusy(true)
    try {
      setResult(await api.validateDoi(value.trim()))
    } catch (err) {
      setResult({ valid: false, reason: err.message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="card" onSubmit={check}>
      <div className="border-b border-neutral-200 px-5 py-3">
        <h2 className="text-sm font-semibold text-neutral-800">Check a DOI</h2>
        <p className="mt-0.5 text-xs text-neutral-500">
          Canonicalises an identifier without storing it. Offline: this says whether the DOI is
          well formed, not whether the paper exists.
        </p>
      </div>
      <div className="flex gap-2 p-5">
        <input
          className="input font-mono text-xs"
          placeholder="https://doi.org/10.1016/j.fcr.2020.107890"
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
        <button type="submit" className="btn-primary" disabled={busy || !value.trim()}>
          Check
        </button>
      </div>
      {result ? (
        <div
          className={`border-t px-5 py-3 text-sm ${
            result.valid
              ? 'border-foundry-200 bg-foundry-50 text-foundry-900'
              : 'border-rose-200 bg-rose-50 text-rose-800'
          }`}
        >
          {result.valid ? (
            <>
              <p>
                Canonical form: <span className="font-mono">{result.doi}</span>
              </p>
              <p className="mt-0.5 text-xs">
                Matching key: <span className="font-mono">{result.normalised}</span>
              </p>
              <a
                href={result.url}
                target="_blank"
                rel="noreferrer"
                className="mt-1 inline-block text-xs underline"
              >
                {result.url}
              </a>
              <p className="mt-1 text-xs opacity-80">{result.reason}</p>
            </>
          ) : (
            <p>{result.reason}</p>
          )}
        </div>
      ) : null}
    </form>
  )
}

function StudyForm({ onDone }) {
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState({
    title: '',
    doi: '',
    authors: '',
    institution: '',
    journal: '',
    publication_date: '',
    findings: '',
    limitations: '',
    sample_size: '',
    study_region: '',
    evidence_class: 'experimental_research',
  })
  const [peerReviewed, setPeerReviewed] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  function set(field, value) {
    setForm((current) => ({ ...current, [field]: value }))
  }

  async function submit(event) {
    event.preventDefault()
    setError(null)
    setBusy(true)
    try {
      const created = await api.createStudy({
        title: form.title.trim(),
        ...(form.doi.trim() ? { doi: form.doi.trim() } : {}),
        authors: form.authors
          .split(',')
          .map((a) => a.trim())
          .filter(Boolean),
        ...(form.institution.trim() ? { institution: form.institution.trim() } : {}),
        ...(form.journal.trim() ? { journal: form.journal.trim() } : {}),
        ...(form.publication_date ? { publication_date: form.publication_date } : {}),
        ...(form.findings.trim() ? { findings: form.findings.trim() } : {}),
        ...(form.limitations.trim() ? { limitations: form.limitations.trim() } : {}),
        ...(form.sample_size.trim() ? { sample_size: form.sample_size.trim() } : {}),
        ...(form.study_region.trim() ? { study_region: form.study_region.trim() } : {}),
        evidence_class: form.evidence_class,
        ...(peerReviewed ? { peer_reviewed: peerReviewed === 'yes' } : {}),
      })
      setOpen(false)
      onDone?.(created.id)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  if (!open) {
    return (
      <button type="button" className="btn-secondary" onClick={() => setOpen(true)}>
        Record a study
      </button>
    )
  }

  return (
    <form className="card w-full" onSubmit={submit}>
      <div className="border-b border-neutral-200 px-5 py-3">
        <h3 className="text-sm font-semibold text-neutral-800">Record a study</h3>
        <p className="mt-0.5 text-xs text-neutral-500">
          A DOI that already exists returns the existing record rather than creating a second
          one. Studies without a DOI are matched on their normalised title.
        </p>
      </div>
      <div className="grid gap-4 p-5 md:grid-cols-2">
        <div className="md:col-span-2">
          <label className="label" htmlFor="st-title">
            Title
          </label>
          <input
            id="st-title"
            className="input"
            value={form.title}
            onChange={(event) => set('title', event.target.value)}
            required
            minLength={3}
          />
        </div>
        <div>
          <label className="label" htmlFor="st-doi">
            DOI
          </label>
          <input
            id="st-doi"
            className="input font-mono text-xs"
            placeholder="10.1016/j.fcr.2020.107890"
            value={form.doi}
            onChange={(event) => set('doi', event.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="st-class">
            Evidence class
          </label>
          <select
            id="st-class"
            className="input"
            value={form.evidence_class}
            onChange={(event) => set('evidence_class', event.target.value)}
          >
            {[
              'experimental_research',
              'peer_reviewed',
              'government_extension',
              'university_extension',
              'industry',
              'traditional_practice',
              'unsourced',
            ].map((value) => (
              <option key={value} value={value}>
                {humanise(value)}
              </option>
            ))}
          </select>
          <p className="mt-1 text-xs text-neutral-500">
            This platform's own assessment of how far the study may be relied on. It is never
            upgraded automatically.
          </p>
        </div>
        <div>
          <label className="label" htmlFor="st-authors">
            Authors (comma separated)
          </label>
          <input
            id="st-authors"
            className="input"
            value={form.authors}
            onChange={(event) => set('authors', event.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="st-journal">
            Journal
          </label>
          <input
            id="st-journal"
            className="input"
            value={form.journal}
            onChange={(event) => set('journal', event.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="st-institution">
            Institution
          </label>
          <input
            id="st-institution"
            className="input"
            value={form.institution}
            onChange={(event) => set('institution', event.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="st-date">
            Publication date
          </label>
          <input
            id="st-date"
            type="date"
            className="input"
            value={form.publication_date}
            onChange={(event) => set('publication_date', event.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="st-sample">
            Sample size, as the paper states it
          </label>
          <input
            id="st-sample"
            className="input"
            placeholder="3 seasons, 4 replicates"
            value={form.sample_size}
            onChange={(event) => set('sample_size', event.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="st-region">
            Study region
          </label>
          <input
            id="st-region"
            className="input"
            value={form.study_region}
            onChange={(event) => set('study_region', event.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="st-peer">
            Peer reviewed
          </label>
          <select
            id="st-peer"
            className="input"
            value={peerReviewed}
            onChange={(event) => setPeerReviewed(event.target.value)}
          >
            <option value="">Not recorded</option>
            <option value="yes">Yes</option>
            <option value="no">No</option>
          </select>
          <p className="mt-1 text-xs text-neutral-500">
            A fact about the paper, recorded separately from the evidence class. Blank means
            unrecorded, which is not the same as "no".
          </p>
        </div>
        <div className="md:col-span-2">
          <label className="label" htmlFor="st-findings">
            Findings
          </label>
          <textarea
            id="st-findings"
            className="input"
            rows={2}
            value={form.findings}
            onChange={(event) => set('findings', event.target.value)}
          />
        </div>
        <div className="md:col-span-2">
          <label className="label" htmlFor="st-limits">
            Limitations, as the paper states them
          </label>
          <textarea
            id="st-limits"
            className="input"
            rows={2}
            value={form.limitations}
            onChange={(event) => set('limitations', event.target.value)}
          />
          <p className="mt-1 text-xs text-neutral-500">
            Recorded verbatim. A result stripped of its stated limitations is how a trial turns
            into bad advice.
          </p>
        </div>
      </div>
      {error ? (
        <p className="mx-5 mb-4 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>
      ) : null}
      <div className="flex gap-2 border-t border-neutral-200 px-5 py-3">
        <button type="submit" className="btn-primary" disabled={busy}>
          {busy ? 'Saving…' : 'Record study'}
        </button>
        <button type="button" className="btn-secondary" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </div>
    </form>
  )
}

function StudyDetail({ studyId, onChanged }) {
  const study = useApi(() => api.researchStudy(studyId), [studyId])
  const duplicates = useApi(() => api.researchDuplicates(studyId), [studyId])
  const [notice, setNotice] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  async function act(fn, message) {
    setError(null)
    setNotice(null)
    setBusy(true)
    try {
      await fn()
      setNotice(message)
      study.reload()
      duplicates.reload()
      onChanged?.()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function retract() {
    const notes = window.prompt(
      'Where was the retraction published? The study is kept, and every claim citing it is returned for re-review.',
    )
    if (!notes || notes.trim().length < 3) return
    await act(async () => {
      const result = await api.retractStudy(studyId, { retracted: true, notes: notes.trim() })
      setNotice(
        `Retraction recorded. ${result.affected_claims} claim(s) cite this study and need re-review.`,
      )
    }, 'Retraction recorded.')
  }

  if (study.loading) return <AsyncPanel loading data={null} />
  if (study.error) return <ErrorState error={study.error} onRetry={study.reload} />
  if (!study.data) return null

  const s = study.data

  return (
    <div className="space-y-5">
      <div className="card">
        <div className="border-b border-neutral-200 px-5 py-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <h2 className="text-base font-semibold text-neutral-900">{s.title}</h2>
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                <span
                  className={`chip ${
                    EVIDENCE_TONES[s.evidence_class] || 'bg-neutral-100 text-neutral-600'
                  }`}
                >
                  {humanise(s.evidence_class)}
                </span>
                <span
                  className={`chip ${
                    VERIFICATION_TONES[s.verification_status] ||
                    'bg-neutral-100 text-neutral-600'
                  }`}
                >
                  {humanise(s.verification_status)}
                </span>
                {s.peer_reviewed === true ? (
                  <span className="chip bg-sky-50 text-sky-700 ring-1 ring-sky-200">
                    Peer reviewed
                  </span>
                ) : null}
                {s.is_retracted ? (
                  <span className="chip bg-rose-600 text-white">Retracted</span>
                ) : null}
              </div>
            </div>
            <div className="flex shrink-0 gap-2">
              <button
                type="button"
                className="btn-secondary"
                disabled={busy}
                onClick={() =>
                  act(
                    () => api.reviewStudy(s.id, { verified: true }),
                    'Recorded as human-reviewed.',
                  )
                }
              >
                Mark reviewed
              </button>
              {!s.is_retracted ? (
                <button type="button" className="btn-secondary" disabled={busy} onClick={retract}>
                  Record retraction
                </button>
              ) : null}
            </div>
          </div>
        </div>

        {s.is_retracted ? (
          <div className="border-b border-rose-200 bg-rose-50 px-5 py-3 text-sm text-rose-800">
            <p className="font-semibold">This study is retracted.</p>
            <p className="mt-1">{s.retraction_notes}</p>
            <p className="mt-1 text-xs">
              The record is kept deliberately. Deleting it would leave every claim that cited it
              still looking supported.
            </p>
          </div>
        ) : null}

        <dl className="grid gap-x-6 gap-y-3 px-5 py-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <dt className="text-xs uppercase tracking-wide text-neutral-500">DOI</dt>
            <dd className="font-mono text-xs text-neutral-800">
              {s.doi ? (
                <a
                  href={`https://doi.org/${s.doi}`}
                  target="_blank"
                  rel="noreferrer"
                  className="underline"
                >
                  {s.doi}
                </a>
              ) : (
                'None recorded'
              )}
            </dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-neutral-500">Journal</dt>
            <dd className="text-neutral-800">{s.journal || '--'}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-neutral-500">Published</dt>
            <dd className="text-neutral-800">{s.publication_date || '--'}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-neutral-500">Cited by</dt>
            <dd className="tabular-nums text-neutral-800">
              {formatNumber(s.citing_claims)} claim{s.citing_claims === 1 ? '' : 's'}
            </dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-neutral-500">Institution</dt>
            <dd className="text-neutral-800">{s.institution || '--'}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-neutral-500">Region</dt>
            <dd className="text-neutral-800">{s.study_region || '--'}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-neutral-500">Sample</dt>
            <dd className="text-neutral-800">{s.sample_size || '--'}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-neutral-500">Reviewed</dt>
            <dd className="text-neutral-800">{formatDateTime(s.reviewed_at)}</dd>
          </div>
        </dl>

        {s.authors?.length ? (
          <p className="border-t border-neutral-200 px-5 py-2 text-xs text-neutral-600">
            {s.authors.join(', ')}
          </p>
        ) : null}

        {s.findings ? (
          <div className="border-t border-neutral-200 px-5 py-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
              Findings
            </p>
            <p className="mt-1 text-sm text-neutral-700">{s.findings}</p>
          </div>
        ) : null}

        {s.limitations ? (
          <div className="border-t border-amber-200 bg-amber-50 px-5 py-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-amber-800">
              Limitations stated by the paper
            </p>
            <p className="mt-1 text-sm text-amber-900">{s.limitations}</p>
          </div>
        ) : null}
      </div>

      {notice ? <SuccessBanner title={notice} /> : null}
      {error ? <ErrorState error={{ message: error }} /> : null}

      <div className="card">
        <div className="border-b border-neutral-200 px-5 py-3">
          <h3 className="text-sm font-semibold text-neutral-800">Possible duplicates</h3>
          <p className="mt-0.5 text-xs text-neutral-500">
            Proposed, never merged. A shared title with a different DOI is often a preprint and
            its published version, which must not be collapsed — one has been peer reviewed and
            the other has not.
          </p>
        </div>
        <AsyncPanel
          loading={duplicates.loading}
          error={duplicates.error}
          data={duplicates.data}
          isEmpty={(duplicates.data?.items?.length ?? 0) === 0}
          onRetry={duplicates.reload}
          empty={<EmptyState title="No duplicate candidates" />}
        >
          <ul className="divide-y divide-neutral-100">
            {duplicates.data?.items?.map((match) => (
              <li key={match.study_id} className="px-5 py-3">
                <p className="text-sm text-neutral-800">{match.title}</p>
                <p className="mt-1 text-xs text-neutral-500">{match.reason}</p>
                <button
                  type="button"
                  className="mt-2 text-xs text-foundry-700 underline"
                  disabled={busy}
                  onClick={() =>
                    act(
                      () =>
                        api.mergeStudy(s.id, {
                          merge_study_id: match.study_id,
                          reason: `Confirmed duplicate (${match.basis} match).`,
                        }),
                      'Merged. The other record is kept with a pointer to this one.',
                    )
                  }
                >
                  Merge into this study
                </button>
              </li>
            ))}
          </ul>
        </AsyncPanel>
      </div>
    </div>
  )
}

export default function Research() {
  const [search, setSearch] = useState('')
  const [evidenceClass, setEvidenceClass] = useState('')
  const [retracted, setRetracted] = useState('')
  const [selectedId, setSelectedId] = useState(null)

  const stats = useApi(() => api.researchStatistics(), [])
  const studies = useApi(
    () =>
      api.researchStudies({
        ...(search.trim() ? { search: search.trim() } : {}),
        ...(evidenceClass ? { evidence_class: evidenceClass } : {}),
        ...(retracted ? { retracted: retracted === 'yes' } : {}),
        limit: 100,
      }),
    [search, evidenceClass, retracted],
  )

  function refresh() {
    stats.reload()
    studies.reload()
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-neutral-900">Research</h1>
          <p className="mt-1 max-w-3xl text-sm text-neutral-600">
            The study library. Research findings are kept structurally separate from extension
            recommendations: a single trial is evidence, a package of practices is guidance, and
            a claim backed only by primary research is reported as a finding.
          </p>
        </div>
        <StudyForm
          onDone={(id) => {
            refresh()
            if (id) setSelectedId(id)
          }}
        />
      </header>

      <AsyncPanel
        loading={stats.loading}
        error={stats.error}
        data={stats.data}
        onRetry={stats.reload}
      >
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
          <Stat label="Studies" value={stats.data?.total} />
          <Stat
            label="With a DOI"
            value={stats.data?.with_doi}
            hint={`${formatNumber(stats.data?.without_doi)} grey literature`}
          />
          <Stat
            label="Cited by claims"
            value={stats.data?.cited_by_claims}
            hint={`${formatNumber(stats.data?.uncited)} not yet cited`}
          />
          <Stat label="Awaiting review" value={stats.data?.awaiting_review} />
          <Stat
            label="Retracted"
            value={stats.data?.retracted}
            hint="Kept, so citing claims can be re-reviewed"
            tone="warn"
          />
        </div>
      </AsyncPanel>

      {stats.data?.retracted > 0 ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
          <strong>{formatNumber(stats.data.retracted)}</strong> study/studies are retracted. Any
          claim citing one must be re-reviewed before it is relied on — a retraction does not
          remove the claim, it removes its support.
        </div>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-[24rem,1fr]">
        <div className="space-y-5 self-start">
          <div className="card card-pad space-y-3">
            <div>
              <label className="label" htmlFor="rs-search">
                Search
              </label>
              <input
                id="rs-search"
                className="input"
                placeholder="Title, journal, institution, DOI or findings"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </div>
            <div>
              <label className="label" htmlFor="rs-class">
                Evidence class
              </label>
              <select
                id="rs-class"
                className="input"
                value={evidenceClass}
                onChange={(event) => setEvidenceClass(event.target.value)}
              >
                <option value="">All classes</option>
                {Object.keys(EVIDENCE_TONES).map((value) => (
                  <option key={value} value={value}>
                    {humanise(value)}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="label" htmlFor="rs-retracted">
                Retraction
              </label>
              <select
                id="rs-retracted"
                className="input"
                value={retracted}
                onChange={(event) => setRetracted(event.target.value)}
              >
                <option value="">Any</option>
                <option value="no">Not retracted</option>
                <option value="yes">Retracted only</option>
              </select>
            </div>
          </div>

          <div className="card">
            <AsyncPanel
              loading={studies.loading}
              error={studies.error}
              data={studies.data}
              isEmpty={(studies.data?.items?.length ?? 0) === 0}
              onRetry={studies.reload}
              empty={
                <EmptyState
                  title={search || evidenceClass || retracted ? 'No matches' : 'No studies yet'}
                  description={
                    search || evidenceClass || retracted
                      ? 'No study matches these filters.'
                      : 'Record a study, or let document extraction surface the DOIs cited in a collected document.'
                  }
                />
              }
            >
              <>
                <p className="px-5 pt-3 text-xs text-neutral-500">
                  {formatNumber(studies.data?.total)} stud
                  {studies.data?.total === 1 ? 'y' : 'ies'}
                </p>
                <ul className="divide-y divide-neutral-100">
                  {studies.data?.items?.map((study) => (
                    <li key={study.id} className="px-5 py-3">
                      <button
                        type="button"
                        className="w-full text-left"
                        onClick={() => setSelectedId(study.id)}
                      >
                        <span
                          className={`block text-sm ${
                            study.id === selectedId
                              ? 'font-semibold text-foundry-800'
                              : 'text-neutral-800'
                          }`}
                        >
                          {study.title}
                        </span>
                        <span className="mt-1 flex flex-wrap items-center gap-1.5">
                          <span
                            className={`chip ${
                              EVIDENCE_TONES[study.evidence_class] ||
                              'bg-neutral-100 text-neutral-600'
                            }`}
                          >
                            {humanise(study.evidence_class)}
                          </span>
                          {study.is_retracted ? (
                            <span className="chip bg-rose-600 text-white">Retracted</span>
                          ) : null}
                          <span className="text-xs text-neutral-500">
                            {formatNumber(study.citing_claims)} citation
                            {study.citing_claims === 1 ? '' : 's'}
                          </span>
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </>
            </AsyncPanel>
          </div>

          <DoiChecker />
        </div>

        <div className="min-w-0">
          {selectedId ? (
            <StudyDetail studyId={selectedId} onChanged={refresh} />
          ) : (
            <div className="card">
              <EmptyState
                title="Select a study"
                description="Choose a study to see its findings, its stated limitations, how many claims cite it and any possible duplicates."
              />
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
