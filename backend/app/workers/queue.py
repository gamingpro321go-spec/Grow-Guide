"""The durable job queue.

Every state transition a job can make lives here, so there is one place to
reason about correctness. The worker loop (``app.workers.runner``) and the API
both go through these functions rather than mutating rows directly.

Two design points worth stating, because they are what make the queue safe:

**Claiming is atomic.** ``claim_job`` uses ``SELECT ... FOR UPDATE SKIP
LOCKED``, so two workers polling simultaneously take different rows without
coordinating. SQLite has no ``SKIP LOCKED``; the fallback there serialises
through a short transaction, which is correct for the single-worker case the
test suite exercises.

**Recovery is lease-based, not trust-based.** A running job carries
``lease_expires_at``. A worker renews it while it works. If the process dies,
nothing renews, and :func:`recover_stale_jobs` returns the job to the queue.
This is why a `kill -9` mid-crawl loses no work: the job was never marked
complete, and its lease simply lapses.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.models import (
    BackgroundJob,
    JobEvent,
    JobState,
    User,
    WorkerRegistration,
    WorkerState,
)

#: How long a claimed job's lease lasts before it is considered abandoned.
#: Must comfortably exceed the heartbeat interval, or a slow-but-alive worker
#: would have its job stolen.
DEFAULT_LEASE_SECONDS = 120

#: How often a worker should renew. A third of the lease leaves room for two
#: missed renewals before the job is reclaimed.
HEARTBEAT_SECONDS = 40

#: A worker with no heartbeat for this long is presumed lost.
WORKER_LOST_SECONDS = 180

#: Retry backoff, in seconds, indexed by attempt number. Deliberately
#: explicit rather than computed: an agricultural portal that rate-limits us
#: deserves a long pause, and the exact pauses should be readable.
RETRY_BACKOFF_SECONDS: tuple[int, ...] = (30, 120, 600, 1800, 3600)

#: Ceiling on how many jobs one claim cycle may take.
MAX_CLAIM_BATCH = 10


class JobError(RuntimeError):
    """Raised when a queue operation is not valid for a job's current state."""


@dataclass
class QueueStats:
    by_state: dict[str, int]
    by_queue: dict[str, int]
    ready_now: int
    running: int
    dead_lettered: int
    oldest_ready_age_seconds: float | None
    workers_alive: int
    workers_lost: int

    def as_dict(self) -> dict:
        return {
            "by_state": self.by_state,
            "by_queue": self.by_queue,
            "ready_now": self.ready_now,
            "running": self.running,
            "dead_lettered": self.dead_lettered,
            "oldest_ready_age_seconds": self.oldest_ready_age_seconds,
            "workers_alive": self.workers_alive,
            "workers_lost": self.workers_lost,
        }


def utcnow() -> datetime:
    """Single source of "now" for the queue, so tests can reason about leases."""
    return datetime.now(UTC)


def _now() -> datetime:
    return utcnow()


def _aware(value: datetime | None) -> datetime | None:
    """SQLite hands back naive datetimes; compare everything in UTC."""
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def record_event(
    db: Session,
    *,
    job: BackgroundJob,
    action: str,
    worker: str | None = None,
    message: str | None = None,
    payload: dict | None = None,
) -> JobEvent:
    event = JobEvent(
        created_at=_now(),
        job_id=job.id,
        action=action,
        worker=worker,
        attempt=job.attempts,
        message=message,
        payload=payload or {},
    )
    db.add(event)
    db.flush()
    return event


# --- enqueue --------------------------------------------------------------


