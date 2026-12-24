import { useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { ApiError, FailureKind, apiBaseUrl, awaitApiReady } from '../lib/api.js'
import { useAuth } from '../lib/auth.jsx'
import { Spinner } from '../components/States.jsx'

export default function Login() {
  const { user, login, loading } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  const [waking, setWaking] = useState(null)

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner className="h-5 w-5 text-foundry-600" />
      </div>
    )
  }
  if (user) return <Navigate to={location.state?.from || '/'} replace />

  async function handleSubmit(event) {
    event.preventDefault()
    setError(null)
    setSubmitting(true)
    setWaking(null)
    try {
      const ready = await awaitApiReady({
        onAttempt: (attempt, total) =>
          setWaking(attempt === 1 ? null : { attempt, total }),
      })
      setWaking(null)

      if (!ready.awake) {
        setError(
          ready.lastError?.message ||
            `The Foundry API at ${apiBaseUrl()} did not respond.`,
        )
        return
      }

      await login(email.trim(), password)
      navigate(location.state?.from || '/', { replace: true })
    } catch (err) {
      if (err instanceof ApiError && err.kind === FailureKind.INVALID_CREDENTIALS) {
        setError('That email and password combination was not accepted.')
      } else {
        setError(err.message)
      }
    } finally {
      setWaking(null)
      setSubmitting(false)
    }
  }

  return (
    <div className="relative flex min-h-screen items-center justify-center overflow-hidden px-4 py-10">
      {/* Ambient Apple-style floating orbs */}
      <div className="pointer-events-none absolute left-[12%] top-[14%] h-64 w-64 animate-float rounded-full bg-foundry-300/30 blur-3xl" />
      <div
        className="pointer-events-none absolute bottom-[12%] right-[14%] h-72 w-72 animate-float rounded-full bg-sky-300/25 blur-3xl"
        style={{ animationDelay: '-4s' }}
      />

      <div className="relative w-full max-w-[390px] animate-fade-up">
        <div className="mb-6 text-center">
          <div className="mx-auto mb-3.5 flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-foundry-400 to-foundry-700 text-white shadow-glow">
            <svg viewBox="0 0 24 24" className="h-6 w-6" fill="none" stroke="currentColor" strokeWidth="1.9">
              <path d="M4 20c0-8 6-14 16-15 0 10-5 16-13 16H4z" strokeLinejoin="round" />
              <path d="M8 20c2-5 5-8 9-10" strokeLinecap="round" />
            </svg>
          </div>
          <h1 className="text-[22px] font-bold tracking-tight text-neutral-900">
            GrowGuide Foundry
          </h1>
          <p className="mt-1 text-[13px] text-neutral-500">
            Agricultural Knowledge Studio
          </p>
        </div>

        <form
          onSubmit={handleSubmit}
          className="rounded-3xl border border-white/70 bg-white/80 p-6 shadow-apple-lg backdrop-blur-2xl space-y-4"
        >
          <div>
            <label className="label" htmlFor="email">
              Email
            </label>
            <input
              id="email"
              type="email"
              autoComplete="username"
              className="input"
              placeholder="admin@growguide.local"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>
          <div>
            <label className="label" htmlFor="password">
              Password
            </label>
            <input
              id="password"
              type="password"
              autoComplete="current-password"
              className="input"
              placeholder="••••••••"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>

          {error ? (
            <div className="animate-scale-in rounded-xl border border-rose-200/80 bg-rose-50/90 px-3 py-2 text-[12.5px] text-rose-700">
              {error}
            </div>
          ) : null}

          {waking ? (
            <div className="space-y-1.5 rounded-xl border border-sky-200/80 bg-sky-50/90 px-3 py-2.5 text-[12px] text-sky-800">
              <div className="flex items-center justify-between">
                <span className="font-medium">Waking server…</span>
                <span className="font-mono text-[11px]">
                  {waking.attempt}/{waking.total}
                </span>
              </div>
              <div className="h-1 w-full overflow-hidden rounded-full bg-sky-200/60">
                <div
                  className="h-full rounded-full bg-sky-500 transition-all duration-500"
                  style={{ width: `${Math.round((waking.attempt / waking.total) * 100)}%` }}
                />
              </div>
            </div>
          ) : null}

          <button type="submit" className="btn-primary w-full !py-2.5 !text-[13.5px]" disabled={submitting}>
            {submitting ? <Spinner className="h-4 w-4" /> : null}
            {waking ? 'Waking server…' : submitting ? 'Signing in…' : 'Sign in'}
          </button>

          <div className="pt-1 text-center">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-black/[0.06] bg-neutral-100/70 px-2.5 py-1 font-mono text-[10px] text-neutral-500">
              <span className="h-1.5 w-1.5 rounded-full bg-foundry-500" />
              {apiBaseUrl()}
            </span>
          </div>
        </form>
      </div>
    </div>
  )
}
