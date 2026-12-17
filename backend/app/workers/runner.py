"""The worker loop.

Run as its own process, separate from the API:

    python -m app.workers.runner --queues default,ingestion --name worker-1

Each iteration claims at most one job, runs it to completion, and commits.
Work is never held in memory across a restart, because the queue row is the
source of truth.

Shutdown is graceful: SIGTERM/SIGINT set a flag, the current job is allowed to
finish, and the worker deregisters. A platform that then force-kills the
process has not lost anything either -- the job's lease simply lapses and
another worker picks it up.
"""
from __future__ import annotations

import argparse
import contextlib
import logging
import os
import signal
import socket
import sys
import time
import traceback
from types import FrameType

from app.database.models import BackgroundJob, JobState, WorkerState
from app.database.session import SessionLocal
from app.workers import queue as q
from app.workers.registry import (
    JobCancelled,
    JobContext,
    LeaseLost,
    PermanentTaskError,
    get_handler,
    load_builtin_tasks,
    registered_tasks,
)

logger = logging.getLogger("foundry.worker")

#: Pause between empty polls. Short enough to feel responsive, long enough
#: that an idle worker is not hammering the database.
IDLE_SLEEP_SECONDS = 5.0

#: How often the loop sweeps for expired leases and lost workers. Every worker
#: sweeps; the operations are idempotent, so duplication is harmless.
SWEEP_INTERVAL_SECONDS = 60.0


