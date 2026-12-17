import { useState } from 'react'
import { api } from '../lib/api.js'
import { formatBytes, formatDateTime, formatNumber, humanise, useApi } from '../lib/useApi.js'
import { AsyncPanel, EmptyState, ErrorState, SuccessBanner } from '../components/States.jsx'

// Image thumbnails are deliberately not rendered from the original URL. Doing
// so would make the operator's browser fetch the picture from the source site
// on every page view -- traffic the source never agreed to, from a screen
// whose whole purpose is to decide whether that material may be used at all.
// The row shows the recorded metadata and links out instead.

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

function RetentionPanel() {
  const sources = useApi(() => api.sources({ limit: 100 }), [])
  const [sourceId, setSourceId] = useState('')
  const retention = useApi(() => api.imageRetention(sourceId), [sourceId], {
    enabled: Boolean(sourceId),
  })

  return (
    <div className="card">
      <div className="border-b border-neutral-200 px-5 py-3">
        <h2 className="text-sm font-semibold text-neutral-800">Retention permission</h2>
        <p className="mt-0.5 text-xs text-neutral-500">
          Whether a source's image binaries may be downloaded and kept. This is a separate
          grant: the copyright in a photograph is usually held by someone other than the site
          publishing it, so even redistribution permission for the text does not cover it.
        </p>
      </div>
      <div className="p-5">
        <label className="label" htmlFor="img-source">
          Source
        </label>
        <select
          id="img-source"
          className="input"
          value={sourceId}
          onChange={(event) => setSourceId(event.target.value)}
        >
          <option value="">Choose a source…</option>
          {(sources.data?.items || []).map((source) => (
            <option key={source.id} value={source.id}>
              {source.name}
            </option>
          ))}
        </select>
      </div>

      {sourceId ? (
        <AsyncPanel
          loading={retention.loading}
          error={retention.error}
          data={retention.data}
          onRetry={retention.reload}
        >
          <div
            className={`border-t px-5 py-4 ${
              retention.data?.may_retain
                ? 'border-foundry-200 bg-foundry-50'
                : 'border-amber-200 bg-amber-50'
            }`}
          >
            <p
              className={`text-sm font-semibold ${
                retention.data?.may_retain ? 'text-foundry-800' : 'text-amber-900'
              }`}
            >
              {retention.data?.may_retain
                ? 'Binaries may be retained'
                : 'Binaries may NOT be retained'}
            </p>
            <p className="mt-1 text-sm text-neutral-700">{retention.data?.reason}</p>
            <p className="mt-2 text-xs text-neutral-600">
              Image-level grant recorded:{' '}
              <strong>{retention.data?.image_grant_recorded ? 'yes' : 'no'}</strong>. A grant
              also needs a recorded legal basis before it takes effect.
            </p>
          </div>
        </AsyncPanel>
      ) : null}
    </div>
  )
}

function ImageRow({ image, onReview, onSelect, selected, busy }) {
  return (
    <tr className={image.duplicate_of_id ? 'bg-neutral-50' : ''}>
      <td className="td">
        <label className="flex items-start gap-2">
          <input
            type="checkbox"
            checked={selected}
            onChange={() => onSelect(image.id)}
            className="mt-1"
          />
          <span className="min-w-0">
            <a
              href={image.image_url}
              target="_blank"
              rel="noreferrer"
              className="block max-w-xs truncate text-sm text-foundry-700 underline"
              title={image.image_url}
            >
              {image.image_url.split('/').pop() || image.image_url}
            </a>
            {image.caption || image.alt_text ? (
              <span className="mt-0.5 block max-w-xs truncate text-xs text-neutral-500">
                {image.caption || image.alt_text}
              </span>
            ) : null}
            {image.subject_label ? (
              <span className="mt-1 block text-xs font-medium text-neutral-700">
                Recorded subject: {image.subject_label}
              </span>
            ) : null}
          </span>
        </label>
      </td>
      <td className="td text-xs">
        {image.analysed_at ? (
          image.analysis_error ? (
            <span className="text-rose-700">{image.analysis_error}</span>
          ) : (
            <>
              <div>
                {image.width}×{image.height} {image.image_format}
              </div>
              <div className="text-neutral-500">
                {formatBytes(image.size_bytes)} · {image.colour_mode}
              </div>
              {image.is_featureless ? (
                <div className="mt-0.5 text-amber-700">
                  Featureless — excluded from perceptual matching
                </div>
              ) : null}
              {image.has_exif ? (
                <div className="mt-0.5 text-amber-700">Carries EXIF (may include GPS)</div>
              ) : null}
            </>
          )
        ) : (
          <span className="text-neutral-400">Metadata only — not analysed</span>
        )}
      </td>
      <td className="td text-xs font-mono">
        {image.difference_hash ? (
          <>
            <div title="Difference hash">d {image.difference_hash}</div>
            <div className="text-neutral-400" title="Content hash">
              s {image.content_sha256?.slice(0, 12)}
            </div>
          </>
        ) : (
          '--'
        )}
      </td>
      <td className="td">
        {image.is_downloaded ? (
          <span className="chip bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200">
            Binary retained
          </span>
        ) : (
          <span className="chip bg-neutral-100 text-neutral-600">Metadata only</span>
        )}
      </td>
      <td className="td">
        <VerificationBadge status={image.verification_status} />
        {image.duplicate_of_id ? (
          <p className="mt-1 text-xs text-neutral-500">Confirmed duplicate</p>
        ) : null}
        {image.reviewed_at ? (
          <p className="mt-1 text-xs text-neutral-400">{formatDateTime(image.reviewed_at)}</p>
        ) : null}
      </td>
      <td className="td">
        <div className="flex flex-col gap-1">
          <button
            type="button"
            className="text-xs text-foundry-700 underline"
            disabled={busy}
            onClick={() => onReview(image, true)}
          >
            Mark reviewed
          </button>
          <button
            type="button"
            className="text-xs text-rose-700 underline"
            disabled={busy}
            onClick={() => onReview(image, false)}
          >
            Dispute
          </button>
        </div>
      </td>
    </tr>
  )
}

