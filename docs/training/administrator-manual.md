# Administrator handbook

## First hour

1. Sign in at the dashboard. The login screen prints the API address it is
   using — confirm it reads `growguide-api-9fii.onrender.com`.
2. Open **Overview** and read the live counts.
3. Open **Users and Roles** and create a named account for every person.
4. Open **System Settings** and confirm environment `production` and dialect
   `postgresql`.
5. Open **AI Configuration** and see which providers are configured.

Then stop using the admin account for daily work.

## The seven roles

| Role | Holds | Notably lacks |
|---|---|---|
| `admin` | accounts, roles, configuration | **high-risk approval** |
| `data_collector` | collection | recording permissions |
| `permission_officer` | recording permissions | approving content |
| `reviewer` | ordinary approval | high-risk approval |
| `subject_matter_reviewer` | **high-risk approval** | administration |
| `publisher` | packaging and publishing | approval |
| `viewer` | reading | everything else |

The admin role lacking high-risk approval is deliberate, not an oversight.

## Cold starts

The backend runs on a free tier that sleeps when idle. The first request after
a quiet period takes up to about a minute, and the login screen shows "Waking
the server — attempt 2 of 4" while it polls. This is normal.

A free uptime monitor polling `/health` every ten minutes removes the wait
entirely and stays within the free tier.

## Health

`/health` reports the process. `/health/ready` reports the database and
storage separately. **A 200 from `/health` is not proof the database works** —
check readiness when diagnosing.

## Secrets

System Settings reports whether a credential is configured, never its value.
Keep it that way. `ADMIN_PASSWORD.txt` is git-ignored and must stay so.

When sharing screenshots, redact: email addresses, the database connection
string, the Supabase project reference, pooler hostnames, IP addresses in audit
logs. The build script `docs/training/build/` does this automatically; a manual
screenshot does not.

## Audit

Audit Logs record who did what, including **refusals**. A permission refusal
being audited is what lets you prove, later, that something was not collected.
