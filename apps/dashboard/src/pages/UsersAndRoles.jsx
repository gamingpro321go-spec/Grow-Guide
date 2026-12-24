import { useState } from 'react'
import { api } from '../lib/api.js'
import { formatDateTime, formatNumber, humanise, useApi } from '../lib/useApi.js'
import { AsyncPanel, EmptyState, ErrorState, SuccessBanner } from '../components/States.jsx'

// Every role label, description and capability on this screen comes from
// /users/roles, which is generated from the same table the dependencies
// enforce. Nothing here is hard-coded, so the screen cannot offer a control
// the API will refuse.
//
// Passwords are write-only throughout. Nothing on this page ever displays,
// stores or echoes one, and the field is cleared as soon as it is submitted.

const ROLE_TONES = {
  admin: 'bg-foundry-600 text-white',
  data_collector: 'bg-sky-50 text-sky-800 ring-1 ring-sky-200',
  permission_officer: 'bg-amber-50 text-amber-900 ring-1 ring-amber-200',
  reviewer: 'bg-foundry-50 text-foundry-800 ring-1 ring-foundry-200',
  subject_matter_reviewer: 'bg-foundry-100 text-foundry-900 ring-1 ring-foundry-300',
  publisher: 'bg-neutral-800 text-white',
  viewer: 'bg-neutral-100 text-neutral-700',
}

function RoleBadge({ role }) {
  return (
    <span className={`chip ${ROLE_TONES[role] || 'bg-neutral-100 text-neutral-600'}`}>
      {humanise(role)}
    </span>
  )
}

