import { useMemo, useState } from 'react'
import { api } from '../lib/api.js'
import { formatDateTime, formatNumber, humanise, useApi } from '../lib/useApi.js'
import { AsyncPanel, EmptyState, ErrorState, LoadingState, SuccessBanner } from '../components/States.jsx'

// The graph is drawn with plain SVG. A layout library would be another
// dependency to load from a CDN, and the strict CSP plus the zero-cost
// constraint both rule that out. A radial layout keyed on traversal depth is
// deterministic, readable at this scale, and costs nothing.

const VERIFICATION_TONES = {
  unverified: 'bg-neutral-100 text-neutral-600',
  machine_extracted: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  human_reviewed: 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200',
  expert_verified: 'bg-foundry-600 text-white',
  disputed: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
}

const NODE_FILLS = {
  unverified: '#e5e5e5',
  machine_extracted: '#bae6fd',
  human_reviewed: '#bbf7d0',
  expert_verified: '#16a34a',
  disputed: '#fecdd3',
}

function VerificationBadge({ status }) {
  return (
    <span className={`chip ${VERIFICATION_TONES[status] || 'bg-neutral-100 text-neutral-600'}`}>
      {humanise(status)}
    </span>
  )
}

function Stat({ label, value, hint }) {
  return (
    <div className="card card-pad">
      <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums text-neutral-900">
        {formatNumber(value)}
      </p>
      {hint ? <p className="mt-1 text-xs text-neutral-500">{hint}</p> : null}
    </div>
  )
}

function Breakdown({ title, entries }) {
  const rows = Object.entries(entries || {})
  if (rows.length === 0) {
    return (
      <div className="card">
        <div className="border-b border-neutral-200 px-5 py-3">
          <h3 className="text-sm font-semibold text-neutral-800">{title}</h3>
        </div>
        <EmptyState title="Nothing recorded yet" description="This breakdown is computed from real rows, so it stays empty until the graph has some." />
      </div>
    )
  }
  const max = Math.max(...rows.map(([, n]) => n))
  return (
    <div className="card">
      <div className="border-b border-neutral-200 px-5 py-3">
        <h3 className="text-sm font-semibold text-neutral-800">{title}</h3>
      </div>
      <div className="space-y-2 p-5">
        {rows.map(([key, count]) => (
          <div key={key} className="flex items-center gap-3">
            <span className="w-44 shrink-0 truncate text-xs text-neutral-600" title={humanise(key)}>
              {humanise(key)}
            </span>
            <span className="h-2 flex-1 overflow-hidden rounded-full bg-neutral-100">
              <span
                className="block h-full rounded-full bg-foundry-500"
                style={{ width: `${Math.max(4, (count / max) * 100)}%` }}
              />
            </span>
            <span className="w-12 shrink-0 text-right text-xs tabular-nums text-neutral-700">
              {formatNumber(count)}
            </span>
          </div>
        ))}
      </div>
    </div>
  )
}

/**
 * Radial neighbourhood diagram. Nodes are placed on a ring per traversal
 * depth; edges are straight lines. Edge colour follows verification state so
 * an unreviewed assertion is never visually indistinguishable from a verified
 * one.
 */