def enqueue(
    db: Session,
    *,
    task: str,
    payload: dict | None = None,
    queue: str = "default",
    priority: int = 100,
    max_attempts: int = 3,
    timeout_seconds: int = 1800,
    delay_seconds: int = 0,
    dedupe_key: str | None = None,
    source_id: uuid.UUID | None = None,
    document_id: uuid.UUID | None = None,
    ingestion_job_id: uuid.UUID | None = None,
    parent_job_id: uuid.UUID | None = None,
    requested_by: User | None = None,
) -> BackgroundJob:
    """Add a job to the queue.

    With ``dedupe_key``, enqueueing is idempotent: if a live job already holds
    that key the existing job is returned untouched. This is what stops a
    double-clicked button, or a retried API call, from running the same crawl
    twice.
    """
    if dedupe_key:
        existing = db.scalar(
            select(BackgroundJob).where(BackgroundJob.dedupe_key == dedupe_key)
        )
        if existing is not None:
            if existing.state not in JobState.terminal():
                return existing
            # The previous holder finished; release the key so new work can
            # reuse it rather than being refused forever.
            existing.dedupe_key = None
            db.flush()

    job = BackgroundJob(
        queue=queue,
        task=task,
        payload=payload or {},
        state=JobState.QUEUED,
        priority=priority,
        max_attempts=max_attempts,
        timeout_seconds=timeout_seconds,
        scheduled_at=_now() + timedelta(seconds=max(0, delay_seconds)),
        dedupe_key=dedupe_key,
        source_id=source_id,
        document_id=document_id,
        ingestion_job_id=ingestion_job_id,
        parent_job_id=parent_job_id,
        requested_by_id=requested_by.id if requested_by else None,
    )
    db.add(job)
    try:
        db.flush()
    except IntegrityError:
        # Another transaction claimed the dedupe key between our check and the
        # insert. Honour theirs.
        db.rollback()
        if dedupe_key:
            existing = db.scalar(
                select(BackgroundJob).where(BackgroundJob.dedupe_key == dedupe_key)
            )
            if existing is not None:
                return existing
        raise

    record_event(
        db,
        job=job,
        action="enqueued",
        message=f"Queued {task} on '{queue}' at priority {priority}.",
        payload={"dedupe_key": dedupe_key},
    )
    return job


# --- claim ----------------------------------------------------------------


