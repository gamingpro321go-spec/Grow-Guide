import { useEffect, useState } from 'react'
import { api } from '../lib/api.js'
import { useAuth } from '../lib/auth.jsx'
import { humanise, useApi } from '../lib/useApi.js'
import { AsyncPanel, ErrorState, SuccessBanner } from '../components/States.jsx'

function Row({ label, value, mono }) {
  return (
    <div>
      <dt className="text-xs uppercase tracking-wide text-neutral-500">{label}</dt>
      <dd className={`text-neutral-800 ${mono ? 'font-mono text-xs' : ''}`}>{value ?? '--'}</dd>
    </div>
  )
}

export default function AiConfiguration() {
  const { isAdmin } = useAuth()
  const [refreshing, setRefreshing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState(null)
  const [saveSuccess, setSaveSuccess] = useState(null)
  const { data, error, loading, reload } = useApi(() => api.aiConfiguration(), [])

  const [form, setForm] = useState({
    provider: 'gemini',
    google_api_key: '',
    gemini_model: 'gemini-3.5-flash',
    openai_api_key: '',
    openai_base_url: 'https://api.openai.com/v1',
    openai_model: 'gpt-4o-mini',
    anthropic_api_key: '',
    anthropic_model: 'claude-3-5-sonnet-latest',
    ollama_base_url: 'http://localhost:11434',
    ollama_model: 'llama3.2',
  })

  useEffect(() => {
    if (!data) return
    setForm((cur) => ({
      ...cur,
      provider: data.provider && data.provider !== 'none' ? data.provider : 'gemini',
      gemini_model: data.gemini_model || cur.gemini_model,
      openai_base_url: data.openai_base_url || cur.openai_base_url,
      openai_model: data.openai_model || cur.openai_model,
      anthropic_model: data.anthropic_model || cur.anthropic_model,
    }))
  }, [data])

  function set(field, value) {
    setForm((cur) => ({ ...cur, [field]: value }))
  }

  async function reprobe() {
    setRefreshing(true)
    try {
      await api.aiConfiguration({ refresh: true })
      reload()
    } finally {
      setRefreshing(false)
    }
  }

  async function save(e) {
    e.preventDefault()
    setSaveError(null)
    setSaveSuccess(null)
    setSaving(true)
    try {
      const payload = { provider: form.provider }
      if (form.google_api_key.trim()) payload.google_api_key = form.google_api_key.trim()
      if (form.gemini_model.trim()) payload.gemini_model = form.gemini_model.trim()
      if (form.openai_api_key.trim()) payload.openai_api_key = form.openai_api_key.trim()
      if (form.openai_base_url.trim()) payload.openai_base_url = form.openai_base_url.trim()
      if (form.openai_model.trim()) payload.openai_model = form.openai_model.trim()
      if (form.anthropic_api_key.trim()) payload.anthropic_api_key = form.anthropic_api_key.trim()
      if (form.anthropic_model.trim()) payload.anthropic_model = form.anthropic_model.trim()
      if (form.ollama_base_url.trim()) payload.ollama_base_url = form.ollama_base_url.trim()
      if (form.ollama_model.trim()) payload.ollama_model = form.ollama_model.trim()

      await api.saveAiConfiguration(payload)
      setForm((cur) => ({
        ...cur,
        google_api_key: '',
        openai_api_key: '',
        anthropic_api_key: '',
      }))
      setSaveSuccess(`Saved ${humanise(form.provider)} settings. Active immediately for extraction and Q&A.`)
      reload()
    } catch (err) {
      setSaveError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function removeKey(provider) {
    setSaveError(null)
    setSaveSuccess(null)
    try {
      await api.deleteAiKey(provider)
      setSaveSuccess(`Removed saved API key for ${humanise(provider)}.`)
      reload()
    } catch (err) {
      setSaveError(err.message)
    }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-neutral-900">
            AI Configuration &amp; API Keys
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-neutral-600">
            Plug in a Gemini, OpenAI (or compatible), or Claude API key to power AI-assisted
            knowledge extraction and Q&amp;A. Keys are stored server-side and never echoed back.
          </p>
        </div>
        <button type="button" className="btn-secondary" onClick={reprobe} disabled={refreshing}>
          {refreshing ? 'Probing…' : 'Re-probe'}
        </button>
      </header>

      <AsyncPanel loading={loading} error={error} data={data} onRetry={reload}>
        <>
          <div
            className={`rounded-lg border p-4 ${
              data?.available
                ? 'border-foundry-200 bg-foundry-50'
                : 'border-amber-200 bg-amber-50'
            }`}
          >
            <p
              className={`text-sm font-semibold ${
                data?.available ? 'text-foundry-900' : 'text-amber-900'
              }`}
            >
              Active Provider: {humanise(data?.provider)} {data?.model ? `(${data.model})` : ''} —{' '}
              {data?.available ? 'Ready' : 'Not Connected'}
            </p>
            <p
              className={`mt-1 text-sm ${
                data?.available ? 'text-foundry-800' : 'text-amber-800'
              }`}
            >
              {data?.detail}
            </p>
          </div>

          {isAdmin ? (
            <form onSubmit={save} className="card space-y-4 p-5">
              <div>
                <h2 className="text-sm font-semibold text-neutral-800">Configure AI API Key</h2>
                <p className="mt-0.5 text-xs text-neutral-500">
                  Leave a key field blank to keep the currently saved key. Changes apply immediately.
                </p>
              </div>

              {saveError ? <ErrorState error={saveError} /> : null}
              {saveSuccess ? <SuccessBanner message={saveSuccess} /> : null}

              <div className="grid gap-4 sm:grid-cols-2">
                <label className="block">
                  <span className="label">Active provider</span>
                  <select
                    className="input mt-1"
                    value={form.provider}
                    onChange={(e) => set('provider', e.target.value)}
                  >
                    <option value="gemini">Google Gemini (recommended)</option>
                    <option value="openai">OpenAI / OpenAI-Compatible (Groq, OpenRouter, etc.)</option>
                    <option value="claude">Anthropic Claude</option>
                    <option value="ollama">Local Ollama</option>
                    <option value="none">Disabled (Rules-only extraction)</option>
                  </select>
                </label>
              </div>

              {form.provider === 'gemini' ? (
                <div className="grid gap-4 sm:grid-cols-2">
                  <label className="block">
                    <span className="label">
                      Gemini API Key {data?.google_key_configured ? '(saved — paste to replace)' : ''}
                    </span>
                    <input
                      type="password"
                      className="input mt-1 font-mono"
                      placeholder="AIza..."
                      value={form.google_api_key}
                      onChange={(e) => set('google_api_key', e.target.value)}
                    />
                  </label>
                  <label className="block">
                    <span className="label">Model</span>
                    <input
                      list="gemini-models"
                      className="input mt-1 font-mono"
                      value={form.gemini_model}
                      onChange={(e) => set('gemini_model', e.target.value)}
                    />
                    <datalist id="gemini-models">
                      <option value="gemini-3.5-flash" />
                      <option value="gemini-3.5-pro" />
                      <option value="gemini-2.5-flash" />
                      <option value="gemini-2.5-pro" />
                    </datalist>
                  </label>
                </div>
              ) : null}

              {form.provider === 'openai' ? (
                <div className="grid gap-4 sm:grid-cols-3">
                  <label className="block">
                    <span className="label">
                      API Key {data?.openai_key_configured ? '(saved — paste to replace)' : ''}
                    </span>
                    <input
                      type="password"
                      className="input mt-1 font-mono"
                      placeholder="sk-..."
                      value={form.openai_api_key}
                      onChange={(e) => set('openai_api_key', e.target.value)}
                    />
                  </label>
                  <label className="block">
                    <span className="label">Base URL</span>
                    <input
                      className="input mt-1 font-mono"
                      value={form.openai_base_url}
                      onChange={(e) => set('openai_base_url', e.target.value)}
                    />
                  </label>
                  <label className="block">
                    <span className="label">Model</span>
                    <input
                      className="input mt-1 font-mono"
                      value={form.openai_model}
                      onChange={(e) => set('openai_model', e.target.value)}
                    />
                  </label>
                </div>
              ) : null}

              {form.provider === 'claude' ? (
                <div className="grid gap-4 sm:grid-cols-2">
                  <label className="block">
                    <span className="label">
                      Anthropic API Key {data?.anthropic_key_configured ? '(saved — paste to replace)' : ''}
                    </span>
                    <input
                      type="password"
                      className="input mt-1 font-mono"
                      placeholder="sk-ant-..."
                      value={form.anthropic_api_key}
                      onChange={(e) => set('anthropic_api_key', e.target.value)}
                    />
                  </label>
                  <label className="block">
                    <span className="label">Model</span>
                    <input
                      className="input mt-1 font-mono"
                      value={form.anthropic_model}
                      onChange={(e) => set('anthropic_model', e.target.value)}
                    />
                  </label>
                </div>
              ) : null}

              {form.provider === 'ollama' ? (
                <div className="grid gap-4 sm:grid-cols-2">
                  <label className="block">
                    <span className="label">Ollama Base URL</span>
                    <input
                      className="input mt-1 font-mono"
                      value={form.ollama_base_url}
                      onChange={(e) => set('ollama_base_url', e.target.value)}
                    />
                  </label>
                  <label className="block">
                    <span className="label">Model</span>
                    <input
                      className="input mt-1 font-mono"
                      value={form.ollama_model}
                      onChange={(e) => set('ollama_model', e.target.value)}
                    />
                  </label>
                </div>
              ) : null}

              <div className="flex flex-wrap items-center gap-3 pt-1">
                <button type="submit" className="btn-primary" disabled={saving}>
                  {saving ? 'Saving…' : 'Save AI Settings'}
                </button>
                {data?.google_key_configured ? (
                  <button type="button" className="btn-secondary" onClick={() => removeKey('gemini')}>
                    Remove Gemini key
                  </button>
                ) : null}
                {data?.openai_key_configured ? (
                  <button type="button" className="btn-secondary" onClick={() => removeKey('openai')}>
                    Remove OpenAI key
                  </button>
                ) : null}
                {data?.anthropic_key_configured ? (
                  <button type="button" className="btn-secondary" onClick={() => removeKey('claude')}>
                    Remove Claude key
                  </button>
                ) : null}
              </div>
            </form>
          ) : null}

          <div className="card">
            <div className="border-b border-neutral-200 px-5 py-3">
              <h2 className="text-sm font-semibold text-neutral-800">Effective settings</h2>
            </div>
            <dl className="grid gap-x-6 gap-y-3 px-5 py-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
              <Row label="Provider" value={humanise(data?.provider)} />
              <Row label="Model" value={data?.model} mono />
              <Row
                label="Open Knowledge Mode"
                value={data?.open_extraction_mode ? 'Enabled' : 'Strict licensing'}
              />
              <Row label="Reachable" value={data?.available ? 'Yes' : 'No'} />
            </dl>
          </div>
        </>
      </AsyncPanel>
    </div>
  )
}