function GraphDiagram({ data, onSelect, selectedId }) {
  const layout = useMemo(() => {
    if (!data?.nodes?.length) return null
    const width = 760
    const height = 460
    const cx = width / 2
    const cy = height / 2
    const byDepth = new Map()
    data.nodes.forEach((node) => {
      if (!byDepth.has(node.depth)) byDepth.set(node.depth, [])
      byDepth.get(node.depth).push(node)
    })
    const maxDepth = Math.max(...data.nodes.map((n) => n.depth), 1)
    const positions = new Map()
    byDepth.forEach((group, depth) => {
      if (depth === 0) {
        group.forEach((node) => positions.set(node.id, { x: cx, y: cy, node }))
        return
      }
      const radius = (Math.min(width, height) / 2 - 50) * (depth / maxDepth)
      group.forEach((node, index) => {
        // Offset each ring so nodes on different depths do not line up and
        // hide one another behind the same spoke.
        const angle = (index / group.length) * Math.PI * 2 + depth * 0.45
        positions.set(node.id, {
          x: cx + radius * Math.cos(angle),
          y: cy + radius * Math.sin(angle),
          node,
        })
      })
    })
    return { width, height, positions }
  }, [data])

  if (!layout) {
    return (
      <EmptyState
        title="No connections yet"
        description="This entity has no active relationships. Add one with recorded provenance to see it here."
      />
    )
  }

  const { width, height, positions } = layout

  return (
    <div className="overflow-x-auto px-5 py-4">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-auto w-full min-w-[640px]"
        role="img"
        aria-label="Knowledge graph neighbourhood"
      >
        {(data.edges || []).map((edge) => {
          const a = positions.get(edge.from_id)
          const b = positions.get(edge.to_id)
          if (!a || !b) return null
          const verified = ['human_reviewed', 'expert_verified'].includes(
            edge.verification_status,
          )
          return (
            <g key={edge.id}>
              <line
                x1={a.x}
                y1={a.y}
                x2={b.x}
                y2={b.y}
                stroke={verified ? '#16a34a' : '#a3a3a3'}
                strokeWidth={verified ? 2 : 1.2}
                strokeDasharray={verified ? undefined : '4 3'}
              />
              <text
                x={(a.x + b.x) / 2}
                y={(a.y + b.y) / 2 - 4}
                textAnchor="middle"
                className="fill-neutral-500"
                style={{ fontSize: 9 }}
              >
                {humanise(edge.relationship_type)}
              </text>
            </g>
          )
        })}

        {[...positions.values()].map(({ x, y, node }) => (
          <g
            key={node.id}
            transform={`translate(${x} ${y})`}
            onClick={() => onSelect?.(node.id)}
            style={{ cursor: 'pointer' }}
          >
            <circle
              r={node.depth === 0 ? 16 : 11}
              fill={NODE_FILLS[node.verification_status] || '#e5e5e5'}
              stroke={node.id === selectedId ? '#15803d' : '#525252'}
              strokeWidth={node.id === selectedId ? 3 : 1}
            />
            <text
              y={node.depth === 0 ? 32 : 26}
              textAnchor="middle"
              className="fill-neutral-700"
              style={{ fontSize: 11, fontWeight: node.depth === 0 ? 600 : 400 }}
            >
              {node.name.length > 26 ? `${node.name.slice(0, 25)}…` : node.name}
            </text>
          </g>
        ))}
      </svg>

      <div className="mt-2 flex flex-wrap items-center gap-4 text-xs text-neutral-500">
        <span className="inline-flex items-center gap-1.5">
          <svg width="22" height="6">
            <line x1="0" y1="3" x2="22" y2="3" stroke="#16a34a" strokeWidth="2" />
          </svg>
          Human-verified relationship
        </span>
        <span className="inline-flex items-center gap-1.5">
          <svg width="22" height="6">
            <line x1="0" y1="3" x2="22" y2="3" stroke="#a3a3a3" strokeWidth="1.2" strokeDasharray="4 3" />
          </svg>
          Awaiting review
        </span>
        {data.truncated ? (
          <span className="chip bg-amber-50 text-amber-800 ring-1 ring-amber-200">
            Truncated at the node limit — this is part of the neighbourhood, not all of it
          </span>
        ) : null}
      </div>
    </div>
  )
}

