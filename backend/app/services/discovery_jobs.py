"""Creates and executes discovery-audit jobs, persisting metadata only."""
from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collectors.discovery import DiscoveryResult, run_discovery
from app.collectors.permissions import Capability
from app.collectors.safety import RequestPolicy
from app.core.config import settings
from app.database.models import (
    IngestionJob,
    JobStatus,
    JobType,
    KnowledgeSource,
    PageDiscoveryStatus,
    SourcePage,
    User,
)
from app.services import audit
from app.services.sources import build_request_policy, check_capability

_REF_CLEAN = re.compile(r"[^A-Z0-9]+")


def build_reference(db: Session, source: KnowledgeSource) -> str:
    """Generate a job reference such as ``GG-INGEST-TNAU-001``."""
    token = _REF_CLEAN.sub("", (source.slug or source.name).upper())[:12] or "SOURCE"
    existing = db.scalar(
        select(func.count())
        .select_from(IngestionJob)
        .where(IngestionJob.source_id == source.id)
    ) or 0
    sequence = existing + 1
    while True:
        candidate = f"GG-INGEST-{token}-{sequence:03d}"
        clash = db.scalar(select(IngestionJob).where(IngestionJob.reference == candidate))
        if clash is None:
            return candidate
        sequence += 1


def create_discovery_job(
    db: Session,
    *,
    source: KnowledgeSource,
    triggered_by: User | None = None,
    reference: str | None = None,
    scope: str | None = None,
    max_depth: int | None = None,
    max_urls: int | None = None,
) -> IngestionJob:
    """Create a queued discovery job.

    The job is created even when permission is missing: it is then marked
    ``blocked_by_permission`` so the gap is visible and auditable rather than
    silently skipped.
    """
    decision = check_capability(db, source, Capability.DISCOVER_METADATA)
    job = IngestionJob(
        reference=reference or build_reference(db, source),
        source_id=source.id,
        job_type=JobType.DISCOVERY_AUDIT,
        status=JobStatus.QUEUED if decision.allowed else JobStatus.BLOCKED_BY_PERMISSION,
        scope=scope or source.collection_scope,
        max_depth=max_depth if max_depth is not None else source.crawl_depth,
        max_urls=min(
            max_urls if max_urls is not None else 500,
            settings.collector_max_discovery_urls,
        ),
        triggered_by_id=triggered_by.id if triggered_by else None,
        report={},
        errors=[],
    )
    if not decision.allowed:
        job.failure_reason = decision.reason
        job.report = {
            "permission_gate": {
                "allowed": False,
                "capability": decision.capability.value,
                "status": decision.status.value,
                "reason": decision.reason,
            }
        }
    db.add(job)
    db.flush()
    return job


def execute_discovery_job(
    db: Session,
    job: IngestionJob,
    *,
    policy: RequestPolicy | None = None,
    actor: User | None = None,
) -> IngestionJob:
    """Run a discovery job and persist its URL metadata inventory."""
    source = db.get(KnowledgeSource, job.source_id)
    if source is None:
        job.status = JobStatus.FAILED
        job.failure_reason = "Source no longer exists"
        db.flush()
        return job

    decision = check_capability(db, source, Capability.DISCOVER_METADATA)
    if not decision.allowed:
        job.status = JobStatus.BLOCKED_BY_PERMISSION
        job.failure_reason = decision.reason
        job.finished_at = datetime.now(UTC)
        audit.record(
            db,
            action="discovery.blocked",
            actor=actor,
            entity_type="ingestion_job",
            entity_id=job.id,
            summary=f"Discovery blocked for {source.name}: {decision.reason}",
            outcome="blocked",
        )
        db.flush()
        return job

    job.status = JobStatus.RUNNING
    job.started_at = datetime.now(UTC)
    db.flush()

    try:
        result = run_discovery(
            base_url=source.base_url,
            scope=job.scope.value if hasattr(job.scope, "value") else str(job.scope),
            max_depth=job.max_depth,
            max_urls=job.max_urls,
            permission=decision,
            permission_status=source.permission_status,
            policy=policy or build_request_policy(source),
            scope_paths=source.scope_paths or [],
            source_id=str(source.id),
            delay_seconds=source.request_delay_seconds,
        )
    except Exception as exc:
        job.status = JobStatus.FAILED
        job.failure_reason = f"{type(exc).__name__}: {exc}"
        job.finished_at = datetime.now(UTC)
        job.error_count = (job.error_count or 0) + 1
        audit.record(
            db,
            action="discovery.failed",
            actor=actor,
            entity_type="ingestion_job",
            entity_id=job.id,
            summary=job.failure_reason,
            outcome="failure",
        )
        db.flush()
        return job

    persist_discovery_result(db, job=job, source=source, result=result)

    audit.record(
        db,
        action="discovery.completed",
        actor=actor,
        entity_type="ingestion_job",
        entity_id=job.id,
        summary=(
            f"Discovery audit {job.reference} on {source.domain}: "
            f"{job.urls_discovered} URLs catalogued (metadata only)."
        ),
        payload={"summary": result.to_report().get("summary", {})},
    )
    db.flush()
    return job


def persist_discovery_result(
    db: Session,
    *,
    job: IngestionJob,
    source: KnowledgeSource,
    result: DiscoveryResult,
) -> None:
    """Upsert discovered URL metadata and finalise the job counters."""
    existing: dict[str, SourcePage] = {
        page.canonical_url: page
        for page in db.scalars(
            select(SourcePage).where(SourcePage.source_id == source.id)
        )
    }

    fetched = 0
    disallowed = 0
    for found in result.urls:
        page = existing.get(found.canonical_url)
        if page is None:
            page = SourcePage(
                source_id=source.id,
                canonical_url=found.canonical_url,
                url=found.url,
                url_sha256=found.url_sha256,
                domain=found.domain,
            )
            db.add(page)
            existing[found.canonical_url] = page

        page.job_id = job.id
        page.path_depth = found.path_depth
        page.discovery_depth = found.discovery_depth
        page.status = PageDiscoveryStatus(found.status)
        page.is_external = found.is_external
        page.robots_allowed = found.robots_allowed
        page.discovered_via = found.discovered_via
        page.referrer_url = found.referrer_url
        page.section = found.section
        page.section_label = found.section_label
        page.inferred_category = found.inferred_category
        page.http_status = found.http_status
        page.content_type = found.content_type
        page.content_length = found.content_length
        page.last_modified = found.last_modified
        page.etag = found.etag
        page.sitemap_lastmod = found.sitemap_lastmod
        page.title = found.title
        page.detected_language = found.detected_language
        page.redirect_chain = found.redirect_chain
        page.error_message = found.error_message
        page.extra = found.extra

        if found.http_status is not None:
            fetched += 1
        if found.status == "robots_disallowed":
            disallowed += 1

    report = result.to_report()
    job.report = report
    job.errors = report.get("errors", [])
    job.urls_discovered = len(result.urls)
    job.urls_fetched = fetched
    job.urls_disallowed = disallowed
    job.external_domains_found = len(result.external_domains)
    job.error_count = len(result.errors)
    job.status = JobStatus.COMPLETED
    job.finished_at = datetime.now(UTC)
    db.flush()


def job_with_source_name(db: Session, job_id: uuid.UUID) -> tuple[IngestionJob | None, str | None]:
    job = db.get(IngestionJob, job_id)
    if job is None:
        return None, None
    source = db.get(KnowledgeSource, job.source_id)
    return job, source.name if source else None
