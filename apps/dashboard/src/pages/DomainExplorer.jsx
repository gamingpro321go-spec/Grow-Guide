import { Link } from 'react-router-dom'
import { api } from '../lib/api.js'
import { formatNumber, humanise, useApi } from '../lib/useApi.js'
import { AsyncPanel, EmptyState } from '../components/States.jsx'

// The domain screens -- crops, soils and nutrients, diseases and pests,
// livestock, fisheries, forestry, medicinal plants -- are views onto the
// knowledge graph filtered by entity type, not seven separate tables.
//
// That is a deliberate choice. The alternative was seven CRUD screens over
// domain tables that nothing populates, which would have looked like working
// features while showing nothing and accepting nothing. The graph already has
// the entity types, the relationships, the provenance and the review
// workflow, so a filtered view of it is a real screen on real data from day
// one, and a crop's pests and soils are visible on the same page rather than
// scattered across three tables that do not reference each other.

const VERIFICATION_TONES = {
  unverified: 'bg-neutral-100 text-neutral-600',
  machine_extracted: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  human_reviewed: 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200',
  expert_verified: 'bg-foundry-600 text-white',
  disputed: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
}

export default function DomainExplorer({
  title,
  description,
  entityTypes,
  note,
  highRisk = false,
}) {
  const counts = useApi(() => api.graphEntityCounts(), [])
  const entities = useApi(
    () =>
      Promise.all(
        entityTypes.map((type) => api.graphEntities({ entity_type: type, limit: 100 })),
      ).then((results) => ({
        items: results.flatMap((r) => r.items),
        total: results.reduce((sum, r) => sum + r.total, 0),
      })),
    [entityTypes.join(',')],
  )

  const present = entityTypes.filter((type) => (counts.data?.counts?.[type] ?? 0) > 0)

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold tracking-tight text-neutral-900">{title}</h1>
        <p className="mt-1 max-w-3xl text-sm text-neutral-600">{description}</p>
      </header>

      {highRisk ? (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <p className="font-semibold">This area requires a subject-matter reviewer.</p>
          <p className="mt-1">
            Veterinary and agro-chemical recommendations are approved only by a reviewer with a
            recorded professional qualification. An administrator cannot grant that approval,
            and no dose or treatment reaches a published package without it.
          </p>
        </div>
      ) : null}

      <div className="card">
        <div className="border-b border-neutral-200 px-5 py-3">
          <h2 className="text-sm font-semibold text-neutral-800">
            What this screen shows
          </h2>
          <p className="mt-0.5 text-xs text-neutral-500">
            A filtered view of the knowledge graph. Every entity here carries its own
            provenance and review state, and relationships cite the document or claim they came
            from.{note ? ` ${note}` : ''}
          </p>
        </div>
        <div className="flex flex-wrap gap-2 px-5 py-3">
          {entityTypes.map((type) => (
            <span
              key={type}
              className={`chip ${
                (counts.data?.counts?.[type] ?? 0) > 0
                  ? 'bg-foundry-50 text-foundry-800 ring-1 ring-foundry-200'
                  : 'bg-neutral-100 text-neutral-500'
              }`}
            >
              {humanise(type)} · {formatNumber(counts.data?.counts?.[type] ?? 0)}
            </span>
          ))}
        </div>
      </div>

      <div className="card">
        <AsyncPanel
          loading={entities.loading || counts.loading}
          error={entities.error || counts.error}
          data={entities.data}
          isEmpty={(entities.data?.items?.length ?? 0) === 0}
          onRetry={() => {
            entities.reload()
            counts.reload()
          }}
          empty={
            <EmptyState
              title="Nothing recorded in this area yet"
              description="Entities appear here once document extraction produces them from a permitted source, or once a reviewer records them by hand. Nothing is seeded to make this screen look populated."
              action={
                <Link to="/knowledge-graph" className="btn-secondary">
                  Open the knowledge graph
                </Link>
              }
            />
          }
        >
          <>
            <div className="flex items-center justify-between px-5 pt-3">
              <p className="text-xs text-neutral-500">
                {formatNumber(entities.data?.total)} entit
                {entities.data?.total === 1 ? 'y' : 'ies'} across{' '}
                {present.length} type{present.length === 1 ? '' : 's'}
              </p>
              <Link to="/knowledge-graph" className="text-xs text-foundry-700 underline">
                Explore relationships
              </Link>
            </div>
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-neutral-200">
                <thead>
                  <tr>
                    <th className="th">Name</th>
                    <th className="th">Type</th>
                    <th className="th">Also known as</th>
                    <th className="th">Links</th>
                    <th className="th">Review</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {entities.data?.items?.map((entity) => (
                    <tr key={entity.id}>
                      <td className="td">
                        <span className="font-medium text-neutral-800">{entity.name}</span>
                        {entity.scientific_name ? (
                          <span className="mt-0.5 block text-xs italic text-neutral-500">
                            {entity.scientific_name}
                          </span>
                        ) : null}
                      </td>
                      <td className="td text-xs">{humanise(entity.entity_type)}</td>
                      <td className="td text-xs text-neutral-500">
                        {entity.aliases?.length ? entity.aliases.join(', ') : '--'}
                      </td>
                      <td className="td tabular-nums">
                        {formatNumber(entity.relationship_count)}
                      </td>
                      <td className="td">
                        <span
                          className={`chip ${
                            VERIFICATION_TONES[entity.verification_status] ||
                            'bg-neutral-100 text-neutral-600'
                          }`}
                        >
                          {humanise(entity.verification_status)}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        </AsyncPanel>
      </div>
    </div>
  )
}
