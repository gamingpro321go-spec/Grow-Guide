import { useCallback, useEffect, useState } from 'react'

/**
 * Data-fetching hook that surfaces the four states every screen must render:
 * loading, error, empty and success. Nothing is ever shown as a placeholder
 * number while a request is in flight.
 */
export function useApi(fetcher, deps = [], { enabled = true } = {}) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(enabled)
  const [reloadToken, setReloadToken] = useState(0)

  const reload = useCallback(() => setReloadToken((n) => n + 1), [])

  useEffect(() => {
    if (!enabled) {
      setLoading(false)
      return
    }
    let cancelled = false
    setLoading(true)
    setError(null)
    fetcher()
      .then((result) => {
        if (!cancelled) setData(result)
      })
      .catch((err) => {
        if (!cancelled) setError(err)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, reloadToken, enabled])

  return { data, error, loading, reload, setData }
}

export const PERMISSION_LABELS = {
  pending: 'Pending',
  discovery_allowed: 'Discovery allowed',
  extraction_allowed: 'Extraction allowed',
  derivative_use_allowed: 'Derivative use allowed',
  redistribution_allowed: 'Redistribution allowed',
  restricted: 'Restricted',
  rejected: 'Rejected',
}

export const PERMISSION_TONES = {
  pending: 'bg-amber-50 text-amber-700 ring-1 ring-amber-200',
  discovery_allowed: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  extraction_allowed: 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200',
  derivative_use_allowed: 'bg-foundry-100 text-foundry-800 ring-1 ring-foundry-300',
  redistribution_allowed: 'bg-foundry-600 text-white',
  restricted: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
  rejected: 'bg-neutral-200 text-neutral-700',
}

export const STATUS_TONES = {
  completed: 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200',
  running: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  queued: 'bg-neutral-100 text-neutral-600',
  failed: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
  cancelled: 'bg-neutral-200 text-neutral-600',
  blocked_by_permission: 'bg-amber-50 text-amber-800 ring-1 ring-amber-200',
  discovered: 'bg-foundry-50 text-foundry-700 ring-1 ring-foundry-200',
  robots_disallowed: 'bg-amber-50 text-amber-800 ring-1 ring-amber-200',
  out_of_scope: 'bg-neutral-100 text-neutral-600',
  external: 'bg-sky-50 text-sky-700 ring-1 ring-sky-200',
  error: 'bg-rose-50 text-rose-700 ring-1 ring-rose-200',
  extracted: 'bg-foundry-600 text-white',
}

export function humanise(value) {
  if (value === null || value === undefined) return '--'
  return String(value).replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase())
}

export function formatNumber(value) {
  if (value === null || value === undefined) return '--'
  return new Intl.NumberFormat('en-IN').format(value)
}

export function formatDateTime(value) {
  if (!value) return '--'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })
}

export function formatBytes(value) {
  if (value === null || value === undefined) return '--'
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${(value / (1024 * 1024)).toFixed(1)} MB`
}
