"""Job queue and worker monitoring.

Operator surface over ``app.workers.queue``. Every state transition still goes
through the queue module, so the API cannot invent a transition the worker
loop does not also honour.

``error_detail`` holds a full traceback and is only returned to administrators;
reviewers and viewers see the summary message.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    JobCancelRequest,
    JobDetailRead,
    JobEnqueueRequest,
    JobEventRead,
    JobListResponse,
    JobQueueStatsResponse,
    JobRecordRead,
    WorkerListResponse,
    WorkerRead,
)
from app.auth.dependencies import client_fingerprint, require_admin, require_any_user
from app.database.models import (
    BackgroundJob,
    JobEvent,
    JobState,
    User,
    WorkerRegistration,
)
from app.database.session import get_db
from app.services import audit
from app.workers import inline
from app.workers import queue as q
from app.workers.registry import load_builtin_tasks, registered_tasks

router = APIRouter(prefix="/jobs-queue", tags=["job-queue"])


def _load(db: Session, job_id: uuid.UUID) -> BackgroundJob:
    job = db.get(BackgroundJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job


def _to_read(job: BackgroundJob, *, include_detail: bool) -> JobRecordRead:
    read = JobRecordRead.model_validate(job)
    if not include_detail:
        # A traceback can name internal paths; it is not for general viewers.
        read.error_detail = None
    return read


@router.get("", response_model=JobListResponse)
def list_jobs(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_user),
    state: JobState | None = Query(default=None),
    queue: str | None = Query(default=None, max_length=60),
    task: str | None = Query(default=None, max_length=120),
    source_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> JobListResponse:
    conditions = []
    if state is not None:
        conditions.append(BackgroundJob.state == state)
    if queue:
        conditions.append(BackgroundJob.queue == queue)
    if task:
        conditions.append(BackgroundJob.task == task)
    if source_id:
        conditions.append(BackgroundJob.source_id == source_id)

    total = db.scalar(select(func.count()).select_from(BackgroundJob).where(*conditions)) or 0
    rows = db.scalars(
        select(BackgroundJob)
        .where(*conditions)
        .order_by(BackgroundJob.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    is_admin = current_user.role.value == "admin"
    return JobListResponse(
        items=[_to_read(j, include_detail=is_admin) for j in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/statistics", response_model=JobQueueStatsResponse)
def get_statistics(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> JobQueueStatsResponse:
    """Live queue depth, throughput states and worker liveness."""
    stats = q.queue_statistics(db).as_dict()
    load_builtin_tasks()
    stats["registered_tasks"] = registered_tasks()
    return JobQueueStatsResponse(**stats)


@router.get("/workers", response_model=WorkerListResponse)
def list_workers(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> WorkerListResponse:
    """Registered workers and when each last reported in."""
    rows = db.scalars(
        select(WorkerRegistration).order_by(WorkerRegistration.last_heartbeat_at.desc())
    ).all()
    now = q.utcnow()
    items: list[WorkerRead] = []
    for row in rows:
        read = WorkerRead.model_validate(row)
        last = q._aware(row.last_heartbeat_at)
        read.seconds_since_heartbeat = (now - last).total_seconds() if last else None
        # "Alive" is derived from the heartbeat, not from the stored state:
        # a crashed worker never gets to update its own row.
        read.is_alive = (
            read.seconds_since_heartbeat is not None
            and read.seconds_since_heartbeat < q.WORKER_LOST_SECONDS
            and row.state.value not in {"stopped", "lost"}
        )
        items.append(read)
    return WorkerListResponse(items=items, total=len(items))


@router.get("/{job_id}", response_model=JobDetailRead)
def get_job(
    job_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_user),
) -> JobDetailRead:
    job = _load(db, job_id)
    is_admin = current_user.role.value == "admin"
    detail = JobDetailRead.model_validate(
        _to_read(job, include_detail=is_admin).model_dump()
    )
    detail.events = [
        JobEventRead.model_validate(e)
        for e in db.scalars(
            select(JobEvent)
            .where(JobEvent.job_id == job.id)
            .order_by(JobEvent.created_at)
        )
    ]
    return detail


@router.post("", response_model=JobRecordRead, status_code=status.HTTP_201_CREATED)
def enqueue_job(
    payload: JobEnqueueRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> JobRecordRead:
    """Queue a job by task name.

    The task must be one this build registers; an unknown name is refused here
    rather than dead-lettering later, so the operator gets immediate feedback.
    """
    load_builtin_tasks()
    known = registered_tasks()
    if payload.task not in known:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown task {payload.task!r}. Available: {', '.join(known)}",
        )

    job = q.enqueue(
        db,
        task=payload.task,
        payload=payload.payload,
        queue=payload.queue,
        priority=payload.priority,
        max_attempts=payload.max_attempts,
        timeout_seconds=payload.timeout_seconds,
        delay_seconds=payload.delay_seconds,
        dedupe_key=payload.dedupe_key,
        requested_by=current_user,
    )

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="job.enqueued",
        actor=audit.user_actor(current_user),
        entity_type="background_job",
        entity_id=job.id,
        summary=f"Queued {job.task} on '{job.queue}'",
        payload={"task": job.task, "queue": job.queue, "priority": job.priority},
        ip_address=ip,
        user_agent=user_agent,
    )
    return _to_read(job, include_detail=True)


@router.post("/{job_id}/cancel", response_model=JobRecordRead)
def cancel(
    job_id: uuid.UUID,
    payload: JobCancelRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> JobRecordRead:
    """Cancel a job.

    A queued job stops at once. A running one is flagged and stops at its next
    checkpoint, so a partial write is committed or rolled back cleanly rather
    than abandoned.
    """
    job = _load(db, job_id)
    try:
        q.cancel_job(db, job=job, reason=payload.reason, actor=current_user)
    except q.JobError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    audit.record(
        db,
        action="job.cancelled",
        actor=audit.user_actor(current_user),
        entity_type="background_job",
        entity_id=job.id,
        summary=f"Cancelled {job.task}: {payload.reason[:160]}",
    )
    return _to_read(job, include_detail=True)


@router.post("/{job_id}/retry", response_model=JobRecordRead)
def retry(
    job_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> JobRecordRead:
    """Requeue a failed, cancelled or dead-lettered job with one more attempt."""
    job = _load(db, job_id)
    try:
        q.retry_job(db, job=job, actor=current_user)
    except q.JobError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc

    audit.record(
        db,
        action="job.retried",
        actor=audit.user_actor(current_user),
        entity_type="background_job",
        entity_id=job.id,
        summary=f"Manually requeued {job.task}",
    )
    return _to_read(job, include_detail=True)


@router.post("/maintenance/sweep", response_model=dict)
def sweep(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> dict:
    """Force a recovery sweep now.

    Workers sweep on their own timer; this exists so an operator does not have
    to wait for the next cycle after a crash.
    """
    recovered = q.recover_stale_jobs(db)
    lost = q.expire_lost_workers(db)
    audit.record(
        db,
        action="job.sweep",
        actor=audit.user_actor(current_user),
        entity_type="background_job",
        summary=(
            f"Recovery sweep: {len(recovered)} job(s) reclaimed, "
            f"{len(lost)} worker(s) marked lost"
        ),
    )
    return {
        "jobs_recovered": len(recovered),
        "workers_marked_lost": len(lost),
        "note": (
            "Reclaimed jobs return to the queue with their attempt count intact; "
            "those that had exhausted their attempts are dead-lettered."
        ),
    }


@router.get("/maintenance/execution-model", response_model=dict)
def get_execution_model(_: User = Depends(require_any_user)) -> dict:
    """How queued work actually gets run on this deployment.

    Served so an operator never has to infer it from an empty worker list. It
    states what is guaranteed and, more importantly, what is not.
    """
    return inline.execution_model()


@router.post("/maintenance/drain", response_model=dict)
def drain(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
    max_jobs: int = Query(default=inline.DEFAULT_MAX_JOBS, ge=1, le=25),
    budget_seconds: float = Query(
        default=inline.DEFAULT_BUDGET_SECONDS, ge=1.0, le=120.0
    ),
) -> dict:
    """Run a bounded drain of the queue now.

    Strictly bounded on both job count and wall clock, because a request
    handler that runs an unbounded queue is a request handler that times out.
    This is not a background worker and the response says so.
    """
    result = inline.drain_once(max_jobs=max_jobs, budget_seconds=budget_seconds)

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="job.inline_drain",
        actor=audit.user_actor(current_user),
        entity_type="background_job",
        summary=(
            f"Bounded drain: {result.jobs_processed} job(s) in "
            f"{result.duration_seconds:.1f}s, stopped because "
            f"{result.stopped_because}"
        ),
        payload=result.as_dict(),
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    return result.as_dict()