def claim_job(
    db: Session, *, worker: str, queues: list[str] | None = None
) -> BackgroundJob | None:
    """Atomically take the next ready job, or return None.

    Ready means: runnable state, scheduled time reached, not cancelled.
    Ordered by priority then scheduled time, so urgent work overtakes a
    backlog rather than queueing behind it.
    """
    now = _now()
    conditions = [
        BackgroundJob.state.in_(list(JobState.runnable())),
        BackgroundJob.scheduled_at <= now,
        BackgroundJob.cancel_requested.is_(False),
    ]
    if queues:
        conditions.append(BackgroundJob.queue.in_(queues))

    statement = (
        select(BackgroundJob)
        .where(and_(*conditions))
        .order_by(BackgroundJob.priority, BackgroundJob.scheduled_at)
        .limit(1)
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        # The whole point: concurrent workers skip each other's locked rows
        # instead of blocking or colliding.
        statement = statement.with_for_update(skip_locked=True)

    job = db.scalar(statement)
    if job is None:
        return None

    job.state = JobState.RUNNING
    job.attempts += 1
    job.locked_by = worker
    job.locked_at = now
    job.heartbeat_at = now
    job.lease_expires_at = now + timedelta(seconds=DEFAULT_LEASE_SECONDS)
    job.started_at = job.started_at or now
    job.progress_percent = 0.0
    job.progress_message = None
    db.flush()

    record_event(
        db,
        job=job,
        action="claimed",
        worker=worker,
        message=f"Attempt {job.attempts} of {job.max_attempts}.",
    )
    return job


# --- progress and lease ---------------------------------------------------


def heartbeat(
    db: Session,
    *,
    job: BackgroundJob,
    worker: str,
    percent: float | None = None,
    message: str | None = None,
) -> bool:
    """Renew the lease and optionally report progress.

    Returns False when this worker no longer owns the job -- which happens if
    its lease expired and another worker reclaimed the work. The caller must
    stop: continuing would mean two workers writing the same results.
    """
    if job.locked_by != worker or job.state is not JobState.RUNNING:
        return False

    now = _now()
    job.heartbeat_at = now
    job.lease_expires_at = now + timedelta(seconds=DEFAULT_LEASE_SECONDS)
    if percent is not None:
        job.progress_percent = max(0.0, min(100.0, float(percent)))
    if message is not None:
        job.progress_message = message[:500]
    db.flush()
    return True


def should_cancel(db: Session, job: BackgroundJob) -> bool:
    """Whether a cancellation has been requested since the job started.

    Workers call this between units of work so a long crawl can be stopped
    without killing the process.
    """
    db.refresh(job, attribute_names=["cancel_requested"])
    return bool(job.cancel_requested)


# --- completion -----------------------------------------------------------


def complete_job(
    db: Session,
    *,
    job: BackgroundJob,
    result: dict | None = None,
    worker: str | None = None,
) -> BackgroundJob:
    job.state = JobState.COMPLETED
    job.finished_at = _now()
    job.progress_percent = 100.0
    job.result = result or {}
    job.error = None
    job.error_detail = None
    job.locked_by = None
    job.lease_expires_at = None
    db.flush()
    record_event(db, job=job, action="completed", worker=worker, payload=job.result)
    return job


def fail_job(
    db: Session,
    *,
    job: BackgroundJob,
    error: str,
    detail: str | None = None,
    worker: str | None = None,
    retryable: bool = True,
) -> BackgroundJob:
    """Record a failure, scheduling a retry or dead-lettering.

    ``retryable=False`` is for errors that cannot succeed on a second attempt
    -- a permission refusal, or a malformed payload. Retrying those just
    burns attempts and hammers the source.
    """
    job.error = error[:4000]
    job.error_detail = detail
    job.locked_by = None
    job.lease_expires_at = None

    exhausted = job.attempts >= job.max_attempts
    if not retryable or exhausted:
        job.state = JobState.DEAD_LETTERED
        job.finished_at = _now()
        job.dead_lettered_at = _now()
        db.flush()
        record_event(
            db,
            job=job,
            action="dead_lettered",
            worker=worker,
            message=(
                error
                if not retryable
                else f"Exhausted {job.max_attempts} attempts: {error}"
            ),
        )
        return job

    index = min(job.attempts - 1, len(RETRY_BACKOFF_SECONDS) - 1)
    backoff = RETRY_BACKOFF_SECONDS[max(0, index)]
    job.state = JobState.RETRYING
    job.scheduled_at = _now() + timedelta(seconds=backoff)
    job.finished_at = None
    db.flush()
    record_event(
        db,
        job=job,
        action="retry_scheduled",
        worker=worker,
        message=f"{error} -- retrying in {backoff}s.",
        payload={"backoff_seconds": backoff, "next_attempt": job.attempts + 1},
    )
    return job


def cancel_job(
    db: Session, *, job: BackgroundJob, reason: str, actor: User | None = None
) -> BackgroundJob:
    """Request cancellation.

    A queued job stops immediately. A running one is flagged; its worker sees
    the flag at the next checkpoint and stops cleanly, so partial writes are
    not abandoned mid-transaction.
    """
    if job.state in JobState.terminal():
        raise JobError(f"Job is already {job.state.value}; it cannot be cancelled.")

    job.cancel_requested = True
    job.cancel_reason = reason
    if job.state is not JobState.RUNNING:
        job.state = JobState.CANCELLED
        job.finished_at = _now()
        job.locked_by = None
        job.lease_expires_at = None
    db.flush()
    record_event(
        db,
        job=job,
        action="cancelled" if job.state is JobState.CANCELLED else "cancel_requested",
        worker=actor.email if actor else None,
        message=reason,
    )
    return job


def retry_job(db: Session, *, job: BackgroundJob, actor: User | None = None) -> BackgroundJob:
    """Manually requeue a dead-lettered, failed or cancelled job.

    Grants one additional attempt rather than resetting the counter, so the
    history of how many times this work has been tried is preserved.
    """
    if job.state not in {JobState.DEAD_LETTERED, JobState.FAILED, JobState.CANCELLED}:
        raise JobError(
            f"Only failed, cancelled or dead-lettered jobs can be retried; this one "
            f"is {job.state.value}."
        )
    job.state = JobState.QUEUED
    job.scheduled_at = _now()
    job.cancel_requested = False
    job.cancel_reason = None
    job.dead_lettered_at = None
    job.finished_at = None
    job.error = None
    job.error_detail = None
    job.max_attempts = job.attempts + 1
    db.flush()
    record_event(
        db,
        job=job,
        action="manual_retry",
        worker=actor.email if actor else None,
        message="Requeued by an operator.",
    )
    return job


# --- recovery -------------------------------------------------------------


def recover_stale_jobs(db: Session, *, limit: int = 100) -> list[BackgroundJob]:
    """Return jobs whose worker stopped renewing their lease.

    This is the mechanism that makes the queue survive a crash. A job is only
    reclaimed once its lease has actually lapsed, so a slow worker is never
    pre-empted.
    """
    now = _now()
    stale = db.scalars(
        select(BackgroundJob)
        .where(
            BackgroundJob.state == JobState.RUNNING,
            BackgroundJob.lease_expires_at.is_not(None),
            BackgroundJob.lease_expires_at < now,
        )
        .limit(limit)
    ).all()

    recovered: list[BackgroundJob] = []
    for job in stale:
        previous_worker = job.locked_by
        record_event(
            db,
            job=job,
            action="lease_expired",
            worker=previous_worker,
            message=(
                f"Lease lapsed at {_aware(job.lease_expires_at)}; worker "
                f"{previous_worker or 'unknown'} is presumed dead."
            ),
        )
        # Reuse the normal failure path so backoff and dead-lettering apply
        # identically to a crash and to an ordinary error.
        fail_job(
            db,
            job=job,
            error="Worker stopped responding; the job's lease expired.",
            worker=previous_worker,
        )
        recovered.append(job)
    return recovered


def expire_lost_workers(db: Session) -> list[WorkerRegistration]:
    """Mark workers that stopped heartbeating as lost."""
    cutoff = _now() - timedelta(seconds=WORKER_LOST_SECONDS)
    lost = db.scalars(
        select(WorkerRegistration).where(
            WorkerRegistration.state.notin_([WorkerState.STOPPED, WorkerState.LOST]),
            or_(
                WorkerRegistration.last_heartbeat_at < cutoff,
                WorkerRegistration.last_heartbeat_at.is_(None),
            ),
        )
    ).all()
    for worker in lost:
        worker.state = WorkerState.LOST
    db.flush()
    return lost


# --- worker registry ------------------------------------------------------


def register_worker(
    db: Session,
    *,
    name: str,
    hostname: str | None = None,
    pid: int | None = None,
    queues: list[str] | None = None,
    concurrency: int = 1,
    version: str | None = None,
) -> WorkerRegistration:
    """Register, or re-register, a worker process by name."""
    worker = db.scalar(select(WorkerRegistration).where(WorkerRegistration.name == name))
    now = _now()
    if worker is None:
        worker = WorkerRegistration(name=name, started_at=now)
        db.add(worker)
    worker.hostname = hostname
    worker.pid = pid
    worker.queues = queues or ["default"]
    worker.concurrency = concurrency
    worker.version = version
    worker.state = WorkerState.IDLE
    worker.started_at = worker.started_at or now
    worker.last_heartbeat_at = now
    worker.stopped_at = None
    db.flush()
    return worker


def worker_heartbeat(
    db: Session,
    *,
    name: str,
    state: WorkerState | None = None,
    current_job_id: uuid.UUID | None = None,
) -> None:
    db.execute(
        update(WorkerRegistration)
        .where(WorkerRegistration.name == name)
        .values(
            last_heartbeat_at=_now(),
            **({"state": state} if state is not None else {}),
            current_job_id=current_job_id,
        )
    )
    db.flush()


def deregister_worker(db: Session, *, name: str) -> None:
    """Mark a worker stopped on graceful shutdown."""
    db.execute(
        update(WorkerRegistration)
        .where(WorkerRegistration.name == name)
        .values(state=WorkerState.STOPPED, stopped_at=_now(), current_job_id=None)
    )
    db.flush()


# --- observability --------------------------------------------------------


def queue_statistics(db: Session) -> QueueStats:
    """Real queue counters for the monitoring dashboard."""
    by_state = {
        (row[0].value if hasattr(row[0], "value") else str(row[0])): row[1]
        for row in db.execute(
            select(BackgroundJob.state, func.count()).group_by(BackgroundJob.state)
        ).all()
    }
    by_queue = {
        str(row[0]): row[1]
        for row in db.execute(
            select(BackgroundJob.queue, func.count()).group_by(BackgroundJob.queue)
        ).all()
    }

    now = _now()
    ready_now = (
        db.scalar(
            select(func.count())
            .select_from(BackgroundJob)
            .where(
                BackgroundJob.state.in_(list(JobState.runnable())),
                BackgroundJob.scheduled_at <= now,
                BackgroundJob.cancel_requested.is_(False),
            )
        )
        or 0
    )
    oldest = db.scalar(
        select(func.min(BackgroundJob.scheduled_at)).where(
            BackgroundJob.state.in_(list(JobState.runnable())),
            BackgroundJob.scheduled_at <= now,
        )
    )
    oldest_age = (now - _aware(oldest)).total_seconds() if oldest is not None else None

    alive_cutoff = now - timedelta(seconds=WORKER_LOST_SECONDS)
    workers_alive = (
        db.scalar(
            select(func.count())
            .select_from(WorkerRegistration)
            .where(
                WorkerRegistration.state.notin_([WorkerState.STOPPED, WorkerState.LOST]),
                WorkerRegistration.last_heartbeat_at >= alive_cutoff,
            )
        )
        or 0
    )
    workers_lost = (
        db.scalar(
            select(func.count())
            .select_from(WorkerRegistration)
            .where(WorkerRegistration.state == WorkerState.LOST)
        )
        or 0
    )

    return QueueStats(
        by_state=by_state,
        by_queue=by_queue,
        ready_now=ready_now,
        running=by_state.get(JobState.RUNNING.value, 0),
        dead_lettered=by_state.get(JobState.DEAD_LETTERED.value, 0),
        oldest_ready_age_seconds=oldest_age,
        workers_alive=workers_alive,
        workers_lost=workers_lost,
    )