function LibraryPanel() {
  const [search, setSearch] = useState('')
  const [verification, setVerification] = useState('')
  const [analysed, setAnalysed] = useState('')
  const [selected, setSelected] = useState([])
  const [notice, setNotice] = useState(null)
  const [actionError, setActionError] = useState(null)
  const [busy, setBusy] = useState(false)

  const images = useApi(
    () =>
      api.images({
        ...(search.trim() ? { search: search.trim() } : {}),
        ...(verification ? { verification_status: verification } : {}),
        ...(analysed ? { analysed: analysed === 'yes' } : {}),
        limit: 100,
      }),
    [search, verification, analysed],
  )

  function toggle(id) {
    setSelected((current) =>
      current.includes(id) ? current.filter((x) => x !== id) : [...current, id],
    )
  }

  async function review(image, verified) {
    setActionError(null)
    setNotice(null)
    const label = verified
      ? window.prompt(
          'What does this image show? Recorded as the reviewed subject. Leave blank to skip.',
          image.subject_label || '',
        )
      : null
    setBusy(true)
    try {
      await api.reviewImage(image.id, {
        verified,
        ...(label ? { subject_label: label } : {}),
      })
      setNotice(verified ? 'Recorded as human-reviewed.' : 'Recorded as disputed.')
      images.reload()
    } catch (err) {
      setActionError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function markDuplicate() {
    if (selected.length !== 2) return
    setActionError(null)
    setNotice(null)
    setBusy(true)
    try {
      // The first selected row is kept as the original.
      await api.markImageDuplicate(selected[1], { original_image_id: selected[0] })
      setNotice('Recorded as a duplicate. The row is kept, not deleted.')
      setSelected([])
      images.reload()
    } catch (err) {
      setActionError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-5">
      <div className="card card-pad">
        <div className="grid gap-4 md:grid-cols-3">
          <div>
            <label className="label" htmlFor="img-search">
              Search
            </label>
            <input
              id="img-search"
              className="input"
              placeholder="Caption, alt text, subject or URL"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </div>
          <div>
            <label className="label" htmlFor="img-verification">
              Verification
            </label>
            <select
              id="img-verification"
              className="input"
              value={verification}
              onChange={(event) => setVerification(event.target.value)}
            >
              <option value="">Any state</option>
              {['unverified', 'human_reviewed', 'expert_verified', 'disputed'].map((state) => (
                <option key={state} value={state}>
                  {humanise(state)}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="label" htmlFor="img-analysed">
              Analysis
            </label>
            <select
              id="img-analysed"
              className="input"
              value={analysed}
              onChange={(event) => setAnalysed(event.target.value)}
            >
              <option value="">Any</option>
              <option value="yes">Analysed</option>
              <option value="no">Metadata only</option>
            </select>
          </div>
        </div>

        {selected.length === 2 ? (
          <div className="mt-4 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900">
            Two images selected. The first stays as the original and the second is recorded as
            its duplicate. Neither row is deleted.
            <button
              type="button"
              className="ml-2 underline"
              onClick={markDuplicate}
              disabled={busy}
            >
              Record duplicate
            </button>
          </div>
        ) : null}
      </div>

      {notice ? <SuccessBanner title={notice} /> : null}
      {actionError ? <ErrorState error={{ message: actionError }} /> : null}

      <div className="card">
        <AsyncPanel
          loading={images.loading}
          error={images.error}
          data={images.data}
          isEmpty={(images.data?.items?.length ?? 0) === 0}
          onRetry={images.reload}
          empty={
            <EmptyState
              title={search || verification || analysed ? 'No matches' : 'No images recorded'}
              description={
                search || verification || analysed
                  ? 'No image matches these filters.'
                  : 'Images appear here once a collection run records them. Recording that an image exists needs only discovery permission; keeping the file needs a separate image-level grant.'
              }
            />
          }
        >
          <>
            <p className="px-5 pt-3 text-xs text-neutral-500">
              {formatNumber(images.data?.total)} image{images.data?.total === 1 ? '' : 's'}
            </p>
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-neutral-200">
                <thead>
                  <tr>
                    <th className="th">Image</th>
                    <th className="th">Measured</th>
                    <th className="th">Fingerprint</th>
                    <th className="th">Retention</th>
                    <th className="th">Review</th>
                    <th className="th" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {images.data?.items?.map((image) => (
                    <ImageRow
                      key={image.id}
                      image={image}
                      onReview={review}
                      onSelect={toggle}
                      selected={selected.includes(image.id)}
                      busy={busy}
                    />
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

function DuplicatesPanel() {
  const [threshold, setThreshold] = useState(10)
  const { data, error, loading, reload } = useApi(
    () => api.imageDuplicates({ threshold }),
    [threshold],
  )

  return (
    <div className="card">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-neutral-200 px-5 py-3">
        <div>
          <h2 className="text-sm font-semibold text-neutral-800">Duplicate candidates</h2>
          <p className="mt-0.5 text-xs text-neutral-500">
            Proposed, never merged. Featureless images — blank placeholders and solid-colour
            spacers — are excluded, because two blank images being bit-identical says nothing
            about whether they are the same picture.
          </p>
        </div>
        <label className="flex items-center gap-2 text-xs text-neutral-600">
          Distance
          <input
            type="number"
            min={0}
            max={32}
            className="input w-20 py-1"
            value={threshold}
            onChange={(event) => setThreshold(Number(event.target.value))}
          />
        </label>
      </div>
      <AsyncPanel
        loading={loading}
        error={error}
        data={data}
        isEmpty={(data?.items?.length ?? 0) === 0}
        onRetry={reload}
        empty={
          <EmptyState
            title="No duplicate candidates"
            description="No two analysed images are byte-identical or perceptually close at this distance."
          />
        }
      >
        <ul className="divide-y divide-neutral-100">
          {data?.items?.map((group) => (
            <li key={group.image_ids.join('-')} className="px-5 py-4">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`chip ${
                    group.kind === 'exact'
                      ? 'bg-rose-50 text-rose-700 ring-1 ring-rose-200'
                      : 'bg-amber-50 text-amber-800 ring-1 ring-amber-200'
                  }`}
                >
                  {group.kind === 'exact' ? 'Byte identical' : `Near · ${group.distance} bits`}
                </span>
                <span className="text-xs text-neutral-500">
                  {group.image_ids.length} image{group.image_ids.length === 1 ? '' : 's'}
                </span>
              </div>
              <p className="mt-1.5 text-sm text-neutral-700">{group.reason}</p>
              <p className="mt-1 font-mono text-xs text-neutral-400">
                {group.image_ids.map((id) => id.slice(0, 8)).join(' · ')}
              </p>
            </li>
          ))}
        </ul>
      </AsyncPanel>
    </div>
  )
}

export default function ImageLibrary() {
  const [tab, setTab] = useState('library')
  const stats = useApi(() => api.imageStatistics(), [])

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold tracking-tight text-neutral-900">Image Library</h1>
        <p className="mt-1 max-w-3xl text-sm text-neutral-600">
          Image metadata, fingerprints and duplicate detection. No classifier is bundled, so
          nothing here claims to identify a disease or a pest from a photograph — it records
          what an image is and leaves every judgement about content to a reviewer.
        </p>
      </header>

      <AsyncPanel
        loading={stats.loading}
        error={stats.error}
        data={stats.data}
        onRetry={stats.reload}
      >
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
          <Stat label="Images" value={stats.data?.total} />
          <Stat
            label="Analysed"
            value={stats.data?.analysed}
            hint={`${formatNumber(stats.data?.metadata_only)} metadata only`}
          />
          <Stat
            label="Binaries retained"
            value={stats.data?.binaries_retained}
            hint="Requires an image-level grant"
          />
          <Stat
            label="Awaiting review"
            value={stats.data?.awaiting_review}
            hint="No classifier can clear these"
          />
          <Stat
            label="Analysis failures"
            value={stats.data?.analysis_failures}
            hint="Corrupt or unreadable files"
            tone="warn"
          />
        </div>
      </AsyncPanel>

      {stats.data?.with_exif > 0 ? (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <strong>{formatNumber(stats.data.with_exif)}</strong> image(s) carry EXIF metadata,
          which for field photographs often includes GPS coordinates. Decide whether that may be
          retained or republished before any of this reaches a package.
        </div>
      ) : null}

      <nav className="flex gap-1 border-b border-neutral-200">
        {[
          ['library', 'Library'],
          ['duplicates', 'Duplicates'],
          ['permission', 'Retention permission'],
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

      {tab === 'library' ? <LibraryPanel /> : null}
      {tab === 'duplicates' ? <DuplicatesPanel /> : null}
      {tab === 'permission' ? <RetentionPanel /> : null}
    </div>
  )
}
