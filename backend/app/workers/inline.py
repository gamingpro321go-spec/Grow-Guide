"""Running queued work without a paid background worker.

Render's free plan has no background worker, and the free web service **sleeps
after about fifteen minutes of inactivity**. There is therefore no process that
can be relied on to be awake, so there is no continuous consumer, and nothing
in this module pretends otherwise.

What exists instead is a *bounded drain*: when the web service is awake, it
will take a small number of queued jobs, with a wall-clock budget, and stop.
Three things can trigger it -- process startup, an explicit operator request,
and an optional per-request nudge -- and all three are strictly bounded,
because a request handler that runs an unbounded queue is a request handler
that times out.

The honest consequences, stated here because the dashboard states them too:

* **A job can sit queued indefinitely** while the service is asleep. Nothing is
  lost -- the queue is PostgreSQL rows, not memory -- but nothing is processed
  either.
* **Latency is unbounded.** This is fine for ingestion and maintenance, which
  are not interactive, and it is exactly why the Android app consumes published
  packages rather than waiting on live processing.
* **An externally scheduled ping** (a free uptime monitor hitting the drain
  endpoint) turns this into something close to periodic processing. That is a
  deployment choice, not something the platform claims to do by itself.

The alternative -- a thread pretending to be a worker inside a web process that
sleeps -- would produce a dashboard showing a healthy "running" worker that
had in fact been unconscious for hours. A queue that is honestly idle is far
more useful than one that lies about being alive.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from app.core.config import settings
from app.database.session import SessionLocal
from app.workers import queue as q
from app.workers.registry import load_builtin_tasks
from app.workers.runner import Worker, default_worker_name

logger = logging.getLogger("foundry.inline")

#: Jobs one drain will take. Small on purpose: a drain triggered by a web
#: request must finish well inside any reverse-proxy timeout.
DEFAULT_MAX_JOBS = 5

#: Wall-clock budget for one drain. Checked between jobs, so a single
#: long-running job can exceed it -- the budget bounds how many are *started*,
#: not how long one takes. Stated rather than hidden, because a caller choosing
#: a timeout needs to know which it is.
DEFAULT_BUDGET_SECONDS = 25.0


@dataclass
class DrainResult:
    """What one bounded drain actually did."""

    jobs_processed: int = 0
    duration_seconds: float = 0.0
    stopped_because: str = "queue_empty"
    recovered_stale: int = 0
    expired_workers: int = 0
    queue_remaining: int = 0
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "jobs_processed": self.jobs_processed,
            "duration_seconds": round(self.duration_seconds, 3),
            "stopped_because": self.stopped_because,
            "recovered_stale": self.recovered_stale,
            "expired_workers": self.expired_workers,
            "queue_remaining": self.queue_remaining,
            "warnings": self.warnings,
            "notice": (
                "This was a bounded drain, not a background worker. Queued work "
                "is processed only while this service is awake, so a job can "
                "wait indefinitely. Nothing is lost -- the queue lives in "
                "PostgreSQL -- but nothing is guaranteed to run on a schedule."
            ),
        }


def drain_once(
    *,
    max_jobs: int = DEFAULT_MAX_JOBS,
    budget_seconds: float = DEFAULT_BUDGET_SECONDS,
    queues: list[str] | None = None,
    worker_name: str | None = None,
    recover_stale: bool = True,
) -> DrainResult:
    """Take up to ``max_jobs`` queued jobs, then stop.

    Uses the same :class:`Worker` the standalone runner uses, so a job behaves
    identically whether it was drained here or consumed by a long-running
    process: the same lease, the same heartbeat, the same recovery on failure.
    Nothing is special-cased for the free tier except how long it keeps going.
    """
    load_builtin_tasks()
    started = time.monotonic()
    result = DrainResult()

    if recover_stale:
        # A previous drain may have been cut off when the service was put to
        # sleep mid-job. Its lease will have lapsed, and recovering it first is
        # the whole reason the queue is lease-based rather than trust-based.
        with SessionLocal() as db:
            # Both return the affected rows, not counts.
            result.recovered_stale = len(q.recover_stale_jobs(db))
            result.expired_workers = len(q.expire_lost_workers(db))
            db.commit()
        if result.recovered_stale:
            logger.info(
                "Recovered %s job(s) whose lease lapsed, probably because this "
                "service was put to sleep mid-job.",
                result.recovered_stale,
            )

    worker = Worker(
        name=worker_name or f"inline-{default_worker_name()}",
        queues=queues or ["default"],
        max_jobs=max_jobs,
    )

    while result.jobs_processed < max_jobs:
        elapsed = time.monotonic() - started
        if elapsed >= budget_seconds:
            result.stopped_because = "time_budget"
            break
        if not worker.run_once():
            result.stopped_because = "queue_empty"
            break
        result.jobs_processed += 1
    else:
        result.stopped_because = "job_limit"

    result.duration_seconds = time.monotonic() - started

    with SessionLocal() as db:
        stats = q.queue_statistics(db)
    # ready_now, not a raw QUEUED count: a job scheduled for later or cancelled
    # is not work this drain left behind.
    result.queue_remaining = stats.ready_now

    if result.queue_remaining > 0:
        result.warnings.append(
            f"{result.queue_remaining} job(s) are still queued. They will be "
            "taken by the next drain, which only happens while this service is "
            "awake. There is no background worker on a free plan."
        )
    if result.jobs_processed and result.stopped_because == "time_budget":
        result.warnings.append(
            "The time budget ran out before the queue emptied. Drain again, or "
            "run a worker process locally, where nothing sleeps."
        )

    return result


def execution_model() -> dict:
    """An honest description of how queued work actually gets run here.

    Served to the dashboard so an operator is never left inferring it from an
    empty worker list, and written to be true on both a free host and a
    developer's machine.
    """
    return {
        "mode": "bounded_inline_drain",
        "has_background_worker": False,
        "continuous_processing": False,
        "inline_execution_enabled": settings.jobs_run_inline,
        "max_jobs_per_drain": DEFAULT_MAX_JOBS,
        "budget_seconds_per_drain": DEFAULT_BUDGET_SECONDS,
        "triggers": [
            "Process startup, once, if inline execution is enabled.",
            "An explicit operator request to the drain endpoint.",
            "An external scheduled ping to the drain endpoint, if one is set up.",
        ],
        "guarantees": [
            "Queued work is never lost: the queue is PostgreSQL rows, not "
            "process memory, and it survives a restart or a sleep.",
            "A job interrupted by the service sleeping is recovered, because "
            "the lease lapses and the next drain sweeps it up.",
            "A job behaves identically whether drained inline or consumed by a "
            "standalone worker -- same lease, same heartbeat, same recovery.",
        ],
        "explicitly_not_guaranteed": [
            "That a queued job runs within any particular time. A free web "
            "service sleeps when idle, and nothing processes work while it is "
            "asleep.",
            "That the queue is ever fully drained without someone, or "
            "something, asking.",
            "Scheduled or periodic execution. There is no scheduler.",
        ],
        "to_get_continuous_processing": [
            "Run `python -m app.workers.runner` on any machine that stays "
            "awake. It consumes the same queue and costs nothing beyond the "
            "machine you already have.",
            "Or point a free uptime monitor at the drain endpoint, which "
            "approximates periodic processing. That is a deployment choice, "
            "not a platform feature.",
        ],
        "why_not_a_background_thread": (
            "A thread inside a web process that sleeps would show a healthy "
            "'running' worker on the dashboard while having been unconscious "
            "for hours. A queue that is honestly idle is more useful than one "
            "that lies about being alive."
        ),
    }
