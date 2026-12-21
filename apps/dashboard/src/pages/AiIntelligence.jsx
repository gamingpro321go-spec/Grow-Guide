import { useState } from 'react'
import { api } from '../lib/api.js'
import { formatNumber, humanise, useApi } from '../lib/useApi.js'
import { AsyncPanel, EmptyState, ErrorState, LoadingState } from '../components/States.jsx'

// This screen is as much about telling the operator what the AI layer is NOT
// doing as what it is. A degraded state is reported plainly, because an
// operator who thinks answers are being generated when they are being quoted
// will misread everything else on the platform.

const MODE_PRESENTATION = {
  grounded: {
    label: 'Generated from cited passages',
    tone: 'bg-sky-50 text-sky-800 ring-1 ring-sky-200',
    note: 'A local model rephrased the passages below. Every statement should carry a citation.',
  },
  extractive: {
    label: 'Quoted from sources',
    tone: 'bg-foundry-50 text-foundry-800 ring-1 ring-foundry-200',
    note: 'No model was reachable, so the source passages are quoted directly. Nothing was generated.',
  },
  no_answer: {
    label: 'No answer',
    tone: 'bg-amber-50 text-amber-900 ring-1 ring-amber-200',
    note: 'Nothing in the collected material answers this, and nothing was invented to fill the gap.',
  },
}

function ProviderPanel() {
  const { data, error, loading, reload } = useApi(() => api.aiStatus(), [])
  const [refreshing, setRefreshing] = useState(false)

  async function reprobe() {
    setRefreshing(true)
    try {
      await api.aiStatus({ refresh: true })
      reload()
    } finally {
      setRefreshing(false)
    }
  }

  if (loading) return <LoadingState label="Checking for a model" />
  if (error) return <ErrorState error={error} onRetry={reload} />
  if (!data) return null

  const ok = data.available

  return (
    <div className="card">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-neutral-200 px-5 py-4">
        <div>
          <h2 className="text-sm font-semibold text-neutral-800">Model availability</h2>
          <p className="mt-0.5 text-xs text-neutral-500">
            Measured by probing the model host, not inferred from configuration.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span
            className={`chip ${
              ok
                ? 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200'
                : 'bg-amber-50 text-amber-800 ring-1 ring-amber-200'
            }`}
          >
            {ok ? 'Model reachable' : 'Running without a model'}
          </span>
          <button type="button" className="btn-secondary" onClick={reprobe} disabled={refreshing}>
            {refreshing ? 'Probing…' : 'Re-probe'}
          </button>
        </div>
      </div>

      <dl className="grid gap-x-6 gap-y-3 px-5 py-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <dt className="text-xs uppercase tracking-wide text-neutral-500">Provider</dt>
          <dd className="text-neutral-800">{humanise(data.name)}</dd>
        </div>
        <div>
          <dt className="text-xs uppercase tracking-wide text-neutral-500">Model</dt>
          <dd className="font-mono text-xs text-neutral-800">{data.model || '--'}</dd>
        </div>
        <div>
          <dt className="text-xs uppercase tracking-wide text-neutral-500">Endpoint</dt>
          <dd className="font-mono text-xs text-neutral-800">{data.endpoint || '--'}</dd>
        </div>
        <div>
          <dt className="text-xs uppercase tracking-wide text-neutral-500">Paid API key</dt>
          <dd className="text-neutral-800">
            {data.paid_api_configured ? 'Configured' : 'None — nothing can be billed'}
          </dd>
        </div>
      </dl>

      <p className="border-t border-neutral-200 px-5 py-3 text-sm text-neutral-700">
        {data.detail}
      </p>

      {data.models_installed?.length ? (
        <p className="border-t border-neutral-200 px-5 py-2 text-xs text-neutral-500">
          Installed locally: {data.models_installed.join(', ')}
        </p>
      ) : null}

      {!ok ? (
        <div className="border-t border-neutral-200 bg-neutral-50 px-5 py-3 text-xs text-neutral-600">
          <p className="font-semibold text-neutral-700">This is a supported state.</p>
          <p className="mt-1">
            Retrieval, permission checks and deterministic extraction all keep working. Questions
            are answered by quoting stored passages with their citations, which is why a
            production host with no model still gives a usable, traceable answer.
          </p>
        </div>
      ) : null}
    </div>
  )
}

