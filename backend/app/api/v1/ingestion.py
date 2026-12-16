"""Ingestion jobs, discovery audits and the URL inventory report."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    DiscoveryJobCreate,
    ExternalDomainSummary,
    InventoryReport,
    JobDetail,
    JobRead,
    PageListResponse,
    PageRead,
    SectionSummary,
    SourceRead,
)
from app.auth.dependencies import client_fingerprint, require_admin, require_any_user
from app.collectors.permissions import permission_gaps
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
from app.database.session import SessionLocal, get_db
from app.services import audit
from app.services.discovery_jobs import create_discovery_job, execute_discovery_job

router = APIRouter(tags=["ingestion"])


def _load_source(db: Session, source_id: uuid.UUID) -> KnowledgeSource:
    source = db.get(KnowledgeSource, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    return source


def _run_job_in_background(job_id: uuid.UUID) -> None:
    """Execute a job in its own session.

    FastAPI background tasks are used when Redis/Celery is not configured;
    app.workers.tasks exposes the same entry point as a Celery task for
    production deployments.
    """
    db = SessionLocal()
    try:
        job = db.get(IngestionJob, job_id)
        if job is None:
            return
        execute_discovery_job(db, job)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post(
    "/sources/{source_id}/discovery",
    response_model=JobDetail,
    status_code=status.HTTP_201_CREATED,
)
def start_discovery(
    source_id: uuid.UUID,
    payload: DiscoveryJobCreate,
    request: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> JobDetail:
    """Start a DISCOVERY-ONLY audit.

    This operation inspects robots.txt, locates sitemaps, enumerates URLs and
    records metadata. It never retains page content, tables, PDFs or images,
    regardless of the source's permission status.
    """
    source = _load_source(db, source_id)
    job = create_discovery_job(
        db,
        source=source,
        triggered_by=current_user,
        reference=payload.reference,
        scope=payload.scope.value if payload.scope else None,
        max_depth=payload.max_depth,
        max_urls=payload.max_urls,
    )

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="discovery.requested",
        actor=current_user,
        entity_type="ingestion_job",
        entity_id=job.id,
        summary=f"Discovery audit {job.reference} requested for {source.name}",
        payload={
            "scope": str(job.scope.value if hasattr(job.scope, "value") else job.scope),
            "max_depth": job.max_depth,
            "max_urls": job.max_urls,
            "status": job.status.value,
        },
        ip_address=ip,
        user_agent=user_agent,
    )

    if job.status is JobStatus.BLOCKED_BY_PERMISSION:
        detail = JobDetail.model_validate(job)
        detail.source_name = source.name
        return detail

    if payload.run_inline or settings.jobs_run_inline:
        # Inline execution keeps a single-node deployment fully functional
        # without Redis. The crawl is rate-limited, so it is run as a
        # background task rather than blocking the request.
        db.commit()
        background.add_task(_run_job_in_background, job.id)
        db.refresh(job)

    detail = JobDetail.model_validate(job)
    detail.source_name = source.name
    return detail


@router.get("/jobs", response_model=list[JobRead])
def list_jobs(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    source_id: uuid.UUID | None = Query(default=None),
    job_status: JobStatus | None = Query(default=None, alias="status"),
    job_type: JobType | None = Query(default=None, alias="type"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[JobRead]:
    stmt = select(IngestionJob).order_by(IngestionJob.created_at.desc())
    if source_id:
        stmt = stmt.where(IngestionJob.source_id == source_id)
    if job_status:
        stmt = stmt.where(IngestionJob.status == job_status)
    if job_type:
        stmt = stmt.where(IngestionJob.job_type == job_type)
    jobs = db.scalars(stmt.limit(limit).offset(offset)).all()
    return [JobRead.model_validate(j) for j in jobs]


@router.get("/jobs/{job_id}", response_model=JobDetail)
def get_job(
    job_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> JobDetail:
    job = db.get(IngestionJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    source = db.get(KnowledgeSource, job.source_id)
    detail = JobDetail.model_validate(job)
    detail.source_name = source.name if source else None
    return detail


@router.post("/jobs/{job_id}/run", response_model=JobDetail)
def run_job(
    job_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> JobDetail:
    """Run (or re-run) a queued discovery job synchronously.

    Used by the dashboard's "run now" action and by the integration tests.
    """
    job = db.get(IngestionJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    if job.status is JobStatus.RUNNING:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Job {job.reference} is already running. Wait for it to finish "
                "before starting it again."
            ),
        )
    if job.job_type is not JobType.DISCOVERY_AUDIT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Job type {job.job_type.value!r} is not executable yet. Content "
                "extraction arrives in Milestone 3."
            ),
        )
    execute_discovery_job(db, job, actor=current_user)
    source = db.get(KnowledgeSource, job.source_id)
    detail = JobDetail.model_validate(job)
    detail.source_name = source.name if source else None
    return detail


@router.get("/sources/{source_id}/pages", response_model=PageListResponse)
def list_pages(
    source_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    page_status: PageDiscoveryStatus | None = Query(default=None, alias="status"),
    section: str | None = Query(default=None, max_length=200),
    is_external: bool | None = Query(default=None),
    search: str | None = Query(default=None, max_length=300),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> PageListResponse:
    _load_source(db, source_id)
    conditions = [SourcePage.source_id == source_id]
    if page_status is not None:
        conditions.append(SourcePage.status == page_status)
    if section:
        conditions.append(SourcePage.section == section)
    if is_external is not None:
        conditions.append(SourcePage.is_external.is_(is_external))
    if search:
        pattern = f"%{search.strip().lower()}%"
        conditions.append(
            func.lower(SourcePage.canonical_url).like(pattern)
            | func.lower(func.coalesce(SourcePage.title, "")).like(pattern)
        )

    total = db.scalar(select(func.count()).select_from(SourcePage).where(*conditions)) or 0
    pages = db.scalars(
        select(SourcePage)
        .where(*conditions)
        .order_by(SourcePage.is_external, SourcePage.canonical_url)
        .limit(limit)
        .offset(offset)
    ).all()
    return PageListResponse(
        items=[PageRead.model_validate(p) for p in pages],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/sources/{source_id}/inventory", response_model=InventoryReport)
def inventory_report(
    source_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> InventoryReport:
    """The final discovery inventory report for a source.

    Counts are computed from the stored URL metadata, not from the job's
    cached summary, so the report always reflects the database.
    """
    source = _load_source(db, source_id)
    latest_job = db.scalar(
        select(IngestionJob)
        .where(
            IngestionJob.source_id == source.id,
            IngestionJob.job_type == JobType.DISCOVERY_AUDIT,
        )
        .order_by(IngestionJob.created_at.desc())
    )

    pages = db.scalars(select(SourcePage).where(SourcePage.source_id == source.id)).all()

    sections: dict[str, SectionSummary] = {}
    content_types: dict[str, int] = {}
    languages: dict[str, int] = {}
    status_breakdown: dict[str, int] = {}
    external_counts: dict[str, int] = {}
    documents = 0

    for page in pages:
        key = page.status.value
        status_breakdown[key] = status_breakdown.get(key, 0) + 1

        if page.is_external:
            external_counts[page.domain] = external_counts.get(page.domain, 0) + 1
            continue

        if page.content_type:
            content_types[page.content_type] = content_types.get(page.content_type, 0) + 1
        if page.detected_language:
            languages[page.detected_language] = languages.get(page.detected_language, 0) + 1

        is_document = bool((page.extra or {}).get("is_pdf")) or (
            page.content_type or ""
        ).endswith("pdf")
        if is_document:
            documents += 1

        section_key = page.section or "(root)"
        summary = sections.get(section_key)
        if summary is None:
            summary = SectionSummary(
                section=section_key,
                label=page.section_label or section_key,
                inferred_category=page.inferred_category,
                url_count=0,
            )
            sections[section_key] = summary
        summary.url_count += 1
        if is_document:
            summary.document_count += 1
        if page.status is PageDiscoveryStatus.ERROR:
            summary.error_count += 1
        if page.status is PageDiscoveryStatus.ROBOTS_DISALLOWED:
            summary.robots_disallowed += 1
        if page.detected_language:
            summary.languages[page.detected_language] = (
                summary.languages.get(page.detected_language, 0) + 1
            )

    registered_domains = {
        d for (d,) in db.execute(select(KnowledgeSource.domain)).all()
    }
    external_summaries = [
        ExternalDomainSummary(
            domain=domain,
            reference_count=count,
            is_registered=any(
                domain == rd or domain.endswith("." + rd) for rd in registered_domains
            ),
            note=(
                "Catalogued as a candidate source. Requires its own registration "
                "and its own permission record before any collection."
            ),
        )
        for domain, count in sorted(external_counts.items(), key=lambda kv: -kv[1])
    ]

    report = (latest_job.report or {}) if latest_job else {}
    internal_total = len(pages) - sum(external_counts.values())

    return InventoryReport(
        source=SourceRead.model_validate(source),
        latest_job=JobRead.model_validate(latest_job) if latest_job else None,
        totals={
            "urls_total": len(pages),
            "urls_internal": internal_total,
            "urls_external": sum(external_counts.values()),
            "documents_detected": documents,
            "sections": len(sections),
            "external_domains": len(external_counts),
        },
        sections=sorted(sections.values(), key=lambda s: -s.url_count),
        external_domains=external_summaries,
        content_types=dict(sorted(content_types.items(), key=lambda kv: -kv[1])),
        languages=languages,
        status_breakdown=status_breakdown,
        policy_documents=report.get("policy_documents", []),
        permission_gaps=permission_gaps(source.permission_status),
        robots=report.get("robots", {}),
        sitemaps=report.get("sitemaps", []),
        errors=report.get("errors", []),
        notes=report.get("notes", []),
    )
