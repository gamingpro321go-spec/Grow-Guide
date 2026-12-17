"""Built-in task handlers.

Each handler is thin: it validates its payload, resolves the records it needs,
and delegates to the service that already implements the work. The services
stay unaware of the queue, so the same code path runs inline in tests and
durably in production.

Permission is re-checked inside the handler, never only at enqueue time. A
grant can be revoked between a job being queued and a worker picking it up,
and the worker must honour the state at execution.
"""
from __future__ import annotations

import uuid

from app.collectors.permissions import Capability
from app.database.models import (
    IngestionJob,
    KnowledgeSource,
    SourceDocument,
)
from app.processing.documents import DocumentPermissionError, register_documents_from_pages
from app.processing.ingest import DocumentFetchError, ingest_document, reprocess_document
from app.services import audit
from app.services.discovery_jobs import execute_discovery_job
from app.services.sources import check_capability
from app.workers.registry import JobContext, PermanentTaskError, register


def _require_uuid(payload: dict, key: str) -> uuid.UUID:
    raw = payload.get(key)
    if not raw:
        raise PermanentTaskError(f"Payload is missing required field {key!r}.")
    try:
        return uuid.UUID(str(raw))
    except (TypeError, ValueError) as exc:
        raise PermanentTaskError(f"Field {key!r} is not a valid UUID: {raw!r}") from exc


def _require_source(ctx: JobContext, source_id: uuid.UUID) -> KnowledgeSource:
    source = ctx.db.get(KnowledgeSource, source_id)
    if source is None:
        raise PermanentTaskError(f"Source {source_id} no longer exists.")
    return source


@register("discovery.audit")
def run_discovery_audit(ctx: JobContext) -> dict:
    """Run a discovery-only audit for one ingestion job."""
    ingestion_job_id = _require_uuid(ctx.payload, "ingestion_job_id")
    job = ctx.db.get(IngestionJob, ingestion_job_id)
    if job is None:
        raise PermanentTaskError(f"Ingestion job {ingestion_job_id} no longer exists.")

    source = _require_source(ctx, job.source_id)
    decision = check_capability(ctx.db, source, Capability.DISCOVER_METADATA)
    if not decision.allowed:
        # Not retryable: the answer will be the same until a human records a
        # permission, and repeating it would just log the same refusal.
        raise PermanentTaskError(f"Discovery is not permitted: {decision.reason}")

    ctx.progress(5, f"Auditing {source.domain}")
    ctx.check_cancelled()

    execute_discovery_job(ctx.db, job)
    ctx.progress(100, "Discovery complete")

    summary = (job.report or {}).get("summary", {})
    return {
        "ingestion_job_id": str(job.id),
        "reference": job.reference,
        "status": job.status.value,
        "urls_discovered": job.urls_discovered,
        "summary": summary,
    }


@register("documents.register")
def run_register_documents(ctx: JobContext) -> dict:
    """Create document rows from a source's known URLs. Fetches nothing."""
    source_id = _require_uuid(ctx.payload, "source_id")
    source = _require_source(ctx, source_id)
    limit = int(ctx.payload.get("limit", 500))

    ctx.progress(10, f"Registering documents for {source.name}")
    documents = register_documents_from_pages(
        ctx.db, source=source, limit=limit, actor=audit.system_actor("worker")
    )
    ctx.progress(100, f"{len(documents)} document row(s) present")
    return {
        "source_id": str(source.id),
        "documents": len(documents),
        "blocked_by_permission": sum(
            1 for d in documents if d.status.value == "permission_blocked"
        ),
    }


@register("documents.ingest")
def run_ingest_document(ctx: JobContext) -> dict:
    """Fetch, store and extract one document."""
    document_id = _require_uuid(ctx.payload, "document_id")
    document = ctx.db.get(SourceDocument, document_id)
    if document is None:
        raise PermanentTaskError(f"Document {document_id} no longer exists.")

    ctx.progress(5, f"Fetching {document.url}")
    ctx.check_cancelled()

    try:
        outcome = ingest_document(
            ctx.db,
            document=document,
            actor=audit.system_actor("worker"),
            force=bool(ctx.payload.get("force", False)),
        )
    except DocumentPermissionError as exc:
        raise PermanentTaskError(str(exc)) from exc
    except DocumentFetchError as exc:
        # Transient by nature -- a portal may be briefly unreachable -- so this
        # one IS worth retrying with backoff.
        raise RuntimeError(f"Fetch failed: {exc}") from exc

    ctx.progress(100, f"Extraction {outcome.status.value}")
    return outcome.as_dict()


