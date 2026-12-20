import { useState } from 'react'
import { api } from '../lib/api.js'
import { formatBytes, formatDateTime, formatNumber, humanise, useApi } from '../lib/useApi.js'
import { AsyncPanel, EmptyState, ErrorState, SuccessBanner } from '../components/States.jsx'

// Releasing a package is the one action on this platform that puts knowledge
// on a stranger's phone, so this screen is built to make the decision legible
// rather than quick.
//
// Three things it refuses to hide:
//   * What was LEFT OUT and why. An empty or thin package must be explainable,
//     so the exclusion report is shown on every build, not just failures.
//   * That redistribution permission is the gate. A source cleared only for
//     internal extraction contributes nothing, and that is reported by name.
//   * That withdrawing a version does not delete it. The artefact stays for
//     the audit trail; it simply stops being served.

function Stat({ label, value, hint }) {
  return (
    <div className="card card-pad">
      <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums text-neutral-900">{value}</p>
      {hint ? <p className="mt-1 text-xs text-neutral-500">{hint}</p> : null}
    </div>
  )
}

function ExclusionReport({ exclusions }) {
  const rows = [
    ['Documents not approved', exclusions?.documents_not_approved],
    ['Documents without redistribution permission', exclusions?.documents_without_redistribution],
    ['Filtered out by category', exclusions?.categories_filtered_out],
  ].filter(([, value]) => value > 0)

  if (!rows.length && !exclusions?.sources_without_redistribution?.length) {
    return (
      <p className="text-xs text-neutral-500">
        Nothing was excluded. Every current document qualified.
      </p>
    )
  }

  return (
    <div className="space-y-1.5">
      <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500">
        Left out of this package
      </p>
      {rows.map(([label, value]) => (
        <p key={label} className="text-sm text-neutral-700">
          {label}: <strong className="tabular-nums">{formatNumber(value)}</strong>
        </p>
      ))}
      {exclusions?.sources_without_redistribution?.map((reason) => (
        <p key={reason} className="text-xs text-amber-800">
          {reason}
        </p>
      ))}
    </div>
  )
}

