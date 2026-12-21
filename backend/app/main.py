"""GrowGuide Foundry API application."""
from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import ai as ai_router
from app.api.v1 import auth as auth_router
from app.api.v1 import documents as documents_router
from app.api.v1 import evidence as evidence_router
from app.api.v1 import graph as graph_router
from app.api.v1 import images as images_router
from app.api.v1 import ingestion as ingestion_router
from app.api.v1 import jobs_admin as jobs_admin_router
from app.api.v1 import languages as languages_router
from app.api.v1 import mobile as mobile_router
from app.api.v1 import overview as overview_router
from app.api.v1 import packages as packages_router
from app.api.v1 import quality as quality_router
from app.api.v1 import research as research_router
from app.api.v1 import sources as sources_router
from app.api.v1 import storage as storage_router
from app.api.v1 import submissions as submissions_router
from app.api.v1 import taxonomy as taxonomy_router
from app.api.v1 import users as users_router
from app.collectors.permissions import PermissionDeniedError
from app.collectors.safety import DomainNotAllowedError, SSRFError
from app.core.config import settings
from app.database.session import engine

logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
logger = logging.getLogger("foundry")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        "GrowGuide Foundry starting (env=%s, db=%s)", settings.environment, engine.dialect.name
    )
    if settings.is_production and settings.jwt_secret == "dev-insecure-change-me":
        raise RuntimeError(
            "SECRET_KEY must be set to a strong value in production."
        )

    # There is no background worker on a free plan, so the only chance to take
    # queued work is while this process happens to be awake. A startup drain is
    # bounded and opt-in; a failure here must never stop the API coming up,
    # because the queue is durable and the work is still there afterwards.
    if settings.jobs_drain_on_startup:
        try:
            from app.workers.inline import drain_once

            result = drain_once()
            logger.info(
                "Startup drain: %s job(s) in %.1fs, stopped because %s, %s still ready.",
                result.jobs_processed,
                result.duration_seconds,
                result.stopped_because,
                result.queue_remaining,
            )
        except Exception:
            logger.exception(
                "Startup drain failed. The API is starting anyway; queued work "
                "is durable and remains in the queue."
            )

    yield
    engine.dispose()


app = FastAPI(
    title="GrowGuide Foundry API",
    version="0.2.0",
    description=(
        "Agricultural knowledge acquisition, verification and distribution "
        "platform. Milestones 1-2: source registry, permission gate and "
        "discovery-only website auditing."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


# --- Rate limiting --------------------------------------------------------
# A small in-process fixed-window limiter. Sufficient for a single-node
# deployment; a Redis-backed limiter is the documented production path.
_RATE_LIMITS: dict[str, tuple[int, int]] = {
    # path prefix -> (max requests, window seconds)
    "/api/v1/auth/login": (10, 60),
    "/api/v1/mobile/submissions": (10, 60),
    "/api/v1": (300, 60),
}
_hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)


def _limit_for(path: str) -> tuple[str, int, int] | None:
    for prefix, (limit, window) in _RATE_LIMITS.items():
        if path.startswith(prefix):
            return prefix, limit, window
    return None


@app.middleware("http")
async def rate_limit_and_headers(request: Request, call_next):
    rule = _limit_for(request.url.path)
    if rule is not None and request.method != "OPTIONS":
        prefix, limit, window = rule
        client_ip = (
            request.headers.get("x-forwarded-for", "").split(",")[0].strip()
            or (request.client.host if request.client else "unknown")
        )
        bucket = _hits[(prefix, client_ip)]
        now = time.monotonic()
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if len(bucket) >= limit:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "detail": f"Rate limit exceeded: {limit} requests per {window}s.",
                },
                headers={"Retry-After": str(window)},
            )
        bucket.append(now)

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.url.path not in {"/docs", "/redoc", "/openapi.json"}:
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'none'; frame-ancestors 'none'"
        )

    if settings.is_production:
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    return response


# --- Error handling -------------------------------------------------------


@app.exception_handler(PermissionDeniedError)
async def permission_denied_handler(request: Request, exc: PermissionDeniedError):
    return JSONResponse(
        status_code=status.HTTP_403_FORBIDDEN,
        content={
            "detail": str(exc),
            "capability": exc.capability.value,
            "permission_status": exc.status.value,
            "guidance": (
                "Record the required permission with its legal basis on the "
                "source before retrying."
            ),
        },
    )


@app.exception_handler(DomainNotAllowedError)
async def domain_handler(request: Request, exc: DomainNotAllowedError):
    return JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content={"detail": str(exc)})


@app.exception_handler(SSRFError)
async def ssrf_handler(request: Request, exc: SSRFError):
    logger.warning("Blocked unsafe outbound request: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": f"Request blocked by network safety policy: {exc}"},
    )


# --- Routes ---------------------------------------------------------------

prefix = settings.api_v1_prefix
app.include_router(auth_router.router, prefix=prefix)
app.include_router(sources_router.router, prefix=prefix)
app.include_router(ingestion_router.router, prefix=prefix)
app.include_router(documents_router.router, prefix=prefix)
app.include_router(taxonomy_router.router, prefix=prefix)
app.include_router(evidence_router.router, prefix=prefix)
app.include_router(graph_router.router, prefix=prefix)
app.include_router(ai_router.router, prefix=prefix)
app.include_router(images_router.router, prefix=prefix)
app.include_router(research_router.router, prefix=prefix)
app.include_router(users_router.router, prefix=prefix)
app.include_router(quality_router.router, prefix=prefix)
app.include_router(languages_router.router, prefix=prefix)
app.include_router(jobs_admin_router.router, prefix=prefix)
app.include_router(overview_router.router, prefix=prefix)
app.include_router(packages_router.router, prefix=prefix)
app.include_router(storage_router.router, prefix=prefix)
app.include_router(submissions_router.router, prefix=prefix)
# The contract the Android application depends on; see app/api/v1/mobile.py.
app.include_router(mobile_router.router, prefix=prefix)


@app.get("/health", tags=["system"])
def health() -> dict:
    return {
        "status": "ok",
        "service": "growguide-foundry",
        "version": app.version,
        "environment": settings.environment,
        "database_dialect": engine.dialect.name,
    }


@app.get("/health/ready", tags=["system"])
def readiness() -> JSONResponse:
    """Readiness probe for a load balancer or container orchestrator.

    Deliberately terse: it reports whether the database and storage are
    usable, and nothing about hosts, buckets or credentials. The detailed,
    diagnosable version is the authenticated /api/v1/health/detailed.
    """
    from app.database.session import SessionLocal
    from app.services.health import database_health, storage_health

    db = SessionLocal()
    try:
        database = database_health(db)
    finally:
        db.close()
    storage = storage_health()
    ready = database.ok and storage.ok
    return JSONResponse(
        status_code=(
            status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE
        ),
        content={
            "status": "ready" if ready else "not_ready",
            "database": "ok" if database.ok else "unavailable",
            "storage": "ok" if storage.ok else "unavailable",
        },
    )


@app.get("/", tags=["system"])
def root() -> dict:
    return {
        "service": "GrowGuide Foundry",
        "docs": "/docs",
        "health": "/health",
        "api": prefix,
    }
