import { useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { apiBaseUrl } from '../lib/api.js'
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
    try {
      await login(email.trim(), password)
      navigate(location.state?.from || '/', { replace: true })
    } catch (err) {
      setError(err.message)
    } finally {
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

          <button type="submit" className="btn-primary w-full" disabled={submitting}>
            {submitting ? <Spinner /> : null}
            {submitting ? 'Signing in' : 'Sign in'}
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
