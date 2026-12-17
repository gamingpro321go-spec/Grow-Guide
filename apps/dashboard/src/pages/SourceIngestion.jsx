import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../lib/api.js'
import { useAuth } from '../lib/auth.jsx'
import { formatNumber, humanise, useApi } from '../lib/useApi.js'
import { ErrorState, LoadingState, PermissionBadge } from '../components/States.jsx'

const OUTCOME_TONES = {
  accepted: 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200',
  already_known: 'bg-neutral-100 text-neutral-600',
  out_of_scope: 'bg-amber-50 text-amber-800 ring-1 ring-amber-200',
  external: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  duplicate: 'bg-neutral-100 text-neutral-600',
  invalid: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
}

const EXAMPLE = `https://example.ac.in/agriculture/paddy.html
https://example.ac.in/horticulture/banana.html
/soils/testing.html`

function UrlSubmitPanel({ sourceId, onDone }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [result, setResult] = useState(null)

  const lineCount = text.split('\n').filter((l) => l.trim() && !l.trim().startsWith('#')).length

  async function submit() {
    setError(null)
    setResult(null)
    setBusy(true)
    try {
      const body = await api.submitUrls(sourceId, { text })
      setResult(body)
      onDone()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleFile(event) {
    const file = event.target.files?.[0]
    if (!file) return
    const content = await file.text()
    setText(content)
    event.target.value = ''
  }

  return (
    <div className="space-y-4 p-5">
      <div className="rounded-lg bg-neutral-50 p-3 text-xs text-neutral-600">
        Paste one URL per line, or a CSV with a <code className="font-mono">url</code> column.
        Submitting records that these URLs exist — <strong>nothing is fetched</strong>, so this
        is safe to do before any permission has been granted.
      </div>

      <div>
        <div className="mb-1.5 flex items-center justify-between">
          <label className="label mb-0" htmlFor="url-text">
            URLs ({lineCount})
          </label>
          <label className="cursor-pointer text-xs font-medium text-foundry-700 hover:underline">
            Upload .txt or .csv
            <input
              type="file"
              accept=".txt,.csv,text/plain,text/csv"
              className="hidden"
              onChange={handleFile}
            />
          </label>
        </div>
        <textarea
          id="url-text"
          rows="10"
          className="input font-mono text-xs"
          placeholder={EXAMPLE}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </div>

      {error ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          {error}
        </div>
      ) : null}

      <div className="flex gap-3">
        <button
          type="button"
          className="btn-primary"
          disabled={busy || lineCount === 0}
          onClick={submit}
        >
          {busy ? 'Submitting' : `Submit ${lineCount} URL${lineCount === 1 ? '' : 's'}`}
        </button>
        {text ? (
          <button type="button" className="btn-secondary" onClick={() => setText('')}>
            Clear
          </button>
        ) : null}
      </div>

      {result ? (
        <div className="space-y-3">
          <div className="grid gap-2 sm:grid-cols-3 xl:grid-cols-6">
            {[
              ['Accepted', result.accepted],
              ['Already known', result.already_known],
              ['Out of scope', result.out_of_scope],
              ['External', result.external],
              ['Duplicates', result.duplicate_in_batch],
              ['Invalid', result.invalid],
            ].map(([label, value]) => (
              <div key={label} className="rounded-lg border border-neutral-200 p-2.5">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-neutral-500">
                  {label}
                </p>
                <p className="mt-0.5 text-lg font-semibold tabular-nums text-neutral-900">
                  {formatNumber(value)}
                </p>
              </div>
            ))}
          </div>

          {result.notes?.length ? (
            <ul className="space-y-1 text-xs text-neutral-600">
              {result.notes.map((n) => (
                <li key={n} className="flex gap-2">
                  <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-neutral-400" />
                  <span>{n}</span>
                </li>
              ))}
            </ul>
          ) : null}

          <div className="max-h-80 overflow-auto rounded-lg border border-neutral-200">
            <table className="min-w-full divide-y divide-neutral-200">
              <thead className="sticky top-0 bg-neutral-50">
                <tr>
                  <th className="th">Submitted</th>
                  <th className="th">Outcome</th>
                  <th className="th">Reason</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {result.verdicts.map((v, i) => (
                  <tr key={`${v.submitted}-${i}`}>
                    <td className="td max-w-sm break-all font-mono text-xs">{v.submitted}</td>
                    <td className="td">
                      <span
                        className={`chip ${OUTCOME_TONES[v.outcome] || 'bg-neutral-100 text-neutral-600'}`}
                      >
                        {humanise(v.outcome)}
                      </span>
                    </td>
                    <td className="td max-w-md text-xs text-neutral-600">{v.reason || '--'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </div>
  )
}

function Stat({ label, value, tone }) {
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
    </div>
  )
}

export default function SourceIngestion() {
  const { sourceId } = useParams()
  const { isAdmin } = useAuth()
  const [registerBusy, setRegisterBusy] = useState(false)
  const [registerResult, setRegisterResult] = useState(null)
  const [registerError, setRegisterError] = useState(null)

  const source = useApi(() => api.source(sourceId), [sourceId])
  const preview = useApi(() => api.ingestionPreview(sourceId), [sourceId])

  function reloadAll() {
    source.reload()
    preview.reload()
  }

  async function registerDocuments() {
    setRegisterError(null)
    setRegisterResult(null)
    setRegisterBusy(true)
    try {
      const body = await api.registerDocuments(sourceId)
      setRegisterResult(body)
      reloadAll()
    } catch (err) {
      setRegisterError(err.message)
    } finally {
      setRegisterBusy(false)
    }
  }

  if (source.loading || preview.loading) return <LoadingState label="Loading ingestion state" />
  if (source.error) return <ErrorState error={source.error} onRetry={source.reload} />
  if (preview.error) return <ErrorState error={preview.error} onRetry={preview.reload} />

  const p = preview.data

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs text-neutral-500">
            <Link to="/sources" className="hover:underline">
              Data Sources
            </Link>{' '}
            /{' '}
            <Link to={`/sources/${sourceId}`} className="hover:underline">
              {p.source_name}
            </Link>{' '}
            / ingestion
          </p>
          <h1 className="mt-1 text-lg font-semibold tracking-tight text-neutral-900">
            Source ingestion
          </h1>
          <p className="mt-1 text-sm text-neutral-500">
            Submit URLs, see exactly what would be collected, and start processing once
            permission allows.
          </p>
        </div>
        <PermissionBadge status={p.permission_status} />
      </header>

      <section className="grid gap-3 sm:grid-cols-3 xl:grid-cols-6">
        <Stat label="URLs known" value={p.urls_total} />
        <Stat label="Internal" value={p.urls_internal} />
        <Stat label="External" value={p.urls_external} />
        <Stat label="Documents" value={p.documents_registered} />
        <Stat label="Ready to process" value={p.ready_to_process} />
        <Stat label="Awaiting review" value={p.awaiting_review} tone="warn" />
      </section>

      <section className="card">
        <div className="border-b border-neutral-200 px-5 py-3">
          <h2 className="text-sm font-semibold text-neutral-800">What happens next</h2>
        </div>
        <ul className="space-y-2 p-5 text-sm text-neutral-700">
          {p.next_actions.length === 0 ? (
            <li className="text-neutral-500">Nothing outstanding for this source.</li>
          ) : (
            p.next_actions.map((a) => (
              <li key={a} className="flex gap-2">
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-foundry-500" />
                <span>{a}</span>
              </li>
            ))
          )}
        </ul>
      </section>

      <section className="grid gap-4 lg:grid-cols-2">
        <div className="card">
          <div className="flex items-center justify-between border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Collection permission</h2>
            <div className="flex gap-2">
              <span
                className={`chip ${
                  p.can_discover
                    ? 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200'
                    : 'bg-amber-50 text-amber-800 ring-1 ring-amber-200'
                }`}
              >
                discover {p.can_discover ? '✓' : '✗'}
              </span>
              <span
                className={`chip ${
                  p.can_fetch
                    ? 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200'
                    : 'bg-amber-50 text-amber-800 ring-1 ring-amber-200'
                }`}
              >
                fetch {p.can_fetch ? '✓' : '✗'}
              </span>
            </div>
          </div>
          <ul className="space-y-2 p-5 text-xs text-neutral-600">
            {p.permission_blockers.map((b) => (
              <li key={b} className="flex gap-2">
                <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-amber-500" />
                <span>{b}</span>
              </li>
            ))}
          </ul>
          <div className="border-t border-neutral-200 px-5 py-3">
            <Link to={`/sources/${sourceId}`} className="btn-secondary">
              Record a permission
            </Link>
          </div>
        </div>

        <div className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Document formats found</h2>
            <p className="mt-0.5 text-xs text-neutral-500">
              Inferred from the URL and any content-type seen during discovery.
            </p>
          </div>
          {p.formats.length === 0 ? (
            <p className="px-5 py-6 text-sm text-neutral-500">
              No URLs recorded yet, so no formats to report.
            </p>
          ) : (
            <ul className="divide-y divide-neutral-100">
              {p.formats.map((f) => (
                <li key={f.media_type} className="px-5 py-2.5">
                  <div className="flex items-center justify-between gap-3">
                    <span className="font-mono text-xs text-neutral-700">{f.media_type}</span>
                    <div className="flex shrink-0 items-center gap-2">
                      {f.may_need_ocr ? (
                        <span className="chip bg-amber-50 text-amber-800 ring-1 ring-amber-200">
                          may need OCR
                        </span>
                      ) : null}
                      <span
                        className={`chip ${
                          f.supported
                            ? 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200'
                            : 'bg-rose-50 text-rose-700 ring-1 ring-rose-200'
                        }`}
                      >
                        {f.supported ? 'supported' : 'unsupported'}
                      </span>
                      <span className="w-10 text-right text-sm tabular-nums text-neutral-600">
                        {f.count}
                      </span>
                    </div>
                  </div>
                  {f.note ? (
                    <p className="mt-1 text-xs text-neutral-500">{f.note}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
          <div className="border-t border-neutral-200 px-5 py-3 text-xs text-neutral-600">
            OCR on this host:{' '}
            <strong className={p.ocr_available ? 'text-foundry-700' : 'text-amber-700'}>
              {p.ocr_available ? 'available' : 'not available'}
            </strong>
            {p.ocr_detail ? ` — ${p.ocr_detail}` : null}
          </div>
        </div>
      </section>

      {isAdmin ? (
        <section className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Submit URLs</h2>
          </div>
          <UrlSubmitPanel sourceId={sourceId} onDone={reloadAll} />
        </section>
      ) : null}

      {isAdmin ? (
        <section className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Register documents</h2>
            <p className="mt-0.5 text-xs text-neutral-500">
              Creates a document row for every known URL. Retrieves nothing.
            </p>
          </div>
          <div className="space-y-3 p-5">
            {registerError ? (
              <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
                {registerError}
              </div>
            ) : null}
            {registerResult ? (
              <div className="rounded-lg border border-foundry-200 bg-foundry-50 p-3 text-sm text-foundry-800">
                <p>
                  {formatNumber(registerResult.registered)} registered ·{' '}
                  {formatNumber(registerResult.already_present)} already present ·{' '}
                  {formatNumber(registerResult.blocked_by_permission)} blocked by permission
                </p>
                <p className="mt-1 text-xs">{registerResult.note}</p>
              </div>
            ) : null}
            <div className="flex flex-wrap gap-3">
              <button
                type="button"
                className="btn-primary"
                disabled={registerBusy || p.urls_internal === 0}
                onClick={registerDocuments}
              >
                {registerBusy ? 'Registering' : 'Register documents from known URLs'}
              </button>
              <Link to="/documents" className="btn-secondary">
                Open document library
              </Link>
            </div>
          </div>
        </section>
      ) : null}

      <section className="grid gap-4 lg:grid-cols-3">
        {[
          ['How URLs were found', p.by_discovery_method],
          ['URL status', p.by_page_status],
          ['Document status', p.documents_by_status],
        ].map(([title, data]) => (
          <div key={title} className="card">
            <div className="border-b border-neutral-200 px-5 py-3">
              <h2 className="text-sm font-semibold text-neutral-800">{title}</h2>
            </div>
            {Object.keys(data || {}).length === 0 ? (
              <p className="px-5 py-6 text-sm text-neutral-500">Nothing recorded.</p>
            ) : (
              <ul className="divide-y divide-neutral-100">
                {Object.entries(data).map(([k, v]) => (
                  <li
                    key={k}
                    className="flex items-center justify-between px-5 py-2.5 text-sm"
                  >
                    <span className="text-neutral-700">{humanise(k)}</span>
                    <span className="tabular-nums text-neutral-600">{formatNumber(v)}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </section>

      {p.notes?.length ? (
        <section className="card card-pad">
          <h2 className="text-sm font-semibold text-neutral-800">Notes</h2>
          <ul className="mt-2 space-y-1.5 text-sm text-neutral-600">
            {p.notes.map((n) => (
              <li key={n} className="flex gap-2">
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-neutral-400" />
                <span>{n}</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  )
}