@register("documents.reprocess")
def run_reprocess_document(ctx: JobContext) -> dict:
    """Re-extract a document from its retained original, as a new revision."""
    document_id = _require_uuid(ctx.payload, "document_id")
    document = ctx.db.get(SourceDocument, document_id)
    if document is None:
        raise PermanentTaskError(f"Document {document_id} no longer exists.")

    ctx.progress(10, f"Re-extracting {document.url}")
    try:
        outcome = reprocess_document(
            ctx.db, document=document, actor=audit.system_actor("worker")
        )
    except DocumentPermissionError as exc:
        raise PermanentTaskError(str(exc)) from exc
    except DocumentFetchError as exc:
        raise RuntimeError(f"Re-fetch failed: {exc}") from exc

    ctx.progress(100, "Re-extraction complete")
    return outcome.as_dict()


@register("documents.ingest_source")
def run_ingest_source(ctx: JobContext) -> dict:
    """Fan out: queue one ingest job per pending document of a source.

    Kept as a fan-out rather than a loop so each document retries, fails and
    is cancelled independently. One unreachable PDF must not sink a batch of
    three hundred.
    """
    from app.workers import queue as q

    source_id = _require_uuid(ctx.payload, "source_id")
    source = _require_source(ctx, source_id)

    decision = check_capability(ctx.db, source, Capability.EXTRACT_CONTENT)
    if not decision.allowed:
        raise PermanentTaskError(f"Extraction is not permitted: {decision.reason}")

    limit = int(ctx.payload.get("limit", 200))
    from sqlalchemy import select

    documents = ctx.db.scalars(
        select(SourceDocument)
        .where(
            SourceDocument.source_id == source.id,
            SourceDocument.is_current.is_(True),
            SourceDocument.status.in_(["discovered", "queued"]),
        )
        .limit(limit)
    ).all()

    queued = 0
    for index, document in enumerate(documents):
        ctx.check_cancelled()
        child = q.enqueue(
            ctx.db,
            task="documents.ingest",
            payload={"document_id": str(document.id)},
            queue="ingestion",
            priority=120,
            parent_job_id=ctx.job.id,
            source_id=source.id,
            document_id=document.id,
            # One live ingest per document, however many times this fans out.
            dedupe_key=f"documents.ingest:{document.id}",
        )
        if child.parent_job_id == ctx.job.id:
            queued += 1
        if index % 20 == 0:
            ctx.progress(
                min(95.0, 10 + (index / max(1, len(documents))) * 85),
                f"Queued {queued} of {len(documents)}",
            )

    ctx.progress(100, f"Queued {queued} document job(s)")
    return {"source_id": str(source.id), "documents_found": len(documents), "queued": queued}


@register("maintenance.recover_stale_jobs")
def run_recover_stale(ctx: JobContext) -> dict:
    """Sweep expired leases and lost workers.

    Workers sweep on their own timer too; this exists so an operator can force
    a sweep from the dashboard without waiting.
    """
    from app.workers import queue as q

    recovered = q.recover_stale_jobs(ctx.db)
    lost = q.expire_lost_workers(ctx.db)
    return {
        "jobs_recovered": len(recovered),
        "workers_marked_lost": len(lost),
    }


@register("maintenance.noop")
def run_noop(ctx: JobContext) -> dict:
    """Does nothing successfully.

    Used to verify a worker is alive and consuming the queue end to end,
    without touching any agricultural data.
    """
    ctx.progress(50, "noop halfway")
    ctx.progress(100, "noop complete")
    return {"ok": True, "echo": ctx.payload.get("echo")}
