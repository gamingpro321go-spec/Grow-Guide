# API reference

Base path: `/api/v1`. Interactive docs: `/docs`.

All endpoints require a bearer token except `/health`, `/`, `/auth/login` and
the package distribution endpoints (which serve signed, public artefacts).

## Roles

| Role | May |
|---|---|
| `admin` | everything: sources, permissions, jobs, AI config, publishing |
| `reviewer` | work the review queue (Milestone 4) |
| `subject_matter_reviewer` | additionally approve high-risk veterinary and agro-chemical records |
| `viewer` | read-only |

## Authentication

| Method | Path | Role | Notes |
|---|---|---|---|
| POST | `/auth/login` | — | form-encoded `username`/`password`. Rate limited to 10/min per IP. |
| GET | `/auth/me` | any | current account |
| GET | `/auth/users` | admin | list accounts |
| POST | `/auth/users` | admin | create an account; password policy enforced |

## Sources

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/sources` | any | filters: `permission_status`, `search`, `limit`, `offset` |
| POST | `/sources` | admin | may only set `pending`, `discovery_allowed`, `restricted`, `rejected` |
| GET | `/sources/{id}` | any | includes derived capabilities, gaps, permission history |
| PATCH | `/sources/{id}` | admin | cannot change `permission_status` |
| GET | `/sources/{id}/permissions` | any | full ledger, newest first |
| POST | `/sources/{id}/permissions` | admin | elevated statuses require a basis (422 otherwise) |
| GET | `/sources/{id}/capabilities` | any | the five capabilities with reasons |
| GET | `/sources/permission-model/reference` | any | the status→capability mapping and principles |

## Ingestion

| Method | Path | Role | Notes |
|---|---|---|---|
| POST | `/sources/{id}/discovery` | admin | start a discovery-only audit |
| GET | `/jobs` | any | filters: `source_id`, `status`, `type` |
| GET | `/jobs/{id}` | any | includes the full structured report |
| POST | `/jobs/{id}/run` | admin | run or re-run; 409 if already running |
| GET | `/sources/{id}/pages` | any | URL inventory; filters: `status`, `section`, `is_external`, `search` |
| GET | `/sources/{id}/inventory` | any | the final inventory report, computed from the database |

## Platform

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/overview` | any | live counts plus per-module implementation state |
| GET | `/settings` | any | non-secret runtime config |
| GET | `/audit-logs` | any | append-only trail; filters: `action`, `entity_type` |

## Package distribution (consumed by Android)

| Method | Path | Notes |
|---|---|---|
| GET | `/packages` | packages with a published version |
| GET | `/packages/latest` | latest published version per package |
| GET | `/packages/{id}/manifest` | signed manifest: checksum, signature, compatibility, source and licence manifests |
| GET | `/packages/{id}/download` | artefact (Milestone 5) |
| GET | `/sync/changes` | incremental change feed (Milestone 6) |
| POST | `/sync/acknowledge` | client acknowledges an applied package (Milestone 6) |

Until the package builder exists, the list endpoints return real, empty data
and `download` returns 404. No placeholder artefact is ever served.

## Errors

| Status | Meaning |
|---|---|
| 400 | request blocked by the network safety policy (SSRF guard) |
| 401 | missing, invalid or expired token |
| 403 | role not permitted, or capability not granted (includes `capability` and `permission_status`) |
| 404 | not found |
| 409 | conflict: duplicate source URL, or job already running |
| 422 | validation failure, including a permission grant with no legal basis |
| 429 | rate limit exceeded; `Retry-After` header set |

## Security headers

Every response carries `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and a restrictive
`Content-Security-Policy`. HSTS is added when `ENVIRONMENT=production`.
