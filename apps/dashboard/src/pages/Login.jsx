import { useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { ApiError, FailureKind, api, apiBaseUrl, awaitApiReady } from '../lib/api.js'
import { useAuth } from '../lib/auth.jsx'
import { Spinner } from '../components/States.jsx'
import { FullPageLoader } from '../components/PageStates.jsx'

export default function Login() {
  const { user, login, loading } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()

  // 'signin' | 'signup' | 'forgot'
  const [mode, setMode] = useState('signin')
  const [email, setEmail] = useState('')
  const [fullName, setFullName] = useState('')
  const [password, setPassword] = useState('')
  const [totpCode, setTotpCode] = useState('')
  const [remember, setRemember] = useState(true)
  const [error, setError] = useState(null)
  const [success, setSuccess] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  const [waking, setWaking] = useState(null)
  const [signupTotp, setSignupTotp] = useState(null)
  const [copied, setCopied] = useState(false)

  if (loading) return <FullPageLoader label="Opening the gate" />
  if (user) return <Navigate to={location.state?.from || '/'} replace />

  function switchMode(next) {
    setMode(next)
    setError(null)
    setSuccess(null)
    setPassword('')
    setTotpCode('')
    setSignupTotp(null)
    setCopied(false)
  }

  async function ensureAwake() {
    const ready = await awaitApiReady({
      onAttempt: (attempt, total) => setWaking(attempt === 1 ? null : { attempt, total }),
    })
    setWaking(null)
    if (!ready.awake) {
      throw new Error(
        ready.lastError?.message || `The Foundry API at ${apiBaseUrl()} did not respond.`,
      )
    }
  }

  async function handleSubmit(event) {
    event.preventDefault()
    setError(null)
    setSuccess(null)
    setSubmitting(true)
    setWaking(null)
    try {
      await ensureAwake()

      if (mode === 'signin') {
        await login(email.trim(), password)
        navigate(location.state?.from || '/', { replace: true })
        return
      }

      if (mode === 'signup') {
        if (signupTotp) {
          const v = await api.signupVerifyTotp({
            email: signupTotp.email,
            code: totpCode.trim(),
          })
          setSuccess(
            v?.message ||
              'TOTP authenticator verified! Your account is waiting for administrator approval.',
          )
          setSignupTotp(null)
          setTotpCode('')
          return
        }
        const res = await api.signup({
          email: email.trim(),
          full_name: fullName.trim() || null,
          password,
        })
        if (res?.totp_secret) {
          setSignupTotp({
            email: res.email || email.trim(),
            secret: res.totp_secret,
            otpauth_uri: res.otpauth_uri,
          })
        }
        setSuccess(
          res?.message ||
            'Account created! Add the TOTP secret below to your authenticator app, then wait for administrator approval.',
        )
        setPassword('')
        return
      }

      if (mode === 'forgot') {
        const res = await api.resetPasswordTotp({
          email: email.trim(),
          totp_code: totpCode.trim(),
          new_password: password,
        })
        setSuccess(res?.message || 'Password updated! You can now sign in.')
        setMode('signin')
        setPassword('')
        setTotpCode('')
      }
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
      {/* The farm at the gate: sky, low sun, fields running to the horizon. */}
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-sky-50 via-foundry-50/60 to-soil-50" />
      <div className="pointer-events-none absolute -left-10 top-[8%] h-56 w-56 animate-float rounded-full bg-harvest-200/45 blur-3xl" />
      <div
        className="pointer-events-none absolute bottom-[22%] right-[10%] h-72 w-72 animate-float rounded-full bg-foundry-300/25 blur-3xl"
        style={{ animationDelay: '-4s' }}
      />
      <svg
        viewBox="0 0 1200 240"
        preserveAspectRatio="none"
        className="pointer-events-none absolute inset-x-0 bottom-0 h-56 w-full sm:h-72"
        role="presentation"
        aria-hidden="true"
      >
        <path d="M0 96 Q 200 48 420 86 T 820 72 T 1200 104 V240 H0 Z" fill="#b7e0c5" fillOpacity="0.55" />
        <path d="M0 132 Q 260 96 540 126 T 1000 118 T 1200 140 V240 H0 Z" fill="#86c89e" fillOpacity="0.5" />
        <path d="M0 168 Q 300 142 620 164 T 1200 158 V240 H0 Z" fill="#53aa74" fillOpacity="0.38" />
      </svg>

      <div className="relative z-10 w-full max-w-[405px] animate-fade-up">
        <div className="mb-5 text-center">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-foundry-400 to-foundry-700 text-white shadow-glow">
            <svg viewBox="0 0 24 24" className="h-6 w-6" fill="none" stroke="currentColor" strokeWidth="1.9">
              <path d="M4 20c0-8 6-14 16-15 0 10-5 16-13 16H4z" strokeLinejoin="round" />
              <path d="M8 20c2-5 5-8 9-10" strokeLinecap="round" />
            </svg>
          </div>
          <h1 className="text-[22px] font-bold tracking-tight text-neutral-900">
            GrowGuide Foundry
          </h1>
          <p className="mt-0.5 text-[13px] text-neutral-500">Agricultural Knowledge Studio</p>
        </div>

        <form
          onSubmit={handleSubmit}
          className="space-y-4 rounded-3xl border border-white/70 bg-white/80 p-6 shadow-apple-lg backdrop-blur-2xl"
        >
          {/* Apple segmented control */}
          {mode !== 'forgot' ? (
            <div className="grid grid-cols-2 rounded-xl bg-soil-900/5 p-1">
              <button
                type="button"
                onClick={() => switchMode('signin')}
                className={`rounded-lg py-1.5 text-[12.5px] font-semibold transition-all duration-150 ${
                  mode === 'signin'
                    ? 'bg-white text-neutral-900 shadow-apple-pill'
                    : 'text-neutral-500 hover:text-neutral-800'
                }`}
              >
                Sign in
              </button>
              <button
                type="button"
                onClick={() => switchMode('signup')}
                className={`rounded-lg py-1.5 text-[12.5px] font-semibold transition-all duration-150 ${
                  mode === 'signup'
                    ? 'bg-white text-neutral-900 shadow-apple-pill'
                    : 'text-neutral-500 hover:text-neutral-800'
                }`}
              >
                Create account
              </button>
            </div>
          ) : (
            <div className="flex items-center justify-between">
              <div>
                <p className="text-[14px] font-semibold text-neutral-900">Reset with TOTP</p>
                <p className="text-[11.5px] text-neutral-500">
                  Enter the 6-digit code from your authenticator app
                </p>
              </div>
              <button
                type="button"
                onClick={() => switchMode('signin')}
                className="text-[12px] font-medium text-foundry-700 hover:underline"
              >
                Back
              </button>
            </div>
          )}

          {mode === 'signup' && signupTotp ? (
            <div className="space-y-3 rounded-2xl border border-foundry-200/80 bg-foundry-50/75 p-4">
              <div>
                <p className="text-[13px] font-semibold text-foundry-900">
                  Step 2: Set up TOTP Authenticator
                </p>
                <p className="mt-0.5 text-[11.5px] text-foundry-800/80">
                  Add this key to Google Authenticator, Apple Passwords, or Authy (used for password resets).
                </p>
              </div>
              <div className="flex items-center gap-2">
                <code className="flex-1 select-all truncate rounded-xl border border-black/[0.08] bg-white px-3 py-2 font-mono text-[12.5px] font-semibold tracking-wider text-neutral-900">
                  {signupTotp.secret}
                </code>
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard?.writeText(signupTotp.secret)
                    setCopied(true)
                    setTimeout(() => setCopied(false), 1800)
                  }}
                  className="btn-secondary !py-2 !text-[11.5px]"
                >
                  {copied ? 'Copied!' : 'Copy'}
                </button>
              </div>
              <a
                href={signupTotp.otpauth_uri}
                className="inline-block text-[11.5px] font-medium text-foundry-700 underline"
              >
                Open in authenticator app
              </a>
              <div>
                <label className="label" htmlFor="signup-totp">
                  Enter 6-digit code to verify
                </label>
                <input
                  id="signup-totp"
                  type="text"
                  inputMode="numeric"
                  maxLength={6}
                  className="input font-mono tracking-[0.25em]"
                  placeholder="123456"
                  value={totpCode}
                  onChange={(e) => setTotpCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                  required
                />
              </div>
            </div>
          ) : (
            <>
              {mode === 'signup' ? (
                <div>
                  <label className="label" htmlFor="fullName">
                    Full name
                  </label>
                  <input
                    id="fullName"
                    type="text"
                    className="input"
                    placeholder="Your name"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                  />
                </div>
              ) : null}

              <div>
                <label className="label" htmlFor="email">
                  Email
                </label>
                <input
                  id="email"
                  type="email"
                  autoComplete="username"
                  className="input"
                  placeholder="name@growguide.local"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                />
              </div>

              {mode === 'forgot' ? (
                <div>
                  <label className="label" htmlFor="totp">
                    6-digit TOTP Code
                  </label>
                  <input
                    id="totp"
                    type="text"
                    inputMode="numeric"
                    maxLength={6}
                    className="input font-mono tracking-[0.25em]"
                    placeholder="123456"
                    value={totpCode}
                    onChange={(e) => setTotpCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                    required
                  />
                </div>
              ) : null}

              <div>
                <div className="flex items-center justify-between">
                  <label className="label" htmlFor="password">
                    {mode === 'forgot' ? 'New password' : 'Password'}
                  </label>
                  {mode === 'signin' ? (
                    <button
                      type="button"
                      onClick={() => switchMode('forgot')}
                      className="mb-1.5 text-[11px] font-medium text-foundry-700 hover:underline"
                    >
                      Forgot password?
                    </button>
                  ) : null}
                </div>
                <input
                  id="password"
                  type="password"
                  autoComplete={mode === 'signin' ? 'current-password' : 'new-password'}
                  className="input"
                  placeholder={mode === 'signin' ? '••••••••' : 'At least 10 characters'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
              </div>
            </>
          )}

          {mode === 'signin' ? (
            <label className="flex cursor-pointer items-center gap-2 text-[12px] text-neutral-600">
              <input
                type="checkbox"
                checked={remember}
                onChange={(e) => setRemember(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-neutral-300 text-foundry-600 focus:ring-foundry-500"
              />
              Keep me signed in on this device (30 days)
            </label>
          ) : null}

          {mode === 'signup' ? (
            <p className="rounded-xl border border-amber-200/80 bg-amber-50/85 px-3 py-2 text-[11.5px] text-amber-800">
              New accounts require administrator approval before you can sign in.
            </p>
          ) : null}

          {error ? (
            <div className="animate-scale-in rounded-xl border border-rose-200/80 bg-rose-50/90 px-3 py-2 text-[12.5px] text-rose-700">
              {error}
            </div>
          ) : null}

          {success ? (
            <div className="animate-scale-in rounded-xl border border-foundry-200/80 bg-foundry-50/90 px-3 py-2 text-[12.5px] text-foundry-800">
              {success}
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

          <button
            type="submit"
            className="btn-primary w-full !py-2.5 !text-[13.5px]"
            disabled={submitting}
          >
            {submitting ? <Spinner className="h-4 w-4" /> : null}
            {waking
              ? 'Waking server…'
              : submitting
                ? 'Working…'
                : mode === 'signin'
                  ? 'Sign in'
                  : mode === 'signup'
                    ? signupTotp
                      ? 'Verify TOTP Code'
                      : 'Create Account & Set Up TOTP'
                    : 'Reset Password with TOTP'}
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