function BuildForm({ onPublished }) {
  const sources = useApi(() => api.sources({ limit: 100 }), [])
  const [form, setForm] = useState({
    key: '',
    display_name: '',
    version: '1.0.0',
    language: 'en',
    region: '',
    description: '',
  })
  const [sourceIds, setSourceIds] = useState([])
  const [includeSpecies, setIncludeSpecies] = useState(true)
  const [includeClaims, setIncludeClaims] = useState(true)
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  function set(field, value) {
    setForm((current) => ({ ...current, [field]: value }))
  }

  // Which of the listed sources could actually contribute. Shown up front so a
  // thin package is predicted rather than discovered after the build.
  const redistributable = (sources.data?.items || []).filter(
    (s) => s.permission_status === 'redistribution_allowed',
  )

  async function submit(event) {
    event.preventDefault()
    setError(null)
    setResult(null)
    setBusy(true)
    try {
      const body = await api.publishPackage({
        key: form.key.trim(),
        display_name: form.display_name.trim(),
        version: form.version.trim(),
        language: form.language.trim() || 'en',
        ...(form.region.trim() ? { region: form.region.trim() } : {}),
        ...(form.description.trim() ? { description: form.description.trim() } : {}),
        source_ids: sourceIds,
        include_species: includeSpecies,
        include_claims: includeClaims,
      })
      setResult(body)
      onPublished?.()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-5">
      {sources.data && redistributable.length === 0 ? (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <p className="font-semibold">No source has granted redistribution yet.</p>
          <p className="mt-1">
            A package can only contain material from sources with a recorded redistribution
            permission, so a build would come back empty. Record the permission and its legal
            basis first — extraction permission is not enough, because publishing sends the
            content to other people&apos;s devices.
          </p>
        </div>
      ) : null}

      <form className="card" onSubmit={submit}>
        <div className="border-b border-neutral-200 px-5 py-3">
          <h2 className="text-sm font-semibold text-neutral-800">Build and publish</h2>
          <p className="mt-0.5 text-xs text-neutral-500">
            The package is built, validated against its own checksum, stored, and only then
            marked published. A build that produces nothing is refused rather than released.
          </p>
        </div>

        <div className="grid gap-4 p-5 md:grid-cols-2">
          <div>
            <label className="label" htmlFor="pk-key">
              Package key
            </label>
            <input
              id="pk-key"
              className="input font-mono text-xs"
              placeholder="tamil-nadu-paddy"
              value={form.key}
              onChange={(event) => set('key', event.target.value)}
              pattern="[a-z0-9][a-z0-9._\-]*"
              required
            />
            <p className="mt-1 text-xs text-neutral-500">
              Lowercase. Installed copies identify a package by this, so it must not change
              between versions.
            </p>
          </div>
          <div>
            <label className="label" htmlFor="pk-name">
              Display name
            </label>
            <input
              id="pk-name"
              className="input"
              value={form.display_name}
              onChange={(event) => set('display_name', event.target.value)}
              required
            />
          </div>
          <div>
            <label className="label" htmlFor="pk-version">
              Version
            </label>
            <input
              id="pk-version"
              className="input font-mono text-xs"
              value={form.version}
              onChange={(event) => set('version', event.target.value)}
              required
            />
          </div>
          <div>
            <label className="label" htmlFor="pk-language">
              Language
            </label>
            <input
              id="pk-language"
              className="input"
              value={form.language}
              onChange={(event) => set('language', event.target.value)}
            />
          </div>
          <div>
            <label className="label" htmlFor="pk-region">
              Region
            </label>
            <input
              id="pk-region"
              className="input"
              value={form.region}
              onChange={(event) => set('region', event.target.value)}
            />
          </div>
          <div>
            <label className="label" htmlFor="pk-sources">
              Restrict to sources
            </label>
            <select
              id="pk-sources"
              className="input"
              multiple
              size={Math.min(5, Math.max(2, redistributable.length))}
              value={sourceIds}
              onChange={(event) =>
                setSourceIds(Array.from(event.target.selectedOptions, (o) => o.value))
              }
            >
              {redistributable.map((source) => (
                <option key={source.id} value={source.id}>
                  {source.name}
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-neutral-500">
              Leave empty for every source that has granted redistribution. Only those are
              listed.
            </p>
          </div>
          <label className="flex items-center gap-2 text-xs text-neutral-600">
            <input
              type="checkbox"
              checked={includeSpecies}
              onChange={(event) => setIncludeSpecies(event.target.checked)}
            />
            Include the species catalogue
          </label>
          <label className="flex items-center gap-2 text-xs text-neutral-600">
            <input
              type="checkbox"
              checked={includeClaims}
              onChange={(event) => setIncludeClaims(event.target.checked)}
            />
            Include approved claims
          </label>
          <div className="md:col-span-2">
            <label className="label" htmlFor="pk-desc">
              Description
            </label>
            <textarea
              id="pk-desc"
              className="input"
              rows={2}
              value={form.description}
              onChange={(event) => set('description', event.target.value)}
            />
          </div>
        </div>

        {error ? (
          <p className="mx-5 mb-4 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">
            {error}
          </p>
        ) : null}

        <div className="border-t border-neutral-200 px-5 py-3">
          <button
            type="submit"
            className="btn-primary"
            disabled={busy || !form.key.trim() || !form.display_name.trim()}
          >
            {busy ? 'Building…' : 'Build and publish'}
          </button>
        </div>
      </form>

      {result ? (
        <div className="card">
          <div className="border-b border-neutral-200 px-5 py-3">
            <SuccessBanner title={`Published ${result.package_key} ${result.version}`} />
          </div>
          <div className="grid gap-4 p-5 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Documents" value={formatNumber(result.record_count)} />
            <Stat label="Size" value={formatBytes(result.byte_size)} />
            <Stat
              label="Validated"
              value={result.validated ? 'Yes' : 'No'}
              hint="Checked against its own checksum"
            />
            <Stat label="Schema" value={result.schema_version} />
          </div>
          <div className="border-t border-neutral-200 px-5 py-4">
            <ExclusionReport exclusions={result.exclusions} />
          </div>
          <p className="border-t border-neutral-200 px-5 py-2 font-mono text-xs text-neutral-500">
            sha256 {result.checksum_sha256}
          </p>
          <p className="border-t border-amber-200 bg-amber-50 px-5 py-3 text-xs text-amber-900">
            {result.notice}
          </p>
        </div>
      ) : null}
    </div>
  )
}

function VersionsPanel({ reloadToken, onChanged }) {
  const packages = useApi(() => api.packages(), [reloadToken])
  const [notice, setNotice] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  async function withdraw(packageKey, version) {
    const reason = window.prompt(
      `Why is ${packageKey} ${version} being withdrawn? The artefact is kept for the audit trail and simply stops being served.`,
    )
    if (!reason || reason.trim().length < 3) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const body = await api.unpublishPackage(packageKey, {
        version,
        reason: reason.trim(),
      })
      setNotice(body.notice)
      packages.reload()
      onChanged?.()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function rollback(packageKey) {
    const target = window.prompt('Which version should become current again?')
    if (!target) return
    const reason = window.prompt('Why is it being rolled back?')
    if (!reason || reason.trim().length < 3) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const body = await api.rollbackPackage(packageKey, {
        target_version: target.trim(),
        reason: reason.trim(),
      })
      setNotice(body.notice)
      packages.reload()
      onChanged?.()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-5">
      {notice ? <SuccessBanner title={notice} /> : null}
      {error ? <ErrorState error={{ message: error }} /> : null}

      <div className="card">
        <AsyncPanel
          loading={packages.loading}
          error={packages.error}
          data={packages.data}
          isEmpty={(packages.data?.packages?.length ?? 0) === 0}
          onRetry={packages.reload}
          empty={
            <EmptyState
              title="Nothing published yet"
              description="Build a package on the other tab. Packages appear here once a version has been released, and the Android catalogue reads this same list."
            />
          }
        >
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-neutral-200">
              <thead>
                <tr>
                  <th className="th">Package</th>
                  <th className="th">Current version</th>
                  <th className="th">Contents</th>
                  <th className="th">Checksum</th>
                  <th className="th" />
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {packages.data?.packages?.map((pkg) => (
                  <tr key={pkg.package_key}>
                    <td className="td">
                      <span className="block text-sm font-medium text-neutral-800">
                        {pkg.display_name || pkg.package_key}
                      </span>
                      <span className="block font-mono text-xs text-neutral-500">
                        {pkg.package_key}
                      </span>
                      {pkg.published_at ? (
                        <span className="mt-0.5 block text-xs text-neutral-400">
                          {formatDateTime(pkg.published_at)}
                        </span>
                      ) : null}
                    </td>
                    <td className="td font-mono text-xs">{pkg.version || '--'}</td>
                    <td className="td text-xs">
                      {formatNumber(pkg.record_count)} record
                      {pkg.record_count === 1 ? '' : 's'}
                      <span className="block text-neutral-500">
                        {formatBytes(pkg.byte_size)} · {pkg.language}
                        {pkg.region ? ` · ${pkg.region}` : ''}
                      </span>
                    </td>
                    <td className="td font-mono text-xs text-neutral-500">
                      {pkg.checksum_sha256 ? pkg.checksum_sha256.slice(0, 12) : '--'}
                    </td>
                    <td className="td">
                      <div className="flex flex-col gap-1">
                        <button
                          type="button"
                          className="text-xs text-neutral-600 underline"
                          disabled={busy}
                          onClick={() => rollback(pkg.package_key)}
                        >
                          Roll back
                        </button>
                        <button
                          type="button"
                          className="text-xs text-rose-700 underline"
                          disabled={busy || !pkg.version}
                          onClick={() => withdraw(pkg.package_key, pkg.version)}
                        >
                          Withdraw
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </AsyncPanel>
      </div>

      <div className="rounded-lg border border-neutral-200 bg-neutral-50 p-4 text-xs text-neutral-600">
        <p>
          <strong>Withdrawing is not deleting.</strong> The artefact stays in storage so the
          audit trail remains complete; it simply stops being served for download. Rolling back
          does not rebuild anything either — the earlier artefact is still there, so it is a flag
          change, and installed copies pick it up on their next catalogue check.
        </p>
      </div>
    </div>
  )
}

export default function Publishing() {
  const [tab, setTab] = useState('versions')
  const [reloadToken, setReloadToken] = useState(0)

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold tracking-tight text-neutral-900">Publishing</h1>
        <p className="mt-1 max-w-3xl text-sm text-neutral-600">
          Releasing a package is the one action here that puts agricultural knowledge on
          somebody else&apos;s phone. Only approved documents from sources that have granted
          redistribution are included, every build reports what it left out, and a withdrawn
          version is kept for the audit trail rather than deleted.
        </p>
      </header>

      <nav className="flex gap-1 border-b border-neutral-200">
        {[
          ['versions', 'Published versions'],
          ['build', 'Build a package'],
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

      {tab === 'build' ? (
        <BuildForm onPublished={() => setReloadToken((n) => n + 1)} />
      ) : (
        <VersionsPanel
          reloadToken={reloadToken}
          onChanged={() => setReloadToken((n) => n + 1)}
        />
      )}
    </div>
  )
}