function EntityDetail({ entityId, onSelect, vocabulary, onChanged }) {
  const [depth, setDepth] = useState(2)
  const [verifiedOnly, setVerifiedOnly] = useState(false)
  const [notice, setNotice] = useState(null)
  const [actionError, setActionError] = useState(null)
  const [busy, setBusy] = useState(false)

  const entity = useApi(() => api.graphEntity(entityId), [entityId])
  const neighbourhood = useApi(
    () =>
      api.graphNeighbourhood(entityId, {
        depth,
        verified_only: verifiedOnly,
      }),
    [entityId, depth, verifiedOnly],
  )
  const relationships = useApi(
    () => api.graphEntityRelationships(entityId, { include_retired: true }),
    [entityId],
  )
  const events = useApi(() => api.graphEntityEvents(entityId), [entityId])

  function refreshAll() {
    entity.reload()
    neighbourhood.reload()
    relationships.reload()
    events.reload()
    onChanged?.()
  }

  async function act(fn, message) {
    setActionError(null)
    setNotice(null)
    setBusy(true)
    try {
      await fn()
      setNotice(message)
      refreshAll()
    } catch (err) {
      setActionError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function retire(relationshipId) {
    const reason = window.prompt(
      'Why is this relationship being retired? The reason is recorded permanently and the edge is kept, not deleted.',
    )
    if (!reason || reason.trim().length < 3) return
    await act(
      () => api.retireGraphRelationship(relationshipId, { reason: reason.trim() }),
      'Relationship retired. The row and its reason are kept.',
    )
  }

  if (entity.loading) return <LoadingState label="Loading entity" />
  if (entity.error) return <ErrorState error={entity.error} onRetry={entity.reload} />
  if (!entity.data) return null

  const e = entity.data

  return (
    <div className="space-y-5">
      <div className="card">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-neutral-200 px-5 py-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="truncate text-lg font-semibold text-neutral-900">{e.name}</h2>
              <span className="chip bg-neutral-100 text-neutral-600">
                {humanise(e.entity_type)}
              </span>
              <VerificationBadge status={e.verification_status} />
            </div>
            {e.scientific_name ? (
              <p className="mt-1 text-sm italic text-neutral-600">{e.scientific_name}</p>
            ) : null}
            {e.aliases?.length ? (
              <p className="mt-1.5 text-xs text-neutral-500">
                Also known as: {e.aliases.join(', ')}
              </p>
            ) : null}
            {e.merged_into_id ? (
              <p className="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
                This entity was merged into another node. It is kept so existing references
                still resolve.{' '}
                <button
                  type="button"
                  className="underline"
                  onClick={() => onSelect(e.merged_into_id)}
                >
                  Open the surviving entity
                </button>
              </p>
            ) : null}
          </div>
          <div className="flex shrink-0 gap-2">
            <button
              type="button"
              className="btn-secondary"
              disabled={busy}
              onClick={() =>
                act(
                  () => api.reviewGraphEntity(e.id, { verified: true }),
                  'Recorded as human-reviewed.',
                )
              }
            >
              Mark reviewed
            </button>
            <button
              type="button"
              className="btn-secondary"
              disabled={busy}
              onClick={() =>
                act(
                  () => api.reviewGraphEntity(e.id, { verified: false }),
                  'Recorded as disputed.',
                )
              }
            >
              Dispute
            </button>
          </div>
        </div>

        <dl className="grid gap-x-6 gap-y-3 px-5 py-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <dt className="text-xs uppercase tracking-wide text-neutral-500">Relationships</dt>
            <dd className="tabular-nums text-neutral-800">{formatNumber(e.relationship_count)}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-neutral-500">Created by</dt>
            <dd className="text-neutral-800">{humanise(e.created_method)}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-neutral-500">Reviewed</dt>
            <dd className="text-neutral-800">{formatDateTime(e.reviewed_at)}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-neutral-500">Revision</dt>
            <dd className="tabular-nums text-neutral-800">{e.revision}</dd>
          </div>
        </dl>

        {e.description ? (
          <p className="border-t border-neutral-200 px-5 py-4 text-sm text-neutral-700">
            {e.description}
          </p>
        ) : null}

        {Object.keys(e.external_ids || {}).length ? (
          <div className="border-t border-neutral-200 px-5 py-3 text-xs text-neutral-600">
            External identifiers:{' '}
            {Object.entries(e.external_ids).map(([k, v]) => (
              <span key={k} className="mr-2 font-mono">
                {k}={String(v)}
              </span>
            ))}
          </div>
        ) : null}
      </div>

      {notice ? <SuccessBanner title={notice} /> : null}
      {actionError ? <ErrorState error={{ message: actionError }} /> : null}

      <div className="card">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-neutral-200 px-5 py-3">
          <h3 className="text-sm font-semibold text-neutral-800">Neighbourhood</h3>
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-2 text-xs text-neutral-600">
              Depth
              <select
                className="input w-20 py-1"
                value={depth}
                onChange={(event) => setDepth(Number(event.target.value))}
              >
                <option value={1}>1</option>
                <option value={2}>2</option>
                <option value={3}>3</option>
              </select>
            </label>
            <label className="flex items-center gap-2 text-xs text-neutral-600">
              <input
                type="checkbox"
                checked={verifiedOnly}
                onChange={(event) => setVerifiedOnly(event.target.checked)}
              />
              Verified relationships only
            </label>
          </div>
        </div>
        <AsyncPanel
          loading={neighbourhood.loading}
          error={neighbourhood.error}
          data={neighbourhood.data}
          isEmpty={(neighbourhood.data?.edges?.length ?? 0) === 0}
          onRetry={neighbourhood.reload}
          empty={
            <EmptyState
              title="No connections at this setting"
              description={
                verifiedOnly
                  ? 'No human-verified relationships reach this entity yet. Clear the filter to see unreviewed ones.'
                  : 'This entity has no active relationships yet.'
              }
            />
          }
        >
          <GraphDiagram
            data={neighbourhood.data}
            onSelect={onSelect}
            selectedId={entityId}
          />
        </AsyncPanel>
      </div>

      <div className="card">
        <div className="border-b border-neutral-200 px-5 py-3">
          <h3 className="text-sm font-semibold text-neutral-800">Relationships and provenance</h3>
          <p className="mt-0.5 text-xs text-neutral-500">
            Every edge records where it came from. Retiring one keeps the row and the reason.
          </p>
        </div>
        <AsyncPanel
          loading={relationships.loading}
          error={relationships.error}
          data={relationships.data}
          isEmpty={(relationships.data?.items?.length ?? 0) === 0}
          onRetry={relationships.reload}
          empty={
            <EmptyState
              title="No relationships recorded"
              description="Add one below. Provenance is mandatory, so an assertion is always traceable."
            />
          }
        >
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-neutral-200">
              <thead>
                <tr>
                  <th className="th">Subject</th>
                  <th className="th">Relationship</th>
                  <th className="th">Object</th>
                  <th className="th">Conditions</th>
                  <th className="th">Provenance</th>
                  <th className="th">State</th>
                  <th className="th" />
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {relationships.data?.items?.map((rel) => (
                  <tr key={rel.id} className={rel.is_active ? '' : 'bg-neutral-50'}>
                    <td className="td">{rel.subject_name}</td>
                    <td className="td">{humanise(rel.relationship_type)}</td>
                    <td className="td">{rel.object_name}</td>
                    <td className="td">
                      {Object.keys(rel.qualifiers || {}).length === 0 ? (
                        <span className="text-neutral-400">Unscoped</span>
                      ) : (
                        Object.entries(rel.qualifiers).map(([k, v]) => (
                          <span key={k} className="mr-1.5 chip bg-neutral-100 text-neutral-600">
                            {humanise(k)}: {String(v)}
                          </span>
                        ))
                      )}
                    </td>
                    <td className="td text-xs">
                      {rel.claim_id ? <div>Claim {rel.claim_id.slice(0, 8)}</div> : null}
                      {rel.evidence_id ? <div>Evidence {rel.evidence_id.slice(0, 8)}</div> : null}
                      {rel.source_document_id ? (
                        <div>Document {rel.source_document_id.slice(0, 8)}</div>
                      ) : null}
                      {rel.confidence !== null && rel.confidence !== undefined ? (
                        <div className="text-neutral-500">
                          Model confidence {rel.confidence.toFixed(2)} — diagnostic only
                        </div>
                      ) : null}
                    </td>
                    <td className="td">
                      <VerificationBadge status={rel.verification_status} />
                      {!rel.is_active ? (
                        <p className="mt-1 text-xs text-neutral-500">
                          Retired: {rel.retired_reason}
                        </p>
                      ) : null}
                    </td>
                    <td className="td">
                      {rel.is_active ? (
                        <div className="flex gap-2">
                          <button
                            type="button"
                            className="text-xs text-foundry-700 underline"
                            disabled={busy}
                            onClick={() =>
                              act(
                                () => api.reviewGraphRelationship(rel.id, { verified: true }),
                                'Relationship recorded as human-reviewed.',
                              )
                            }
                          >
                            Verify
                          </button>
                          <button
                            type="button"
                            className="text-xs text-rose-700 underline"
                            disabled={busy}
                            onClick={() => retire(rel.id)}
                          >
                            Retire
                          </button>
                        </div>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </AsyncPanel>
      </div>

      <AddRelationship
        subject={e}
        vocabulary={vocabulary}
        onDone={refreshAll}
      />

      <div className="card">
        <div className="border-b border-neutral-200 px-5 py-3">
          <h3 className="text-sm font-semibold text-neutral-800">History</h3>
        </div>
        <AsyncPanel
          loading={events.loading}
          error={events.error}
          data={events.data}
          isEmpty={(events.data?.length ?? 0) === 0}
          onRetry={events.reload}
        >
          <ul className="divide-y divide-neutral-100">
            {events.data?.map((event) => (
              <li key={event.id} className="px-5 py-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="chip bg-neutral-100 text-neutral-600">
                    {humanise(event.action)}
                  </span>
                  <span className="text-xs text-neutral-500">
                    {formatDateTime(event.created_at)}
                  </span>
                  {event.actor_label ? (
                    <span className="text-xs text-neutral-500">· {event.actor_label}</span>
                  ) : null}
                </div>
                {event.message ? (
                  <p className="mt-1 text-neutral-700">{event.message}</p>
                ) : null}
              </li>
            ))}
          </ul>
        </AsyncPanel>
      </div>
    </div>
  )
}

function AddRelationship({ subject, vocabulary, onDone }) {
  const [open, setOpen] = useState(false)
  const [objectQuery, setObjectQuery] = useState('')
  const [objectId, setObjectId] = useState('')
  const [relationshipType, setRelationshipType] = useState('')
  const [documentId, setDocumentId] = useState('')
  const [claimId, setClaimId] = useState('')
  const [region, setRegion] = useState('')
  const [season, setSeason] = useState('')
  const [value, setValue] = useState('')
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)
  const [busy, setBusy] = useState(false)

  const candidates = useApi(
    () => api.graphEntities({ search: objectQuery, limit: 20 }),
    [objectQuery],
    { enabled: open && objectQuery.trim().length > 1 },
  )

  async function submit(event) {
    event.preventDefault()
    setError(null)
    setNotice(null)
    if (!objectId || !relationshipType) {
      setError('Choose a related entity and a relationship type.')
      return
    }
    if (!documentId.trim() && !claimId.trim()) {
      setError(
        'Provenance is required: give the source document or the claim this assertion comes from.',
      )
      return
    }
    const qualifiers = {}
    if (region.trim()) qualifiers.region = region.trim()
    if (season.trim()) qualifiers.season = season.trim()

    setBusy(true)
    try {
      await api.createGraphRelationship({
        subject_entity_id: subject.id,
        relationship_type: relationshipType,
        object_entity_id: objectId,
        qualifiers,
        attributes: value.trim() ? { value: value.trim() } : {},
        ...(documentId.trim() ? { source_document_id: documentId.trim() } : {}),
        ...(claimId.trim() ? { claim_id: claimId.trim() } : {}),
      })
      setNotice('Relationship recorded with its provenance.')
      setObjectId('')
      setObjectQuery('')
      setValue('')
      onDone?.()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  if (!open) {
    return (
      <div className="card card-pad">
        <button type="button" className="btn-secondary" onClick={() => setOpen(true)}>
          Add a relationship from {subject.name}
        </button>
      </div>
    )
  }

  return (
    <form className="card" onSubmit={submit}>
      <div className="border-b border-neutral-200 px-5 py-3">
        <h3 className="text-sm font-semibold text-neutral-800">
          New relationship from {subject.name}
        </h3>
        <p className="mt-0.5 text-xs text-neutral-500">
          An edge is an assertion about the world, so it must cite a source document or a
          claim. Region and season are recorded as conditions, not as a contradiction: two
          regions needing different rates both hold.
        </p>
      </div>

      <div className="grid gap-4 p-5 md:grid-cols-2">
        <div>
          <label className="label" htmlFor="rel-type">
            Relationship type
          </label>
          <select
            id="rel-type"
            className="input"
            value={relationshipType}
            onChange={(event) => setRelationshipType(event.target.value)}
          >
            <option value="">Choose…</option>
            {(vocabulary?.relationship_types || []).map((type) => (
              <option key={type} value={type}>
                {humanise(type)}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="label" htmlFor="rel-object">
            Related entity
          </label>
          <input
            id="rel-object"
            className="input"
            placeholder="Search by name…"
            value={objectQuery}
            onChange={(event) => {
              setObjectQuery(event.target.value)
              setObjectId('')
            }}
          />
          {candidates.data?.items?.length ? (
            <select
              className="input mt-2"
              value={objectId}
              onChange={(event) => setObjectId(event.target.value)}
              size={Math.min(5, candidates.data.items.length)}
            >
              {candidates.data.items
                .filter((item) => item.id !== subject.id)
                .map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name} · {humanise(item.entity_type)}
                  </option>
                ))}
            </select>
          ) : null}
          {open && objectQuery.trim().length > 1 && candidates.data?.items?.length === 0 ? (
            <p className="mt-1 text-xs text-neutral-500">
              No entity matches. Create it first, so the edge points at a real node.
            </p>
          ) : null}
        </div>

        <div>
          <label className="label" htmlFor="rel-doc">
            Source document ID
          </label>
          <input
            id="rel-doc"
            className="input font-mono text-xs"
            placeholder="UUID of the document this comes from"
            value={documentId}
            onChange={(event) => setDocumentId(event.target.value)}
          />
        </div>

        <div>
          <label className="label" htmlFor="rel-claim">
            Or claim ID
          </label>
          <input
            id="rel-claim"
            className="input font-mono text-xs"
            placeholder="UUID of the claim this comes from"
            value={claimId}
            onChange={(event) => setClaimId(event.target.value)}
          />
        </div>

        <div>
          <label className="label" htmlFor="rel-region">
            Region (condition)
          </label>
          <input
            id="rel-region"
            className="input"
            value={region}
            onChange={(event) => setRegion(event.target.value)}
          />
        </div>

        <div>
          <label className="label" htmlFor="rel-season">
            Season (condition)
          </label>
          <input
            id="rel-season"
            className="input"
            value={season}
            onChange={(event) => setSeason(event.target.value)}
          />
        </div>

        <div className="md:col-span-2">
          <label className="label" htmlFor="rel-value">
            Value, exactly as the source states it
          </label>
          <input
            id="rel-value"
            className="input"
            placeholder="e.g. 120 kg/ha"
            value={value}
            onChange={(event) => setValue(event.target.value)}
          />
          <p className="mt-1 text-xs text-neutral-500">
            Units are preserved verbatim. Nothing is converted or rounded.
          </p>
        </div>
      </div>

      {error ? (
        <p className="mx-5 mb-4 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>
      ) : null}
      {notice ? (
        <p className="mx-5 mb-4 rounded-lg bg-foundry-50 px-3 py-2 text-sm text-foundry-800">
          {notice}
        </p>
      ) : null}

      <div className="flex gap-2 border-t border-neutral-200 px-5 py-3">
        <button type="submit" className="btn-primary" disabled={busy}>
          {busy ? 'Recording…' : 'Record relationship'}
        </button>
        <button type="button" className="btn-secondary" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </div>
    </form>
  )
}

function CreateEntity({ vocabulary, onDone }) {
  const [open, setOpen] = useState(false)
  const [entityType, setEntityType] = useState('crop')
  const [name, setName] = useState('')
  const [scientificName, setScientificName] = useState('')
  const [aliases, setAliases] = useState('')
  const [description, setDescription] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  async function submit(event) {
    event.preventDefault()
    setError(null)
    setBusy(true)
    try {
      const created = await api.createGraphEntity({
        entity_type: entityType,
        name: name.trim(),
        scientific_name: scientificName.trim() || null,
        aliases: aliases
          .split(',')
          .map((a) => a.trim())
          .filter(Boolean),
        description: description.trim() || null,
      })
      setName('')
      setScientificName('')
      setAliases('')
      setDescription('')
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
        New entity
      </button>
    )
  }

  return (
    <form className="card w-full" onSubmit={submit}>
      <div className="border-b border-neutral-200 px-5 py-3">
        <h3 className="text-sm font-semibold text-neutral-800">New entity</h3>
        <p className="mt-0.5 text-xs text-neutral-500">
          A name that normalises to an existing node returns that node instead of creating a
          duplicate.
        </p>
      </div>
      <div className="grid gap-4 p-5 md:grid-cols-2">
        <div>
          <label className="label" htmlFor="ent-type">
            Type
          </label>
          <select
            id="ent-type"
            className="input"
            value={entityType}
            onChange={(event) => setEntityType(event.target.value)}
          >
            {(vocabulary?.entity_types || []).map((type) => (
              <option key={type} value={type}>
                {humanise(type)}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="ent-name">
            Name
          </label>
          <input
            id="ent-name"
            className="input"
            value={name}
            onChange={(event) => setName(event.target.value)}
            required
          />
        </div>
        <div>
          <label className="label" htmlFor="ent-sci">
            Scientific name
          </label>
          <input
            id="ent-sci"
            className="input"
            value={scientificName}
            onChange={(event) => setScientificName(event.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="ent-alias">
            Aliases (comma separated)
          </label>
          <input
            id="ent-alias"
            className="input"
            placeholder="rice, nel, நெல்"
            value={aliases}
            onChange={(event) => setAliases(event.target.value)}
          />
        </div>
        <div className="md:col-span-2">
          <label className="label" htmlFor="ent-desc">
            Description
          </label>
          <textarea
            id="ent-desc"
            className="input"
            rows={2}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </div>
      </div>
      {error ? (
        <p className="mx-5 mb-4 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>
      ) : null}
      <div className="flex gap-2 border-t border-neutral-200 px-5 py-3">
        <button type="submit" className="btn-primary" disabled={busy}>
          {busy ? 'Creating…' : 'Create entity'}
        </button>
        <button type="button" className="btn-secondary" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </div>
    </form>
  )
}

function Conflicts({ onSelect }) {
  const { data, error, loading, reload } = useApi(() => api.graphConflicts(), [])

  return (
    <div className="card">
      <div className="border-b border-neutral-200 px-5 py-3">
        <h3 className="text-sm font-semibold text-neutral-800">Contradictions awaiting a decision</h3>
        <p className="mt-0.5 text-xs text-neutral-500">
          Only assertions sharing a subject, a relationship and the same conditions are listed.
          Differing region, season or growth stage means differently scoped knowledge, and both
          are kept. Nothing here is resolved automatically.
        </p>
      </div>
      <AsyncPanel
        loading={loading}
        error={error}
        data={data}
        isEmpty={(data?.items?.length ?? 0) === 0}
        onRetry={reload}
        empty={
          <EmptyState
            title="No contradictions detected"
            description="No two active relationships assert different values under identical conditions."
          />
        }
      >
        <ul className="divide-y divide-neutral-100">
          {data?.items?.map((conflict) => (
            <li
              key={`${conflict.left_relationship_id}-${conflict.right_relationship_id}`}
              className="px-5 py-4"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold text-neutral-900">
                  {conflict.subject_name}
                </span>
                <span className="chip bg-neutral-100 text-neutral-600">
                  {humanise(conflict.relationship_type)}
                </span>
                {Object.entries(conflict.shared_qualifiers || {}).map(([k, v]) => (
                  <span key={k} className="chip bg-sky-50 text-sky-700 ring-1 ring-sky-200">
                    {humanise(k)}: {String(v)}
                  </span>
                ))}
              </div>
              <p className="mt-1.5 text-sm text-neutral-700">{conflict.reason}</p>
              <div className="mt-2 flex flex-wrap gap-4 text-xs text-neutral-500">
                <span className="font-mono">A {conflict.left_relationship_id.slice(0, 8)}</span>
                <span className="font-mono">B {conflict.right_relationship_id.slice(0, 8)}</span>
              </div>
            </li>
          ))}
        </ul>
      </AsyncPanel>
    </div>
  )
}

export default function KnowledgeGraph() {
  const [tab, setTab] = useState('explore')
  const [search, setSearch] = useState('')
  const [entityType, setEntityType] = useState('')
  const [verification, setVerification] = useState('')
  const [selectedId, setSelectedId] = useState(null)
  const [mergeFrom, setMergeFrom] = useState(null)
  const [mergeError, setMergeError] = useState(null)

  const vocabulary = useApi(() => api.graphVocabulary(), [])
  const stats = useApi(() => api.graphStatistics(), [])
  const entities = useApi(
    () =>
      api.graphEntities({
        ...(search.trim() ? { search: search.trim() } : {}),
        ...(entityType ? { entity_type: entityType } : {}),
        ...(verification ? { verification_status: verification } : {}),
        limit: 50,
      }),
    [search, entityType, verification],
  )

  function refresh() {
    stats.reload()
    entities.reload()
  }

  async function completeMerge(keepId) {
    setMergeError(null)
    try {
      await api.mergeGraphEntity(keepId, {
        merge_entity_id: mergeFrom.id,
        reason: `Merged '${mergeFrom.name}' as a duplicate.`,
      })
      setMergeFrom(null)
      setSelectedId(keepId)
      refresh()
    } catch (err) {
      setMergeError(err.message)
    }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-neutral-900">
            Knowledge Graph
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-neutral-600">
            Crops, soils, nutrients, pests, diseases and treatments, and the relationships
            between them. Every relationship cites the document or claim it came from, and
            nothing is marked verified without a person recording that decision.
          </p>
        </div>
        <CreateEntity
          vocabulary={vocabulary.data}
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
          <Stat label="Entities" value={stats.data?.entities} />
          <Stat label="Relationships" value={stats.data?.relationships} />
          <Stat
            label="Awaiting review"
            value={stats.data?.awaiting_review}
            hint="Unverified or machine-extracted"
          />
          <Stat
            label="Merged entities"
            value={stats.data?.merged_entities}
            hint="Kept so old references resolve"
          />
          <Stat
            label="Retired relationships"
            value={stats.data?.retired_relationships}
            hint="Withdrawn, never deleted"
          />
        </div>
      </AsyncPanel>

      {stats.data?.unattributed_relationships > 0 ? (
        <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
          <strong>{formatNumber(stats.data.unattributed_relationships)}</strong> relationship(s)
          have no source document, claim or evidence record. The service refuses to create
          these, so their presence means something wrote to the database directly. They should
          be investigated before any of this knowledge is published.
        </div>
      ) : null}

      <nav className="flex gap-1 border-b border-neutral-200">
        {[
          ['explore', 'Explore'],
          ['conflicts', 'Contradictions'],
          ['composition', 'Composition'],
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

      {tab === 'conflicts' ? <Conflicts onSelect={setSelectedId} /> : null}

      {tab === 'composition' ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Breakdown title="Entities by type" entries={stats.data?.by_entity_type} />
          <Breakdown
            title="Relationships by type"
            entries={stats.data?.by_relationship_type}
          />
          <Breakdown
            title="Entities by verification state"
            entries={stats.data?.by_verification_status}
          />
        </div>
      ) : null}

      {tab === 'explore' ? (
        <div className="grid gap-6 lg:grid-cols-[22rem,1fr]">
          <div className="card self-start">
            <div className="space-y-3 border-b border-neutral-200 px-5 py-4">
              <div>
                <label className="label" htmlFor="graph-search">
                  Search
                </label>
                <input
                  id="graph-search"
                  className="input"
                  placeholder="Name, alias or scientific name"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                />
              </div>
              <div>
                <label className="label" htmlFor="graph-type">
                  Type
                </label>
                <select
                  id="graph-type"
                  className="input"
                  value={entityType}
                  onChange={(event) => setEntityType(event.target.value)}
                >
                  <option value="">All types</option>
                  {(vocabulary.data?.entity_types || []).map((type) => (
                    <option key={type} value={type}>
                      {humanise(type)}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label" htmlFor="graph-verification">
                  Verification
                </label>
                <select
                  id="graph-verification"
                  className="input"
                  value={verification}
                  onChange={(event) => setVerification(event.target.value)}
                >
                  <option value="">Any state</option>
                  {['unverified', 'machine_extracted', 'human_reviewed', 'expert_verified', 'disputed'].map(
                    (state) => (
                      <option key={state} value={state}>
                        {humanise(state)}
                      </option>
                    ),
                  )}
                </select>
              </div>
            </div>

            {mergeFrom ? (
              <div className="border-b border-neutral-200 bg-amber-50 px-5 py-3 text-xs text-amber-900">
                <p>
                  Merging <strong>{mergeFrom.name}</strong>. Pick the entity it should be folded
                  into. Its edges move across and its name becomes an alias; the row is kept.
                </p>
                {mergeError ? <p className="mt-1 text-rose-700">{mergeError}</p> : null}
                <button
                  type="button"
                  className="mt-2 underline"
                  onClick={() => {
                    setMergeFrom(null)
                    setMergeError(null)
                  }}
                >
                  Cancel merge
                </button>
              </div>
            ) : null}

            <AsyncPanel
              loading={entities.loading}
              error={entities.error}
              data={entities.data}
              isEmpty={(entities.data?.items?.length ?? 0) === 0}
              onRetry={entities.reload}
              empty={
                <EmptyState
                  title={search || entityType || verification ? 'No matches' : 'The graph is empty'}
                  description={
                    search || entityType || verification
                      ? 'No entity matches these filters.'
                      : 'Entities appear here once they are created, or once extraction produces them from a permitted source. Nothing is seeded to make this screen look populated.'
                  }
                />
              }
            >
              <>
                <p className="px-5 pt-3 text-xs text-neutral-500">
                  {formatNumber(entities.data?.total)} entit
                  {entities.data?.total === 1 ? 'y' : 'ies'}
                </p>
                <ul className="divide-y divide-neutral-100">
                  {entities.data?.items?.map((item) => (
                    <li key={item.id} className="px-5 py-3">
                      <div className="flex items-start justify-between gap-2">
                        <button
                          type="button"
                          className="min-w-0 text-left"
                          onClick={() =>
                            mergeFrom ? completeMerge(item.id) : setSelectedId(item.id)
                          }
                        >
                          <span
                            className={`block truncate text-sm ${
                              item.id === selectedId
                                ? 'font-semibold text-foundry-800'
                                : 'text-neutral-800'
                            }`}
                          >
                            {item.name}
                          </span>
                          <span className="mt-0.5 block text-xs text-neutral-500">
                            {humanise(item.entity_type)} ·{' '}
                            {formatNumber(item.relationship_count)} link
                            {item.relationship_count === 1 ? '' : 's'}
                          </span>
                        </button>
                        {!mergeFrom && !item.merged_into_id ? (
                          <button
                            type="button"
                            className="shrink-0 text-xs text-neutral-500 underline"
                            onClick={() => setMergeFrom(item)}
                          >
                            Merge
                          </button>
                        ) : null}
                      </div>
                      <div className="mt-1.5">
                        <VerificationBadge status={item.verification_status} />
                      </div>
                    </li>
                  ))}
                </ul>
              </>
            </AsyncPanel>
          </div>

          <div className="min-w-0">
            {selectedId ? (
              <EntityDetail
                entityId={selectedId}
                onSelect={setSelectedId}
                vocabulary={vocabulary.data}
                onChanged={refresh}
              />
            ) : (
              <div className="card">
                <EmptyState
                  title="Select an entity"
                  description="Choose an entity on the left to see its neighbourhood, its relationships and where each one came from."
                />
              </div>
            )}
          </div>
        </div>
      ) : null}
    </div>
  )
}
