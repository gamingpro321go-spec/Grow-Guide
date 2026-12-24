import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../lib/api.js'
import { useAuth } from '../lib/auth.jsx'
import { formatBytes, formatDateTime, formatNumber, humanise, useApi } from '../lib/useApi.js'
import { ErrorState, LoadingState, StatusBadge } from '../components/States.jsx'

function TableSection({ data }) {
  const rows = data?.rows || data?.grid || []
  const headers = data?.headers || data?.header || null
  if (!rows.length && !headers) {
    return (
      <pre className="overflow-x-auto rounded bg-neutral-50 p-3 text-xs">
        {JSON.stringify(data, null, 2)}
      </pre>
    )
  }
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full divide-y divide-neutral-200 text-xs">
        {headers ? (
          <thead className="bg-neutral-50">
            <tr>
              {headers.map((h, i) => (
                <th key={i} className="px-3 py-1.5 text-left font-semibold text-neutral-600">
                  {String(h)}
                </th>
              ))}
            </tr>
          </thead>
        ) : null}
        <tbody className="divide-y divide-neutral-100">
          {rows.map((row, i) => (
            <tr key={i}>
              {(Array.isArray(row) ? row : Object.values(row)).map((cell, j) => (
                <td key={j} className="px-3 py-1.5 text-neutral-700">
                  {cell === null || cell === undefined ? '' : String(cell)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function ReviewPanel({ documentId, onDone }) {
  const [notes, setNotes] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [publishedInfo, setPublishedInfo] = useState(null)

  async function submit(approved) {
    setError(null)
    setPublishedInfo(null)
    setBusy(true)
    try {
      await api.reviewDocument(documentId, { approved, notes: notes || null })
      setNotes('')
      onDone()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function approveAndPublish() {
    setError(null)
    setPublishedInfo(null)
    setBusy(true)
    try {
      const res = await api.approveAndPublishDocument(documentId, {
        approved: true,
        notes: notes || null,
      })
      setPublishedInfo(res)
      setNotes('')
      onDone()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function runAiExtract() {
    setError(null)
    setPublishedInfo(null)
    setBusy(true)
    try {
      const res = await api.aiExtractDocument(documentId, {
        use_model: true,
        write: true,
        max_model_sections: 6,
      })
      setPublishedInfo({
        extracted_summary: `Extracted ${res.candidates?.length || 0} candidate(s) (wrote ${res.written_entities || 0} entities, ${res.written_relationships || 0} relationships).`,
      })
      onDone()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3 p-5">
      <p className="text-sm text-neutral-600">
        Check the extracted text, optionally run AI extraction to build structured knowledge, then
        approve — or use <strong>Approve &amp; Publish Online</strong> to put it live immediately.
      </p>
      <textarea
        rows="3"
        className="input"
        placeholder="Review notes (optional)"
        value={notes}
        onChange={(e) => setNotes(e.target.value)}
      />
      {error ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
          {error}
        </div>
      ) : null}
      {publishedInfo?.extracted_summary ? (
        <div className="rounded-lg border border-foundry-200 bg-foundry-50 px-3 py-2 text-sm text-foundry-800">
          {publishedInfo.extracted_summary}
        </div>
      ) : null}
      {publishedInfo?.package_key ? (
        <div className="rounded-lg border border-foundry-200 bg-foundry-50 px-3 py-2 text-sm text-foundry-800">
          Published live as <strong>{publishedInfo.package_key}@{publishedInfo.version}</strong> ({publishedInfo.record_count} documents, {publishedInfo.claim_count} claims).
        </div>
      ) : null}
      <div className="flex flex-wrap gap-3">
        <button type="button" className="btn-primary" disabled={busy} onClick={approveAndPublish}>
          {busy ? 'Working…' : 'Approve & Publish Online'}
        </button>
        <button type="button" className="btn-secondary" disabled={busy} onClick={() => submit(true)}>
          Approve only
        </button>
        <button type="button" className="btn-secondary" disabled={busy} onClick={runAiExtract}>
          AI Extract Knowledge
        </button>
        <button
          type="button"
          className="btn-secondary"
          disabled={busy}
          onClick={() => submit(false)}
        >
          Reject
        </button>
      </div>
    </div>
  )
}

export default function DocumentDetail() {
  const { documentId } = useParams()
  const { isAdmin, canReview } = useAuth()
  const [showText, setShowText] = useState(false)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState(null)

  const doc = useApi(
    () => api.document(documentId, showText ? { include_text: true } : {}),
    [documentId, showText],
  )
  const sections = useApi(() => api.documentSections(documentId), [documentId])

  if (doc.loading) return <LoadingState label="Loading document" />
  if (doc.error) return <ErrorState error={doc.error} onRetry={doc.reload} />

  const d = doc.data

  async function runAction(action) {
    setActionError(null)
    setBusy(true)
    try {
      if (action === 'ingest') await api.ingestDocument(documentId, { force: true })
      else await api.reprocessDocument(documentId)
      doc.reload()
      sections.reload()
    } catch (err) {
      setActionError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-xs text-neutral-500">
            <Link to="/documents" className="hover:underline">
              Documents
            </Link>{' '}
            / {d.revision > 1 ? `revision ${d.revision}` : 'current'}
          </p>
          <h1 className="mt-1 text-lg font-semibold tracking-tight text-neutral-900">
            {d.title || '(untitled)'}
          </h1>
          <p className="mt-1 break-all font-mono text-sm text-neutral-500">{d.url}</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <StatusBadge status={d.status} />
          {isAdmin ? (
            <>
              <button
                type="button"
                className="btn-secondary"
                disabled={busy}
                onClick={() => runAction('ingest')}
              >
                {busy ? 'Working' : 'Re-fetch'}
              </button>
              <button
                type="button"
                className="btn-secondary"
                disabled={busy}
                onClick={() => runAction('reprocess')}
              >
                Re-extract
              </button>
            </>
          ) : null}
        </div>
      </header>

      {actionError ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          {actionError}
        </div>
      ) : null}

      {d.status === 'permission_blocked' ? (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-4">
          <p className="text-sm font-semibold text-amber-900">Blocked by the permission gate</p>
          <p className="mt-1 text-sm text-amber-800">
            {d.status_reason ||
              'The owning source does not record extraction_allowed with a legal basis.'}
          </p>
          <Link to={`/sources/${d.source_id}`} className="btn-secondary mt-3">
            Open the source
          </Link>
        </div>
      ) : null}

      {d.extraction_error ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
          <p className="font-semibold">Extraction error</p>
          <p className="mt-1">{d.extraction_error}</p>
          <p className="mt-1 text-xs">
            Attempts: {d.extraction_attempts}. An unreadable document is recorded as failed, never
            as an empty document.
          </p>
        </div>
      ) : null}

      <section className="grid gap-4 lg:grid-cols-3">
        <div className="card card-pad lg:col-span-2">
          <h2 className="text-sm font-semibold text-neutral-800">Document metadata</h2>
          <dl className="mt-3 grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
            {[
              ['Source', d.source_name],
              ['Author', d.author],
              ['Institution', d.institution],
              ['Published', d.publication_date],
              ['Type', d.document_type],
              ['MIME type', d.mime_type],
              ['Size', d.byte_size ? formatBytes(d.byte_size) : null],
              ['Pages', d.page_count],
              ['Language', d.language],
              ['Characters', d.character_count ? formatNumber(d.character_count) : null],
              ['Words', d.word_count ? formatNumber(d.word_count) : null],
              ['Sections', formatNumber(d.section_count)],
              ['Extraction method', d.extraction_method],
              ['Extractor version', d.extraction_version],
              [
                'Quality',
                d.extraction_quality === null || d.extraction_quality === undefined
                  ? null
                  : d.extraction_quality.toFixed(2),
              ],
              ['Extracted', formatDateTime(d.extracted_at)],
              ['SHA-256', d.content_sha256],
              ['Scanned', d.is_scanned ? 'yes' : 'no'],
              ['OCR applied', d.ocr_applied ? 'yes' : 'no'],
              [
                'OCR confidence',
                d.ocr_confidence === null || d.ocr_confidence === undefined
                  ? null
                  : d.ocr_confidence.toFixed(2),
              ],
            ].map(([label, value]) => (
              <div key={label}>
                <dt className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
                  {label}
                </dt>
                <dd className="mt-0.5 break-all text-neutral-800">{value || '--'}</dd>
              </div>
            ))}
          </dl>
        </div>

        <div className="space-y-4">
          <div className="card">
            <div className="border-b border-neutral-200 px-5 py-3">
              <h2 className="text-sm font-semibold text-neutral-800">Provenance</h2>
            </div>
            <dl className="space-y-3 p-5 text-sm">
              {[
                ['Permission at extraction', d.permission_status_at_extraction],
                ['Licence', d.licence],
                ['Attribution', d.attribution_text],
              ].map(([label, value]) => (
                <div key={label}>
                  <dt className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
                    {label}
                  </dt>
                  <dd className="mt-0.5 text-neutral-800">{value || '--'}</dd>
                </div>
              ))}
            </dl>
          </div>

          {d.category_detail?.length ? (
            <div className="card">
              <div className="border-b border-neutral-200 px-5 py-3">
                <h2 className="text-sm font-semibold text-neutral-800">Classification</h2>
              </div>
              <ul className="divide-y divide-neutral-100">
                {d.category_detail.map((c) => (
                  <li key={c.category} className="px-5 py-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm text-neutral-800">
                        {humanise(c.category)}
                        {c.is_primary ? (
                          <span className="ml-2 chip bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200">
                            primary
                          </span>
                        ) : null}
                      </span>
                      <span className="text-xs tabular-nums text-neutral-500">
                        {c.confidence?.toFixed?.(2) ?? c.confidence}
                      </span>
                    </div>
                    {c.matched_terms?.length ? (
                      <p className="mt-1 text-xs text-neutral-500">
                        {c.matched_terms.slice(0, 8).join(', ')}
                      </p>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      </section>

      {d.revisions?.length > 1 ? (
        <section className="card overflow-hidden">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Revision history</h2>
            <p className="mt-0.5 text-xs text-neutral-500">
              Re-extraction writes a new revision; earlier ones are kept so a regression is
              recoverable.
            </p>
          </div>
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-neutral-200">
              <thead className="bg-neutral-50">
                <tr>
                  <th className="th">Rev</th>
                  <th className="th">Status</th>
                  <th className="th text-right">Sections</th>
                  <th className="th text-right">Characters</th>
                  <th className="th text-right">Quality</th>
                  <th className="th">Extracted</th>
                  <th className="th" />
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {d.revisions.map((r) => (
                  <tr key={r.id} className={r.is_current ? 'bg-foundry-50/40' : ''}>
                    <td className="td tabular-nums">{r.revision}</td>
                    <td className="td">
                      <StatusBadge status={r.status} />
                    </td>
                    <td className="td text-right tabular-nums">{r.section_count}</td>
                    <td className="td text-right tabular-nums">
                      {formatNumber(r.character_count)}
                    </td>
                    <td className="td text-right tabular-nums text-xs">
                      {r.extraction_quality?.toFixed?.(2) ?? '--'}
                    </td>
                    <td className="td whitespace-nowrap text-xs text-neutral-500">
                      {formatDateTime(r.extracted_at)}
                    </td>
                    <td className="td text-xs">
                      {r.is_current ? (
                        <span className="font-medium text-foundry-700">current</span>
                      ) : (
                        <Link to={`/documents/${r.id}`} className="text-foundry-700 hover:underline">
                          view
                        </Link>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {canReview && !['approved', 'rejected', 'archived'].includes(d.status) ? (
        <section className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Extraction review</h2>
          </div>
          <ReviewPanel
            documentId={documentId}
            onDone={() => {
              doc.reload()
            }}
          />
        </section>
      ) : null}

      {d.review_notes ? (
        <section className="card card-pad">
          <h2 className="text-sm font-semibold text-neutral-800">Review notes</h2>
          <p className="mt-2 text-sm text-neutral-700">{d.review_notes}</p>
          <p className="mt-1 text-xs text-neutral-500">
            Reviewed {formatDateTime(d.reviewed_at)}
          </p>
        </section>
      ) : null}

      <section className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-200 px-5 py-3">
          <h2 className="text-sm font-semibold text-neutral-800">
            Extracted sections ({sections.data?.length ?? 0})
          </h2>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => setShowText((v) => !v)}
          >
            {showText ? 'Hide raw text' : 'Show raw text'}
          </button>
        </div>

        {sections.loading ? (
          <LoadingState label="Loading sections" />
        ) : sections.error ? (
          <ErrorState error={sections.error} onRetry={sections.reload} />
        ) : sections.data.length === 0 ? (
          <p className="px-5 py-8 text-sm text-neutral-500">
            No sections. The document has not been extracted yet, or extraction produced nothing
            readable — check the status above.
          </p>
        ) : (
          <ol className="divide-y divide-neutral-100">
            {sections.data.map((s) => (
              <li key={s.id} className="px-5 py-3">
                <div className="flex flex-wrap items-center gap-2 text-xs text-neutral-500">
                  <span className="chip bg-neutral-100 text-neutral-600">{s.kind}</span>
                  {s.heading_level ? <span>H{s.heading_level}</span> : null}
                  {s.page_number ? <span>page {s.page_number}</span> : null}
                  {s.language ? <span>{s.language}</span> : null}
                  {s.section_path ? (
                    <span className="font-mono">{s.section_path}</span>
                  ) : null}
                </div>
                {s.kind === 'table' ? (
                  <div className="mt-2">
                    <TableSection data={s.table_data} />
                  </div>
                ) : (
                  <p
                    className={`mt-1.5 whitespace-pre-wrap text-sm text-neutral-800 ${
                      s.kind === 'heading' ? 'font-semibold' : ''
                    }`}
                  >
                    {s.text}
                  </p>
                )}
              </li>
            ))}
          </ol>
        )}
      </section>

      {showText && d.cleaned_text ? (
        <section className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-neutral-800">Cleaned text</h2>
          </div>
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap p-5 text-xs text-neutral-700">
            {d.cleaned_text}
          </pre>
        </section>
      ) : null}
    </div>
  )
}
