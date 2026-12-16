"""Connectivity and configuration checks.

Two separate questions are answered here:

* :func:`database_health` / :func:`storage_health` -- can the process actually
  reach its database and its object storage right now?
* :func:`configuration_report` -- is every environment variable this
  deployment needs actually set?

Nothing in this module returns a secret. A credential is reported only as
``configured: true|false``, and the few values that are echoed (the database
host, the Supabase project URL) are scrubbed of any embedded password first.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.storage import StorageError, get_backend
from app.storage.buckets import BUCKET_POLICIES


def redact_url(url: str | None) -> str | None:
    """Return ``url`` with any embedded credential replaced.

    A PostgreSQL URL normally carries ``user:password@host``. The password is
    the part that must never be logged or returned, so it is replaced rather
    than the whole URL being withheld -- knowing which host you are pointed at
    is exactly what makes a connection failure diagnosable.
    """
    if not url:
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return "(unparseable)"
    if not parts.netloc:
        return url
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    if parts.username:
        host = f"{parts.username}:***@{host}"
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


@dataclass
class CheckResult:
    """One component's health."""

    component: str
    ok: bool
    detail: str
    latency_ms: int | None = None
    info: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "component": self.component,
            "ok": self.ok,
            "detail": self.detail,
            "latency_ms": self.latency_ms,
            **({"info": self.info} if self.info else {}),
        }


def database_health(db: Session) -> CheckResult:
    """Round-trip a trivial query to prove the connection really works.

    ``SELECT 1`` rather than inspecting the pool: a pooled connection can look
    healthy while the server behind it is gone, which is exactly the failure
    a Supabase session-pooler deployment needs to detect.
    """
    started = time.perf_counter()
    dialect = db.get_bind().dialect.name
    try:
        db.execute(text("SELECT 1")).scalar_one()
    except SQLAlchemyError as exc:
        return CheckResult(
            component="database",
            ok=False,
            detail=f"{type(exc).__name__}: query failed",
            latency_ms=int((time.perf_counter() - started) * 1000),
            info={"dialect": dialect, "url": redact_url(settings.database_url)},
        )

    info: dict[str, Any] = {
        "dialect": dialect,
        "url": redact_url(settings.database_url),
        "is_sqlite": settings.is_sqlite,
    }
    if dialect == "postgresql":
        try:
            version = db.execute(text("SHOW server_version")).scalar_one()
            info["server_version"] = str(version)
        except SQLAlchemyError:
            # Not fatal: the round-trip above already proved connectivity.
            info["server_version"] = "unavailable"
        # Supabase's session pooler is what the app connects through in
        # production; naming it makes a misconfigured direct connection obvious.
        host = urlsplit(settings.database_url).hostname or ""
        info["via_supabase_pooler"] = "pooler.supabase.com" in host
    return CheckResult(
        component="database",
        ok=True,
        detail=f"Connected ({dialect})",
        latency_ms=int((time.perf_counter() - started) * 1000),
        info=info,
    )


def storage_health() -> CheckResult:
    """Probe the configured storage backend and verify every bucket."""
    started = time.perf_counter()
    try:
        backend = get_backend()
    except StorageError as exc:
        return CheckResult(
            component="storage",
            ok=False,
            detail=str(exc),
            latency_ms=int((time.perf_counter() - started) * 1000),
            info={"backend": settings.storage_backend},
        )

    try:
        health = backend.health()
    except StorageError as exc:
        return CheckResult(
            component="storage",
            ok=False,
            detail=str(exc),
            latency_ms=int((time.perf_counter() - started) * 1000),
            info={"backend": backend.name},
        )

    expected = {bucket.value for bucket in BUCKET_POLICIES}
    missing = sorted(
        name for name in expected if not health.buckets.get(name, {}).get("exists")
    )
    public = sorted(
        name for name, info in health.buckets.items() if info.get("public")
    )

    # A declared ceiling that is LOOSER than the bucket's own limit would let
    # an upload pass local validation and then be refused by the provider,
    # turning a clear client error into an upstream failure. Reported as drift
    # rather than silently tolerated.
    size_drift: list[str] = []
    for bucket, policy in BUCKET_POLICIES.items():
        live_limit = (health.buckets.get(bucket.value) or {}).get("file_size_limit")
        if isinstance(live_limit, int) and live_limit > 0 and policy.max_bytes > live_limit:
            size_drift.append(
                f"{bucket.value}: policy allows {policy.max_bytes} bytes but the "
                f"bucket is capped at {live_limit}"
            )

    problems = []
    if not health.reachable:
        problems.append("storage endpoint unreachable")
    if missing:
        problems.append(f"missing buckets: {', '.join(missing)}")
    if public:
        # A public bucket is a security failure, not a warning.
        problems.append(f"buckets are PUBLIC and must not be: {', '.join(public)}")

    return CheckResult(
        component="storage",
        ok=not problems,
        detail="; ".join(problems) if problems else health.detail,
        latency_ms=int((time.perf_counter() - started) * 1000),
        info={
            "backend": health.backend,
            "buckets": health.buckets,
            "expected_buckets": sorted(expected),
            "missing_buckets": missing,
            "public_buckets": public,
            # Not a failure: uploads are still safe, they just fail later than
            # they could. Surfaced so the mismatch is visible and fixable.
            "size_limit_drift": size_drift,
        },
    )


