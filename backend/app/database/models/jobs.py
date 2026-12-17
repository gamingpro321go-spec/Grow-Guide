"""Durable background jobs, backed by PostgreSQL.

Large agricultural ingestion runs for a long time and must survive a worker
being killed, a deploy, or the database connection dropping. The existing
in-process execution loses everything on restart, and the Celery/Redis path
needs a broker this deployment does not have.

So the queue is the database. ``SELECT ... FOR UPDATE SKIP LOCKED`` lets any
number of workers claim distinct jobs atomically without a broker, and because
the queue lives in the same transaction boundary as the data a job produces,
a crash mid-write cannot leave a job marked done with nothing written.

Three tables:

* :class:`BackgroundJob` -- the queue itself. One row per unit of work.
* :class:`JobEvent` -- append-only history. Never updated or deleted.
* :class:`WorkerRegistration` -- which workers exist and when each was last
  alive, so a stale lease can be reclaimed rather than stranding a job.

Recovery rests on the **lease**, not on trusting a worker to clean up after
itself. A claimed job carries ``lease_expires_at``; a worker that dies stops
renewing it, and the next sweep returns the job to the queue. A worker that
was merely slow cannot corrupt anything, because renewal checks it still owns
the lock.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.database.models.enums import JobState, WorkerState
from app.database.types import GUID, JSONBType


class BackgroundJob(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One unit of durable work."""

    __tablename__ = "background_jobs"
    __table_args__ = (
        # The claim query orders by (priority, scheduled_at) over ready rows;
        # this index is what keeps that cheap as the table grows.
        Index("ix_background_jobs_claim", "state", "queue", "priority", "scheduled_at"),
        Index("ix_background_jobs_lease", "state", "lease_expires_at"),
        # Idempotency: a caller may supply a dedupe key, and only one live job
        # may hold it. Re-enqueueing the same work returns the existing job
        # instead of running a duplicate crawl.
        UniqueConstraint("dedupe_key", name="uq_background_jobs_dedupe_key"),
    )

    #: Logical queue, so a slow extraction backlog cannot starve discovery.
    queue: Mapped[str] = mapped_column(String(60), default="default", nullable=False, index=True)
    #: Registered handler name, e.g. "discovery.audit".
    task: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    payload: Mapped[dict] = mapped_column(JSONBType, default=dict)

    state: Mapped[JobState] = mapped_column(
        Enum(JobState, native_enum=False, length=20),
        default=JobState.QUEUED,
        nullable=False,
        index=True,
    )
    #: Lower runs first. Matches the convention of "priority 0 = most urgent".
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)

    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)

    #: Not eligible to run before this. Drives both scheduling and backoff.
    scheduled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # --- lease: how a dead worker's job is recovered --------------------
    locked_by: Mapped[str | None] = mapped_column(String(120), index=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Past this instant with the job still running, the worker is presumed
    #: dead and the job is returned to the queue.
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Wall-clock budget for one attempt, independent of the lease.
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=1800, nullable=False)

    # --- progress and outcome -------------------------------------------
    progress_percent: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    progress_message: Mapped[str | None] = mapped_column(String(500))
    result: Mapped[dict] = mapped_column(JSONBType, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    #: Full traceback of the most recent failure, for operators. Never shown
    #: to unauthenticated callers.
    error_detail: Mapped[str | None] = mapped_column(Text)

    #: Set when a job has exhausted its attempts. Kept rather than deleted so
    #: a failure can be inspected and manually retried.
    dead_lettered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    cancel_reason: Mapped[str | None] = mapped_column(Text)

    dedupe_key: Mapped[str | None] = mapped_column(String(300))

    # --- provenance ------------------------------------------------------
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("knowledge_sources.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("source_documents.id", ondelete="CASCADE"), index=True
    )
    ingestion_job_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("ingestion_jobs.id", ondelete="SET NULL"), index=True
    )
    parent_job_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("background_jobs.id", ondelete="SET NULL"), index=True
    )
    requested_by_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL")
    )

    events: Mapped[list[JobEvent]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="JobEvent.created_at",
    )


class JobEvent(Base, UUIDPrimaryKeyMixin):
    """Append-only history of one job. Never updated or deleted."""

    __tablename__ = "job_events"
    __table_args__ = (Index("ix_job_events_job_created", "job_id", "created_at"),)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("background_jobs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    #: enqueued | claimed | progress | completed | failed | retry_scheduled |
    #: cancelled | lease_expired | dead_lettered | manual_retry
    action: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    worker: Mapped[str | None] = mapped_column(String(120))
    attempt: Mapped[int | None] = mapped_column(Integer)
    message: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONBType, default=dict)

    job: Mapped[BackgroundJob] = relationship(back_populates="events")


class WorkerRegistration(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A worker process, and when it was last known to be alive."""

    __tablename__ = "worker_registrations"
    __table_args__ = (UniqueConstraint("name", name="uq_worker_registrations_name"),)

    #: Stable per-process identity, e.g. "render-srv-abc123-1".
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    hostname: Mapped[str | None] = mapped_column(String(255))
    pid: Mapped[int | None] = mapped_column(Integer)
    #: Which queues this worker will claim from.
    queues: Mapped[list] = mapped_column(JSONBType, default=list)
    concurrency: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    state: Mapped[WorkerState] = mapped_column(
        Enum(WorkerState, native_enum=False, length=20),
        default=WorkerState.STARTING,
        nullable=False,
        index=True,
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    jobs_processed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    jobs_failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_job_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("background_jobs.id", ondelete="SET NULL")
    )
    version: Mapped[str | None] = mapped_column(String(40))
    extra: Mapped[dict] = mapped_column(JSONBType, default=dict)