function PassageList({ passages }) {
  if (!passages?.length) return null
  return (
    <ol className="divide-y divide-neutral-100">
      {passages.map((passage, index) => (
        <li key={passage.section_id} className="px-5 py-4">
          <div className="flex flex-wrap items-center gap-2">
            <span className="chip bg-neutral-100 text-neutral-600">[{index + 1}]</span>
            <span className="text-xs font-medium text-neutral-700">{passage.citation}</span>
            <span className="text-xs text-neutral-400">
              score {passage.score.toFixed(3)}
            </span>
          </div>
          {passage.url ? (
            <a
              href={passage.url}
              target="_blank"
              rel="noreferrer"
              className="mt-0.5 block truncate text-xs text-foundry-700 underline"
            >
              {passage.url}
            </a>
          ) : null}
          <p className="mt-2 whitespace-pre-wrap text-sm text-neutral-700">{passage.text}</p>
          {passage.matched_terms?.length ? (
            <p className="mt-1.5 text-xs text-neutral-500">
              Matched: {passage.matched_terms.join(', ')}
            </p>
          ) : null}
        </li>
      ))}
    </ol>
  )
}

function AskPanel() {
  const [question, setQuestion] = useState('')
  const [allowGeneration, setAllowGeneration] = useState(true)
  const [answer, setAnswer] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  async function submit(event) {
    event.preventDefault()
    setError(null)
    setAnswer(null)
    setBusy(true)
    try {
      setAnswer(await api.aiAsk({ question: question.trim(), allow_generation: allowGeneration }))
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  const presentation = answer ? MODE_PRESENTATION[answer.mode] : null

  return (
    <div className="space-y-5">
      <form className="card" onSubmit={submit}>
        <div className="border-b border-neutral-200 px-5 py-3">
          <h2 className="text-sm font-semibold text-neutral-800">Ask the collected material</h2>
          <p className="mt-0.5 text-xs text-neutral-500">
            Answers come only from stored passages whose source has recorded extraction
            permission. If nothing matches, the platform says so rather than generating.
          </p>
        </div>
        <div className="space-y-3 p-5">
          <div>
            <label className="label" htmlFor="ai-question">
              Question
            </label>
            <input
              id="ai-question"
              className="input"
              placeholder="How much nitrogen does transplanted paddy need?"
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              minLength={3}
              required
            />
          </div>
          <label className="flex items-center gap-2 text-xs text-neutral-600">
            <input
              type="checkbox"
              checked={allowGeneration}
              onChange={(event) => setAllowGeneration(event.target.checked)}
            />
            Allow a model to rephrase the passages. Switch this off to see the raw passages an
            answer would be built from.
          </label>
        </div>
        <div className="border-t border-neutral-200 px-5 py-3">
          <button type="submit" className="btn-primary" disabled={busy || question.trim().length < 3}>
            {busy ? 'Working…' : 'Ask'}
          </button>
        </div>
      </form>

      {error ? <ErrorState error={error} /> : null}

      {answer ? (
        <>
          <div className="card">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-neutral-200 px-5 py-3">
              <span className={`chip ${presentation.tone}`}>{presentation.label}</span>
              <span className="text-xs text-neutral-500">
                {answer.model ? `${answer.model} · ` : ''}
                {answer.duration_ms ? `${formatNumber(answer.duration_ms)} ms` : ''}
              </span>
            </div>
            <div className="px-5 py-4">
              <p className="text-xs text-neutral-500">{presentation.note}</p>
              <p className="mt-3 whitespace-pre-wrap text-sm text-neutral-800">{answer.answer}</p>
            </div>

            {answer.warnings?.length ? (
              <div className="border-t border-rose-200 bg-rose-50 px-5 py-3">
                {answer.warnings.map((warning) => (
                  <p key={warning} className="text-sm text-rose-800">
                    {warning}
                  </p>
                ))}
              </div>
            ) : null}

            {answer.degraded_reason ? (
              <p className="border-t border-neutral-200 px-5 py-2 text-xs text-neutral-500">
                Why not generated: {answer.degraded_reason}
              </p>
            ) : null}

            <p className="border-t border-amber-200 bg-amber-50 px-5 py-3 text-xs text-amber-900">
              {answer.verification_notice}
            </p>
          </div>

          {answer.passages?.length ? (
            <div className="card">
              <div className="border-b border-neutral-200 px-5 py-3">
                <h3 className="text-sm font-semibold text-neutral-800">
                  Passages this answer was built from
                </h3>
              </div>
              <PassageList passages={answer.passages} />
            </div>
          ) : null}

          {answer.claims?.length ? (
            <div className="card">
              <div className="border-b border-neutral-200 px-5 py-3">
                <h3 className="text-sm font-semibold text-neutral-800">Related recorded claims</h3>
                <p className="mt-0.5 text-xs text-neutral-500">
                  A claim carries its own verification state, which is stronger than raw passage
                  text where one exists.
                </p>
              </div>
              <ul className="divide-y divide-neutral-100">
                {answer.claims.map((claim) => (
                  <li key={claim.id} className="px-5 py-3">
                    <p className="text-sm text-neutral-800">{claim.statement}</p>
                    <div className="mt-1.5 flex flex-wrap gap-2 text-xs text-neutral-500">
                      <span className="chip bg-neutral-100 text-neutral-600">
                        {humanise(claim.verification_status)}
                      </span>
                      {claim.crop_name ? <span>Crop: {claim.crop_name}</span> : null}
                      {claim.region ? <span>Region: {claim.region}</span> : null}
                      {claim.original_value_text ? (
                        <span>Value as written: {claim.original_value_text}</span>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  )
}

function SearchPanel() {
  const [query, setQuery] = useState('')
  const [submitted, setSubmitted] = useState('')
  const { data, error, loading, reload } = useApi(
    () => api.aiSearch({ q: submitted, limit: 20 }),
    [submitted],
    { enabled: submitted.trim().length > 1 },
  )

  return (
    <div className="space-y-5">
      <form
        className="card card-pad"
        onSubmit={(event) => {
          event.preventDefault()
          setSubmitted(query.trim())
        }}
      >
        <label className="label" htmlFor="ai-search">
          Retrieval only, no generation
        </label>
        <div className="flex gap-2">
          <input
            id="ai-search"
            className="input"
            placeholder="nitrogen split doses"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          <button type="submit" className="btn-primary" disabled={query.trim().length < 2}>
            Search
          </button>
        </div>
        <p className="mt-2 text-xs text-neutral-500">
          Shows exactly what an answer would be assembled from. Works identically whether or not a
          model is reachable.
        </p>
      </form>

      {submitted ? (
        <div className="card">
          <AsyncPanel
            loading={loading}
            error={error}
            data={data}
            isEmpty={(data?.total ?? 0) === 0}
            onRetry={reload}
            empty={
              <EmptyState
                title="Nothing matched"
                description="No stored passage from a permitted source matches these terms. A source whose permission is still pending is excluded however relevant its text is."
              />
            }
          >
            <>
              <p className="px-5 pt-3 text-xs text-neutral-500">
                {formatNumber(data?.total)} passage{data?.total === 1 ? '' : 's'}
              </p>
              <PassageList passages={data?.passages} />
            </>
          </AsyncPanel>
        </div>
      ) : null}
    </div>
  )
}

function ExtractPanel() {
  const [documentId, setDocumentId] = useState('')
  const [useModel, setUseModel] = useState(true)
  const [write, setWrite] = useState(false)
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  const documents = useApi(() => api.documents({ limit: 50 }), [])

  async function run(event) {
    event.preventDefault()
    setError(null)
    setResult(null)
    setBusy(true)
    try {
      setResult(
        await api.aiExtractDocument(documentId, {
          use_model: useModel,
          write,
        }),
      )
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-5">
      <form className="card" onSubmit={run}>
        <div className="border-b border-neutral-200 px-5 py-3">
          <h2 className="text-sm font-semibold text-neutral-800">Document intelligence</h2>
          <p className="mt-0.5 text-xs text-neutral-500">
            Proposes graph facts from a document's stored text. Proposing and writing are separate
            steps so the candidates can be read first. Quantities are carried through exactly as
            the source wrote them.
          </p>
        </div>
        <div className="grid gap-4 p-5 md:grid-cols-2">
          <div className="md:col-span-2">
            <label className="label" htmlFor="ai-doc">
              Document
            </label>
            <select
              id="ai-doc"
              className="input"
              value={documentId}
              onChange={(event) => setDocumentId(event.target.value)}
              required
            >
              <option value="">Choose a document…</option>
              {(documents.data?.items || []).map((doc) => (
                <option key={doc.id} value={doc.id}>
                  {doc.title || doc.url}
                </option>
              ))}
            </select>
            {documents.data && (documents.data.items?.length ?? 0) === 0 ? (
              <p className="mt-1 text-xs text-neutral-500">
                No documents are registered yet. Ingest a permitted source first.
              </p>
            ) : null}
          </div>
          <label className="flex items-center gap-2 text-xs text-neutral-600">
            <input
              type="checkbox"
              checked={useModel}
              onChange={(event) => setUseModel(event.target.checked)}
            />
            Also run the model pass, if a model is reachable
          </label>
          <label className="flex items-center gap-2 text-xs text-neutral-600">
            <input
              type="checkbox"
              checked={write}
              onChange={(event) => setWrite(event.target.checked)}
            />
            Write the candidates into the graph as unverified facts
          </label>
        </div>
        <div className="border-t border-neutral-200 px-5 py-3">
          <button type="submit" className="btn-primary" disabled={busy || !documentId}>
            {busy ? 'Extracting…' : write ? 'Extract and write' : 'Extract candidates'}
          </button>
        </div>
      </form>

      {error ? <ErrorState error={error} /> : null}

      {result ? (
        <div className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <h3 className="text-sm font-semibold text-neutral-800">
              {formatNumber(result.candidate_count)} candidate
              {result.candidate_count === 1 ? '' : 's'} from{' '}
              {formatNumber(result.sections_examined)} section
              {result.sections_examined === 1 ? '' : 's'}
            </h3>
            <p className="mt-0.5 text-xs text-neutral-500">
              {result.model_used
                ? `Model pass ran on ${result.model}.`
                : 'Deterministic pass only.'}{' '}
              Wrote {formatNumber(result.written_entities)} entit
              {result.written_entities === 1 ? 'y' : 'ies'} and{' '}
              {formatNumber(result.written_relationships)} relationship
              {result.written_relationships === 1 ? '' : 's'}.
            </p>
          </div>

          {result.degraded_reason ? (
            <p className="border-b border-neutral-200 bg-neutral-50 px-5 py-2 text-xs text-neutral-600">
              {result.degraded_reason}
            </p>
          ) : null}

          {result.candidates.length === 0 ? (
            <EmptyState
              title="No candidates"
              description="The vocabulary and quantity patterns found nothing in this document. Nothing was invented to fill the gap."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-neutral-200">
                <thead>
                  <tr>
                    <th className="th">Kind</th>
                    <th className="th">Proposed fact</th>
                    <th className="th">Value as written</th>
                    <th className="th">Conditions</th>
                    <th className="th">Found by</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {result.candidates.map((candidate, index) => (
                    <tr key={`${candidate.kind}-${index}`}>
                      <td className="td">{humanise(candidate.kind)}</td>
                      <td className="td">
                        {candidate.kind === 'entity' ? (
                          <>
                            <span className="font-medium">{candidate.name}</span>{' '}
                            <span className="text-xs text-neutral-500">
                              ({humanise(candidate.entity_type)})
                            </span>
                          </>
                        ) : (
                          <>
                            {candidate.subject}{' '}
                            <span className="text-xs text-neutral-500">
                              --{humanise(candidate.relationship_type)}--&gt;
                            </span>{' '}
                            {candidate.object}
                          </>
                        )}
                        {candidate.evidence_text ? (
                          <p className="mt-1 text-xs italic text-neutral-500">
                            “{candidate.evidence_text}”
                          </p>
                        ) : null}
                      </td>
                      <td className="td font-mono text-xs">{candidate.value || '--'}</td>
                      <td className="td">
                        {Object.keys(candidate.qualifiers || {}).length === 0 ? (
                          <span className="text-neutral-400">Unscoped</span>
                        ) : (
                          Object.entries(candidate.qualifiers).map(([k, v]) => (
                            <span key={k} className="mr-1.5 chip bg-neutral-100 text-neutral-600">
                              {humanise(k)}: {String(v)}
                            </span>
                          ))
                        )}
                      </td>
                      <td className="td">
                        <span
                          className={`chip ${
                            candidate.method === 'ai'
                              ? 'bg-sky-50 text-sky-700 ring-1 ring-sky-200'
                              : 'bg-neutral-100 text-neutral-600'
                          }`}
                        >
                          {candidate.method === 'ai' ? 'Model' : 'Rules'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <p className="border-t border-amber-200 bg-amber-50 px-5 py-3 text-xs text-amber-900">
            {result.verification_notice}
          </p>
        </div>
      ) : null}
    </div>
  )
}

export default function AiIntelligence() {
  const [tab, setTab] = useState('ask')

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold tracking-tight text-neutral-900">AI Intelligence</h1>
        <p className="mt-1 max-w-3xl text-sm text-neutral-600">
          Retrieval, grounded answering and document intelligence, running on a locally hosted
          model at no cost. No answer is produced without source passages behind it, and nothing
          this layer produces is approved knowledge until a reviewer says so.
        </p>
      </header>

      <ProviderPanel />

      <nav className="flex gap-1 border-b border-neutral-200">
        {[
          ['ask', 'Ask'],
          ['search', 'Retrieval'],
          ['extract', 'Document intelligence'],
        ].map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`-mb-px border-b-2 px-4 py-2 text-sm transition ${
              tab === key
                ? 'border-foundry-600 font-semibold text-foundry-800'
                : 'border-transparent text-neutral-500 hover:text-neutral-800'
            }`}
          >
            {label}
          </button>
        ))}
      </nav>

      {tab === 'ask' ? <AskPanel /> : null}
      {tab === 'search' ? <SearchPanel /> : null}
      {tab === 'extract' ? <ExtractPanel /> : null}
    </div>
  )
}