# Environment variables this deployment may need, and when each is required.
# "required_when" is evaluated against the live settings so the report says
# what THIS configuration needs, not a generic list.
_VARIABLES: tuple[dict[str, Any], ...] = (
    {
        "name": "DATABASE_URL",
        "purpose": "SQLAlchemy connection string. Supabase Session Pooler in production.",
        "secret": True,
        "required": lambda: True,
    },
    {
        "name": "SECRET_KEY",
        "purpose": "JWT signing key for the existing authentication system.",
        "secret": True,
        "required": lambda: True,
    },
    {
        "name": "SUPABASE_URL",
        "purpose": "Supabase project URL, e.g. https://<ref>.supabase.co",
        "secret": False,
        "required": lambda: settings.storage_backend == "supabase",
    },
    {
        "name": "SUPABASE_SECRET_KEY",
        "purpose": "Service-role key for backend-only storage access.",
        "secret": True,
        "required": lambda: settings.storage_backend == "supabase",
    },
    {
        "name": "STORAGE_BACKEND",
        "purpose": "'local' for development, 'supabase' for cloud storage.",
        "secret": False,
        "required": lambda: True,
    },
    {
        "name": "CORS_ORIGINS",
        "purpose": "Dashboard origins permitted to call the API.",
        "secret": False,
        "required": lambda: True,
    },
    {
        "name": "ANTHROPIC_API_KEY",
        "purpose": "AI extraction provider (Milestone 4).",
        "secret": True,
        "required": lambda: False,
    },
    {
        "name": "GOOGLE_API_KEY",
        "purpose": "Alternative AI provider (Milestone 4).",
        "secret": True,
        "required": lambda: False,
    },
)


def _configured_value(name: str) -> tuple[bool, str | None]:
    """Is the variable set, and what may safely be shown of it?"""
    mapping: dict[str, Any] = {
        "DATABASE_URL": settings.database_url,
        "SECRET_KEY": settings.secret_key,
        "SUPABASE_URL": settings.supabase_url,
        "SUPABASE_SECRET_KEY": settings.supabase_secret_key,
        "STORAGE_BACKEND": settings.storage_backend,
        "CORS_ORIGINS": settings.cors_origins,
        "ANTHROPIC_API_KEY": settings.anthropic_api_key,
        "GOOGLE_API_KEY": settings.google_api_key,
    }
    value = mapping.get(name)
    if value is None or value == "" or value == []:
        return False, None
    if name == "DATABASE_URL":
        return True, redact_url(str(value))
    if name == "SECRET_KEY":
        # Set, but we show nothing except whether it is still the dev default.
        insecure = value.get_secret_value() == "dev-insecure-change-me"
        return True, "(development default -- change before deploying)" if insecure else None
    if name in ("SUPABASE_SECRET_KEY", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY"):
        return True, None  # never echoed, not even partially
    if name == "CORS_ORIGINS":
        return True, ", ".join(settings.cors_origins)
    return True, str(value)


def configuration_report() -> dict:
    """Which environment variables are set, and which required ones are not.

    Secret values are NEVER included: a secret appears only as
    ``configured: true``. Non-secret values (the storage backend, the CORS
    origins, the redacted database host) are shown because they are what makes
    a misconfiguration diagnosable.
    """
    variables = []
    missing_required = []
    for spec in _VARIABLES:
        name = spec["name"]
        required = bool(spec["required"]())
        configured, shown = _configured_value(name)
        if required and not configured:
            missing_required.append(name)
        variables.append(
            {
                "name": name,
                "purpose": spec["purpose"],
                "secret": spec["secret"],
                "required": required,
                "configured": configured,
                # Present only for non-secret or already-redacted values.
                "value": shown if not spec["secret"] or shown else None,
            }
        )

    warnings: list[str] = []
    if settings.is_production:
        if settings.jwt_secret == "dev-insecure-change-me":
            warnings.append("SECRET_KEY is still the development default.")
        if settings.jobs_run_inline:
            warnings.append(
                "JOBS_RUN_INLINE is true; use a Redis worker in production."
            )
        if settings.is_sqlite:
            warnings.append(
                "DATABASE_URL points at SQLite; PostgreSQL is the production store."
            )
    if settings.storage_backend == "supabase" and not (settings.supabase_url or "").startswith(
        "https://"
    ):
        warnings.append("SUPABASE_URL should be an https:// project URL.")

    return {
        "environment": settings.environment,
        "storage_backend": settings.storage_backend,
        "variables": variables,
        "missing_required": missing_required,
        "ok": not missing_required,
        "warnings": warnings,
        "note": (
            "Secret values are never returned by this endpoint; a credential is "
            "reported only as configured true or false."
        ),
    }