function MatrixPanel() {
  const { data, error, loading, reload } = useApi(() => api.roleMatrix(), [])

  return (
    <div className="space-y-5">
      <AsyncPanel loading={loading} error={error} data={data} onRetry={reload}>
        <>
          <div className="rounded-lg border border-neutral-200 bg-white p-4">
            <h2 className="text-sm font-semibold text-neutral-800">
              How the roles are separated
            </h2>
            <ul className="mt-2 space-y-1.5 text-sm text-neutral-700">
              {data?.notes?.map((note) => (
                <li key={note} className="flex gap-2">
                  <span aria-hidden className="text-neutral-400">
                    —
                  </span>
                  <span>{note}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="card overflow-x-auto">
            <table className="min-w-full divide-y divide-neutral-200">
              <thead>
                <tr>
                  <th className="th">Role</th>
                  {data?.capabilities?.map((capability) => (
                    <th key={capability.capability} className="th text-center">
                      {humanise(capability.capability)}
                    </th>
                  ))}
                  <th className="th text-right">Accounts</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {data?.roles?.map((role) => (
                  <tr key={role.role}>
                    <td className="td">
                      <RoleBadge role={role.role} />
                      <p className="mt-1.5 max-w-sm text-xs text-neutral-500">
                        {role.description}
                      </p>
                    </td>
                    {data?.capabilities?.map((capability) => {
                      const held = role.capabilities.includes(capability.capability)
                      return (
                        <td key={capability.capability} className="td text-center">
                          <span
                            className={held ? 'text-foundry-700' : 'text-neutral-300'}
                            title={
                              held
                                ? `${humanise(role.role)} holds ${capability.capability}`
                                : `${humanise(role.role)} does not hold ${capability.capability}`
                            }
                          >
                            {held ? '✓' : '·'}
                          </span>
                        </td>
                      )
                    })}
                    <td className="td text-right tabular-nums">{formatNumber(role.users)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="card">
            <div className="border-b border-neutral-200 px-5 py-3">
              <h3 className="text-sm font-semibold text-neutral-800">
                What each capability permits
              </h3>
            </div>
            <ul className="divide-y divide-neutral-100">
              {data?.capabilities?.map((capability) => (
                <li key={capability.capability} className="px-5 py-3">
                  <p className="text-sm font-medium text-neutral-800">
                    {humanise(capability.capability)}
                  </p>
                  <p className="mt-1 text-sm text-neutral-600">{capability.description}</p>
                  <p className="mt-1.5 flex flex-wrap gap-1.5">
                    {capability.roles.map((role) => (
                      <RoleBadge key={role} role={role} />
                    ))}
                  </p>
                </li>
              ))}
            </ul>
          </div>
        </>
      </AsyncPanel>
    </div>
  )
}

function CreateUser({ roles, onDone }) {
  const [open, setOpen] = useState(false)
  const [email, setEmail] = useState('')
  const [fullName, setFullName] = useState('')
  const [role, setRole] = useState('viewer')
  const [qualification, setQualification] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  async function submit(event) {
    event.preventDefault()
    setError(null)
    setBusy(true)
    try {
      await api.createUser({
        email: email.trim(),
        password,
        full_name: fullName.trim() || null,
        role,
        ...(qualification.trim() ? { qualification: qualification.trim() } : {}),
      })
      // Cleared immediately: this value must not linger in component state.
      setPassword('')
      setEmail('')
      setFullName('')
      setQualification('')
      setOpen(false)
      onDone?.()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  if (!open) {
    return (
      <button type="button" className="btn-secondary" onClick={() => setOpen(true)}>
        Add an account
      </button>
    )
  }

  return (
    <form className="card w-full" onSubmit={submit}>
      <div className="border-b border-neutral-200 px-5 py-3">
        <h3 className="text-sm font-semibold text-neutral-800">New account</h3>
        <p className="mt-0.5 text-xs text-neutral-500">
          The password is sent to the server, hashed and discarded. It is never displayed again,
          here or anywhere else — if it is lost, reset it rather than looking it up.
        </p>
      </div>
      <div className="grid gap-4 p-5 md:grid-cols-2">
        <div>
          <label className="label" htmlFor="nu-email">
            Email
          </label>
          <input
            id="nu-email"
            type="email"
            className="input"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
          />
        </div>
        <div>
          <label className="label" htmlFor="nu-name">
            Full name
          </label>
          <input
            id="nu-name"
            className="input"
            value={fullName}
            onChange={(event) => setFullName(event.target.value)}
          />
        </div>
        <div>
          <label className="label" htmlFor="nu-role">
            Role
          </label>
          <select
            id="nu-role"
            className="input"
            value={role}
            onChange={(event) => setRole(event.target.value)}
          >
            {(roles || []).map((entry) => (
              <option key={entry.role} value={entry.role}>
                {entry.label}
              </option>
            ))}
          </select>
          <p className="mt-1 text-xs text-neutral-500">
            {(roles || []).find((entry) => entry.role === role)?.description}
          </p>
        </div>
        <div>
          <label className="label" htmlFor="nu-password">
            Initial password
          </label>
          <input
            id="nu-password"
            type="password"
            className="input"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            minLength={12}
            autoComplete="new-password"
            required
          />
          <p className="mt-1 text-xs text-neutral-500">At least 12 characters.</p>
        </div>
        {role === 'subject_matter_reviewer' ? (
          <div className="md:col-span-2">
            <label className="label" htmlFor="nu-qual">
              Professional qualification
            </label>
            <input
              id="nu-qual"
              className="input"
              placeholder="Registered veterinary practitioner, registration number"
              value={qualification}
              onChange={(event) => setQualification(event.target.value)}
            />
            <p className="mt-1 text-xs text-neutral-500">
              This role approves doses. The qualification is the evidence behind that approval,
              so it is recorded rather than assumed.
            </p>
          </div>
        ) : null}
      </div>
      {error ? (
        <p className="mx-5 mb-4 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>
      ) : null}
      <div className="flex gap-2 border-t border-neutral-200 px-5 py-3">
        <button type="submit" className="btn-primary" disabled={busy}>
          {busy ? 'Creating…' : 'Create account'}
        </button>
        <button
          type="button"
          className="btn-secondary"
          onClick={() => {
            setPassword('')
            setOpen(false)
          }}
        >
          Cancel
        </button>
      </div>
    </form>
  )
}

function AccountsPanel({ roles }) {
  const [roleFilter, setRoleFilter] = useState('')
  const [activeFilter, setActiveFilter] = useState('')
  const [notice, setNotice] = useState(null)
  const [actionError, setActionError] = useState(null)
  const [busy, setBusy] = useState(false)

  const users = useApi(
    () =>
      api.userList({
        ...(roleFilter ? { role: roleFilter } : {}),
        ...(activeFilter ? { is_active: activeFilter === 'yes' } : {}),
      }),
    [roleFilter, activeFilter],
  )

  async function act(fn, message) {
    setActionError(null)
    setNotice(null)
    setBusy(true)
    try {
      await fn()
      setNotice(message)
      users.reload()
    } catch (err) {
      setActionError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function changeRole(user, nextRole) {
    if (nextRole === user.role) return
    const reason = window.prompt(
      `Why is ${user.email} moving from ${humanise(user.role)} to ${humanise(nextRole)}? The reason is recorded in the audit log.`,
    )
    if (!reason || reason.trim().length < 3) return

    let qualification = null
    if (nextRole === 'subject_matter_reviewer' && !user.qualification) {
      qualification = window.prompt(
        'This role approves veterinary and agro-chemical recommendations. Record the professional qualification:',
      )
      if (!qualification || !qualification.trim()) return
    }

    await act(
      () =>
        api.updateUser(user.id, {
          role: nextRole,
          reason: reason.trim(),
          ...(qualification ? { qualification: qualification.trim() } : {}),
        }),
      `${user.email} is now ${humanise(nextRole)}.`,
    )
  }

  async function toggleActive(user) {
    const reason = window.prompt(
      `Why is ${user.email} being ${user.is_active ? 'deactivated' : 'reactivated'}?`,
    )
    if (!reason || reason.trim().length < 3) return
    await act(
      () => api.updateUser(user.id, { is_active: !user.is_active, reason: reason.trim() }),
      `${user.email} ${user.is_active ? 'deactivated' : 'reactivated'}.`,
    )
  }

  async function resetPassword(user) {
    const reason = window.prompt(`Why is ${user.email}'s password being reset?`)
    if (!reason || reason.trim().length < 3) return
    const next = window.prompt(
      'New password (at least 12 characters). It is sent, hashed and discarded — it will not be shown again.',
    )
    if (!next || next.length < 12) return
    await act(
      () => api.resetUserPassword(user.id, { new_password: next, reason: reason.trim() }),
      `Password reset for ${user.email}. The value was not recorded anywhere.`,
    )
  }

  return (
    <div className="space-y-5">
      <div className="card card-pad">
        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <label className="label" htmlFor="u-role">
              Role
            </label>
            <select
              id="u-role"
              className="input"
              value={roleFilter}
              onChange={(event) => setRoleFilter(event.target.value)}
            >
              <option value="">All roles</option>
              {(roles || []).map((entry) => (
                <option key={entry.role} value={entry.role}>
                  {entry.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="label" htmlFor="u-active">
              Status
            </label>
            <select
              id="u-active"
              className="input"
              value={activeFilter}
              onChange={(event) => setActiveFilter(event.target.value)}
            >
              <option value="">All</option>
              <option value="yes">Active</option>
              <option value="no">Deactivated</option>
            </select>
          </div>
        </div>
      </div>

      {users.data?.active_admins === 1 ? (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          There is only <strong>one active administrator</strong>. Deactivating or demoting that
          account is refused, because recovering from having none needs direct database access.
          Promote a second administrator before making any change to it.
        </div>
      ) : null}

      {notice ? <SuccessBanner title={notice} /> : null}
      {actionError ? <ErrorState error={{ message: actionError }} /> : null}

      <div className="card">
        <AsyncPanel
          loading={users.loading}
          error={users.error}
          data={users.data}
          isEmpty={(users.data?.items?.length ?? 0) === 0}
          onRetry={users.reload}
          empty={<EmptyState title="No accounts match these filters" />}
        >
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-neutral-200">
              <thead>
                <tr>
                  <th className="th">Account</th>
                  <th className="th">Role</th>
                  <th className="th">Capabilities</th>
                  <th className="th">Last signed in</th>
                  <th className="th" />
                </tr>
              </thead>
              <tbody className="divide-y divide-neutral-100">
                {users.data?.items?.map((user) => (
                  <tr key={user.id} className={user.is_active ? '' : 'bg-neutral-50'}>
                    <td className="td">
                      <span className="block text-sm font-medium text-neutral-800">
                        {user.email}
                      </span>
                      {user.full_name ? (
                        <span className="block text-xs text-neutral-500">{user.full_name}</span>
                      ) : null}
                      {!user.is_active ? (
                        <span className="mt-1 inline-block chip bg-neutral-200 text-neutral-700">
                          Deactivated
                        </span>
                      ) : null}
                      {user.qualification ? (
                        <span className="mt-1 block text-xs text-neutral-500">
                          {user.qualification}
                        </span>
                      ) : null}
                    </td>
                    <td className="td">
                      <select
                        className="input py-1 text-xs"
                        value={user.role}
                        disabled={busy}
                        onChange={(event) => changeRole(user, event.target.value)}
                      >
                        {(roles || []).map((entry) => (
                          <option key={entry.role} value={entry.role}>
                            {entry.label}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="td">
                      <div className="flex flex-wrap gap-1">
                        {user.capabilities?.map((capability) => (
                          <span
                            key={capability}
                            className="chip bg-neutral-100 text-neutral-600"
                          >
                            {humanise(capability)}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="td text-xs text-neutral-500">
                      {formatDateTime(user.last_login_at)}
                    </td>
                    <td className="td">
                      <div className="flex flex-col gap-1">
                        <button
                          type="button"
                          className="text-xs text-foundry-700 underline"
                          disabled={busy}
                          onClick={() => resetPassword(user)}
                        >
                          Reset password
                        </button>
                        <button
                          type="button"
                          className="text-xs text-neutral-600 underline"
                          disabled={busy}
                          onClick={() => toggleActive(user)}
                        >
                          {user.is_active ? 'Deactivate' : 'Reactivate'}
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
    </div>
  )
}

function PendingApprovalsPanel({ roles, onChanged }) {
  const pending = useApi(() => api.pendingApprovals(), [])
  const [roleByUser, setRoleByUser] = useState({})
  const [busyId, setBusyId] = useState(null)
  const [msg, setMsg] = useState(null)
  const [err, setErr] = useState(null)

  const items = pending.data || []
  if (pending.loading || items.length === 0) return null

  async function approve(user) {
    setBusyId(user.id)
    setErr(null)
    setMsg(null)
    try {
      const role = roleByUser[user.id] || 'viewer'
      await api.approveUser(user.id, role)
      setMsg(`Approved ${user.email} as ${humanise(role)}.`)
      pending.reload()
      onChanged?.()
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusyId(null)
    }
  }

  async function reject(user) {
    setBusyId(user.id)
    setErr(null)
    setMsg(null)
    try {
      await api.rejectUser(user.id)
      setMsg(`Rejected and removed ${user.email}.`)
      pending.reload()
      onChanged?.()
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusyId(null)
    }
  }

  return (
    <section className="card space-y-3 border-amber-200/80 bg-amber-50/70 p-4">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-[13.5px] font-semibold text-amber-900">
            Pending Account Approvals ({items.length})
          </h2>
          <p className="text-[12px] text-amber-800/80">
            New signups waiting for your approval before they can log in.
          </p>
        </div>
      </div>
      {err ? <ErrorState error={err} /> : null}
      {msg ? <SuccessBanner message={msg} /> : null}
      <ul className="space-y-2">
        {items.map((u) => (
          <li
            key={u.id}
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-black/[0.06] bg-white/90 px-3.5 py-2.5"
          >
            <div className="min-w-0">
              <p className="truncate text-[13px] font-semibold text-neutral-900">
                {u.full_name || u.email}
              </p>
              <p className="text-[11.5px] text-neutral-500">
                {u.email} · requested {formatDateTime(u.created_at)}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                className="input !w-auto !py-1.5 text-[12px]"
                value={roleByUser[u.id] || 'viewer'}
                onChange={(e) => setRoleByUser((cur) => ({ ...cur, [u.id]: e.target.value }))}
              >
                {(roles || [{ role: 'viewer' }, { role: 'data_collector' }, { role: 'reviewer' }, { role: 'admin' }]).map((r) => (
                  <option key={r.role} value={r.role}>
                    {humanise(r.role)}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="btn-primary !py-1.5 !text-[12px]"
                disabled={busyId === u.id}
                onClick={() => approve(u)}
              >
                Approve
              </button>
              <button
                type="button"
                className="btn-secondary !py-1.5 !text-[12px]"
                disabled={busyId === u.id}
                onClick={() => reject(u)}
              >
                Reject
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}

function TotpSecurityPanel() {
  const status = useApi(() => api.totpStatus(), [])
  const [setupData, setSetupData] = useState(null)
  const [code, setCode] = useState('')
  const [msg, setMsg] = useState(null)
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)

  async function startSetup() {
    setErr(null)
    setMsg(null)
    setBusy(true)
    try {
      const res = await api.totpSetup()
      setSetupData(res)
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function confirmEnable(e) {
    e.preventDefault()
    setErr(null)
    setMsg(null)
    setBusy(true)
    try {
      await api.totpEnable(code.trim())
      setMsg('TOTP authenticator enabled! You can now use it to reset forgotten passwords.')
      setSetupData(null)
      setCode('')
      status.reload()
    } catch (e2) {
      setErr(e2.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card space-y-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-[13.5px] font-semibold text-neutral-900">
            My TOTP Authenticator (for Forgot Password)
          </h2>
          <p className="text-[12px] text-neutral-500">
            Status:{' '}
            <strong className={status.data?.enabled ? 'text-foundry-700' : 'text-amber-700'}>
              {status.data?.enabled ? 'Enabled' : 'Not set up yet'}
            </strong>
          </p>
        </div>
        <button type="button" className="btn-secondary !py-1.5 !text-[12px]" onClick={startSetup} disabled={busy}>
          {status.data?.enabled ? 'Rotate TOTP secret' : 'Set up TOTP'}
        </button>
      </div>
      {err ? <ErrorState error={err} /> : null}
      {msg ? <SuccessBanner message={msg} /> : null}
      {setupData ? (
        <form onSubmit={confirmEnable} className="space-y-3 rounded-xl border border-foundry-200/80 bg-foundry-50/70 p-3.5">
          <p className="text-[12px] text-neutral-700">
            Add this secret key in Google Authenticator, Apple Passwords, or Authy:
          </p>
          <p className="select-all rounded-lg border border-black/[0.08] bg-white px-3 py-2 font-mono text-[13px] font-semibold tracking-wider text-neutral-900">
            {setupData.secret}
          </p>
          <p className="break-all font-mono text-[10.5px] text-neutral-500">
            {setupData.otpauth_uri}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              inputMode="numeric"
              maxLength={6}
              placeholder="6-digit code"
              className="input !w-36 font-mono tracking-[0.2em]"
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
              required
            />
            <button type="submit" className="btn-primary !py-2 !text-[12.5px]" disabled={busy}>
              Verify &amp; Enable
            </button>
          </div>
        </form>
      ) : null}
    </section>
  )
}

export default function UsersAndRoles() {
  const [tab, setTab] = useState('accounts')
  const matrix = useApi(() => api.roleMatrix(), [])

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-neutral-900">
            Users and Roles
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-neutral-600">
            Approve new signup requests, assign roles, create accounts directly, and configure TOTP
            authenticator recovery.
          </p>
        </div>
        <CreateUser roles={matrix.data?.roles} onDone={() => matrix.reload()} />
      </header>

      <PendingApprovalsPanel roles={matrix.data?.roles} onChanged={() => matrix.reload()} />
      <TotpSecurityPanel />

      <nav className="flex gap-1 border-b border-neutral-200">
        {[
          ['accounts', 'Accounts'],
          ['matrix', 'Role matrix'],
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

      {tab === 'accounts' ? <AccountsPanel roles={matrix.data?.roles} /> : null}
      {tab === 'matrix' ? <MatrixPanel /> : null}
    </div>
  )
}
