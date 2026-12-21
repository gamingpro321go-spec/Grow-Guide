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
      <div className="flex min-h-screen items-center justify-center text-neutral-500">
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
      // Check the server is listening BEFORE sending the password.
      //
      // A free-tier service spins down when idle, and the first request after
      // that is answered by the platform edge, not the application — with no
      // CORS header, so the browser blocks it and the whole attempt fails. The
      // old behaviour was to send the credentials into that and report
      // "cannot reach the API", which is both unhelpful and wrong: the server
      // was simply asleep.
      //
      // Polling an unauthenticated health endpoint instead means the password
      // is sent exactly once, to a server known to be awake. Retrying the
      // login itself would mean resubmitting a password the user typed once,
      // which is not a decision to make on their behalf.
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
      // An invalid password is reported as exactly that. Everything else says
      // what kind of problem it was, so the two are never confused.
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
    <div className="flex min-h-screen items-center justify-center bg-neutral-50 px-4">
      <div className="w-full max-w-md">
        <div className="mb-6 text-center">
          <h1 className="text-xl font-semibold tracking-tight text-neutral-900">
            GROWGUIDE FOUNDRY
          </h1>
          <p className="mt-1 text-sm text-neutral-500">
            Agricultural knowledge acquisition and verification
          </p>
        </div>

        <form onSubmit={handleSubmit} className="card card-pad space-y-4">
          <div>
            <label className="label" htmlFor="email">
              Email
            </label>
            <input
              id="email"
              type="email"
              autoComplete="username"
              className="input"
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
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>

          {error ? (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
              {error}
            </div>
          ) : null}

          {waking ? (
            <div className="rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-sm text-sky-800">
              Waking the server — attempt {waking.attempt} of {waking.total}. A free
              host takes up to about a minute to start after being idle.
            </div>
          ) : null}

          <button type="submit" className="btn-primary w-full" disabled={submitting}>
            {submitting ? <Spinner /> : null}
            {waking ? 'Waking the server' : submitting ? 'Signing in' : 'Sign in'}
          </button>

          <p className="text-xs text-neutral-500">
            Accounts are created by an administrator with{' '}
            <code className="font-mono">python -m app.cli create-admin</code>. Credentials are
            never stored in this dashboard bundle.
          </p>

          {/* Shown because a dashboard pointed at the wrong API looks
              identical to a dashboard with a broken backend, and that
              ambiguity cost real debugging time. */}
          <p className="text-xs text-neutral-400">
            API: <code className="font-mono">{apiBaseUrl()}</code>
          </p>
        </form>
      </div>
    </div>
  )
}