class Worker:
    def __init__(
        self,
        *,
        name: str,
        queues: list[str],
        poll_seconds: float = IDLE_SLEEP_SECONDS,
        max_jobs: int | None = None,
    ) -> None:
        self.name = name
        self.queues = queues
        self.poll_seconds = poll_seconds
        self.max_jobs = max_jobs
        self.should_stop = False
        self.jobs_done = 0
        self._last_sweep = 0.0

    # --- lifecycle -------------------------------------------------------

    def install_signal_handlers(self) -> None:
        def _handle(signum: int, _frame: FrameType | None) -> None:
            # Finish the current job rather than abandoning it mid-write.
            logger.info(
                "Signal %s received; finishing the current job then stopping.", signum
            )
            self.should_stop = True

        for sig in (signal.SIGINT, signal.SIGTERM):
            # Not the main thread, or unsupported on this platform: a worker
            # that cannot install handlers still runs, it just relies on the
            # lease lapsing instead of shutting down gracefully.
            with contextlib.suppress(ValueError, OSError):
                signal.signal(sig, _handle)

    def run(self) -> int:
        load_builtin_tasks()
        logger.info(
            "Worker %s starting. queues=%s tasks=%s",
            self.name,
            ",".join(self.queues),
            ",".join(registered_tasks()),
        )

        with SessionLocal() as db:
            q.register_worker(
                db,
                name=self.name,
                hostname=socket.gethostname(),
                pid=os.getpid(),
                queues=self.queues,
            )
            db.commit()

        try:
            while not self.should_stop:
                self._sweep_if_due()
                claimed = self.run_once()
                if claimed:
                    self.jobs_done += 1
                    if self.max_jobs is not None and self.jobs_done >= self.max_jobs:
                        logger.info("Reached --max-jobs=%s; stopping.", self.max_jobs)
                        break
                else:
                    self._idle()
        finally:
            with SessionLocal() as db:
                q.deregister_worker(db, name=self.name)
                db.commit()
            logger.info("Worker %s stopped after %s job(s).", self.name, self.jobs_done)
        return 0

    def _idle(self) -> None:
        with SessionLocal() as db:
            q.worker_heartbeat(db, name=self.name, state=WorkerState.IDLE)
            db.commit()
        # Sleep in slices so shutdown is prompt.
        waited = 0.0
        while waited < self.poll_seconds and not self.should_stop:
            time.sleep(0.25)
            waited += 0.25

    def _sweep_if_due(self) -> None:
        now = time.monotonic()
        if now - self._last_sweep < SWEEP_INTERVAL_SECONDS:
            return
        self._last_sweep = now
        with SessionLocal() as db:
            recovered = q.recover_stale_jobs(db)
            lost = q.expire_lost_workers(db)
            db.commit()
        if recovered:
            logger.warning(
                "Recovered %s job(s) whose worker stopped responding.", len(recovered)
            )
        if lost:
            logger.warning("Marked %s worker(s) lost.", len(lost))

    # --- one job ---------------------------------------------------------

    def run_once(self) -> bool:
        """Claim and execute a single job. Returns True if one was claimed.

        Public because a one-shot run is genuinely useful: a cron-style
        invocation, a smoke test after deploy, and the test suite all want to
        drain exactly one job without entering the polling loop.
        """
        with SessionLocal() as db:
            job = q.claim_job(db, worker=self.name, queues=self.queues)
            if job is None:
                return False
            job_id = job.id
            task = job.task
            payload = dict(job.payload or {})
            q.worker_heartbeat(
                db, name=self.name, state=WorkerState.BUSY, current_job_id=job_id
            )
            db.commit()

        logger.info("Claimed job %s (%s).", job_id, task)

        # Re-load in a fresh session so the handler owns its own transaction.
        with SessionLocal() as db:
            job = db.get(BackgroundJob, job_id)
            if job is None:
                logger.error("Job %s vanished after being claimed.", job_id)
                return True

            handler = get_handler(task)
            if handler is None:
                q.fail_job(
                    db,
                    job=job,
                    error=(
                        f"No handler is registered for task {task!r}. This worker "
                        f"knows: {', '.join(registered_tasks()) or 'nothing'}."
                    ),
                    worker=self.name,
                    retryable=False,
                )
                db.commit()
                logger.error("Job %s has no handler for task %s.", job_id, task)
                return True

            context = JobContext(db=db, job=job, worker=self.name, payload=payload)
            try:
                result = handler(context) or {}
                q.complete_job(db, job=job, result=result, worker=self.name)
                db.commit()
                logger.info("Job %s completed.", job_id)

            except JobCancelled as exc:
                db.rollback()
                job = db.get(BackgroundJob, job_id)
                job.state = JobState.CANCELLED
                job.finished_at = q.utcnow()
                job.locked_by = None
                job.lease_expires_at = None
                q.record_event(
                    db, job=job, action="cancelled", worker=self.name, message=str(exc)
                )
                db.commit()
                logger.info("Job %s cancelled: %s", job_id, exc)

            except LeaseLost as exc:
                # Another worker owns it now. Touch nothing.
                db.rollback()
                logger.warning("Job %s: %s", job_id, exc)

            except PermanentTaskError as exc:
                db.rollback()
                job = db.get(BackgroundJob, job_id)
                q.fail_job(
                    db,
                    job=job,
                    error=str(exc),
                    detail=traceback.format_exc(),
                    worker=self.name,
                    retryable=False,
                )
                db.commit()
                logger.error("Job %s failed permanently: %s", job_id, exc)

            except Exception as exc:
                db.rollback()
                job = db.get(BackgroundJob, job_id)
                q.fail_job(
                    db,
                    job=job,
                    error=f"{type(exc).__name__}: {exc}",
                    detail=traceback.format_exc(),
                    worker=self.name,
                )
                db.commit()
                logger.exception("Job %s raised.", job_id)

        with SessionLocal() as db:
            q.worker_heartbeat(
                db, name=self.name, state=WorkerState.IDLE, current_job_id=None
            )
            db.commit()
        return True


def default_worker_name() -> str:
    """A name stable within a process but distinct between processes."""
    return f"{socket.gethostname()}-{os.getpid()}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="app.workers.runner", description="GrowGuide durable job worker"
    )
    parser.add_argument("--name", default=None, help="worker identity (default: host-pid)")
    parser.add_argument(
        "--queues",
        default="default",
        help="comma-separated queues to consume, e.g. default,ingestion",
    )
    parser.add_argument("--poll-seconds", type=float, default=IDLE_SLEEP_SECONDS)
    parser.add_argument(
        "--max-jobs",
        type=int,
        default=None,
        help="exit after this many jobs; useful for one-shot runs and tests",
    )
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s [%(name)s] %(message)s",
    )

    worker = Worker(
        name=args.name or default_worker_name(),
        queues=[queue.strip() for queue in args.queues.split(",") if queue.strip()],
        poll_seconds=args.poll_seconds,
        max_jobs=args.max_jobs,
    )
    worker.install_signal_handlers()
    return worker.run()


if __name__ == "__main__":
    sys.exit(main())
