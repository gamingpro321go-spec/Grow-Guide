"""The worker loop, end to end.

These drive the real :class:`Worker` against the real queue, so they cover the
wiring between claiming, handler execution, result storage and failure
classification -- not just the queue primitives.
"""
from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.database.models import BackgroundJob, JobEvent, JobState, WorkerRegistration
from app.workers import queue as q
from app.workers import registry
from app.workers.registry import JobCancelled, JobContext, PermanentTaskError
from app.workers.runner import Worker


@pytest.fixture(autouse=True)
def _isolated_registry():
    """Keep test handlers out of the real registry."""
    original = dict(registry._HANDLERS)
    yield
    registry._HANDLERS.clear()
    registry._HANDLERS.update(original)


def _worker(**kwargs) -> Worker:
    kwargs.setdefault("name", "test-worker")
    kwargs.setdefault("queues", ["default"])
    kwargs.setdefault("poll_seconds", 0.01)
    return Worker(**kwargs)


def _events(db: Session, job_id) -> list[str]:
    return [
        e.action
        for e in db.query(JobEvent)
        .filter(JobEvent.job_id == job_id)
        .order_by(JobEvent.created_at, JobEvent.action)
        .all()
    ]


class TestExecution:
    def test_worker_runs_a_job_and_stores_the_result(self, db: Session) -> None:
        calls: list[dict] = []

        @registry.register("test.ok")
        def _handler(ctx: JobContext) -> dict:
            calls.append(ctx.payload)
            ctx.progress(50, "working")
            return {"doubled": ctx.payload["n"] * 2}

        job = q.enqueue(db, task="test.ok", payload={"n": 21})
        db.commit()
        job_id = job.id

        assert _worker().run_once() is True

        db.expire_all()
        done = db.get(BackgroundJob, job_id)
        assert done.state is JobState.COMPLETED
        assert done.result == {"doubled": 42}
        assert done.progress_percent == 100.0
        assert calls == [{"n": 21}]
        assert "completed" in _events(db, job_id)

    def test_worker_returns_false_when_the_queue_is_empty(self, db: Session) -> None:
        assert _worker().run_once() is False

    def test_a_handler_returning_none_still_completes(self, db: Session) -> None:
        @registry.register("test.none")
        def _handler(ctx: JobContext) -> None:
            return None

        job = q.enqueue(db, task="test.none")
        db.commit()
        job_id = job.id
        _worker().run_once()

        db.expire_all()
        assert db.get(BackgroundJob, job_id).state is JobState.COMPLETED


class TestFailureHandling:
    def test_an_unexpected_exception_schedules_a_retry(self, db: Session) -> None:
        @registry.register("test.boom")
        def _handler(ctx: JobContext) -> dict:
            raise RuntimeError("the portal hung up")

        job = q.enqueue(db, task="test.boom", max_attempts=3)
        db.commit()
        job_id = job.id
        _worker().run_once()

        db.expire_all()
        failed = db.get(BackgroundJob, job_id)
        assert failed.state is JobState.RETRYING
        assert "the portal hung up" in failed.error
        # A traceback is kept for operators, not shown to callers.
        assert failed.error_detail and "RuntimeError" in failed.error_detail

    def test_a_permanent_error_dead_letters_without_burning_attempts(
        self, db: Session
    ) -> None:
        @registry.register("test.permanent")
        def _handler(ctx: JobContext) -> dict:
            raise PermanentTaskError("source has no extraction permission")

        job = q.enqueue(db, task="test.permanent", max_attempts=5)
        db.commit()
        job_id = job.id
        _worker().run_once()

        db.expire_all()
        dead = db.get(BackgroundJob, job_id)
        assert dead.state is JobState.DEAD_LETTERED
        assert dead.attempts == 1
        assert "permission" in dead.error

    def test_an_unknown_task_dead_letters_rather_than_looping(
        self, db: Session
    ) -> None:
        """Retrying code that does not exist would never succeed."""
        job = q.enqueue(db, task="test.not_registered", max_attempts=5)
        db.commit()
        job_id = job.id
        _worker().run_once()

        db.expire_all()
        dead = db.get(BackgroundJob, job_id)
        assert dead.state is JobState.DEAD_LETTERED
        assert "No handler is registered" in dead.error

    def test_a_raising_handler_does_not_kill_the_loop(self, db: Session) -> None:
        @registry.register("test.boom2")
        def _bad(ctx: JobContext) -> dict:
            raise ValueError("nope")

        @registry.register("test.fine")
        def _good(ctx: JobContext) -> dict:
            return {"ok": True}

        q.enqueue(db, task="test.boom2", priority=10)
        good = q.enqueue(db, task="test.fine", priority=20)
        db.commit()
        good_id = good.id

        worker = _worker()
        worker.run_once()  # the failing one
        worker.run_once()  # must still process the next

        db.expire_all()
        assert db.get(BackgroundJob, good_id).state is JobState.COMPLETED


class TestCancellation:
    def test_a_running_job_stops_at_its_next_checkpoint(self, db: Session) -> None:
        """An operator cancels mid-crawl; the handler notices and stops.

        This is the real sequence: the job is already RUNNING when the cancel
        arrives, so it is flagged rather than killed, and the handler observes
        the flag at its next checkpoint instead of being interrupted mid-write.
        """
        reached_second_stage = []

        @registry.register("test.cancellable")
        def _handler(ctx: JobContext) -> dict:
            ctx.progress(10, "first stage")
            # Stand in for an operator pressing Cancel while this runs.
            q.cancel_job(ctx.db, job=ctx.job, reason="operator stopped it")
            ctx.db.commit()
            ctx.check_cancelled()
            reached_second_stage.append(True)
            return {"never": "reached"}

        job = q.enqueue(db, task="test.cancellable")
        db.commit()
        job_id = job.id

        _worker().run_once()
        db.expire_all()
        cancelled = db.get(BackgroundJob, job_id)
        assert cancelled.state is JobState.CANCELLED
        assert reached_second_stage == [], "work after the checkpoint must not run"
        assert "cancelled" in _events(db, job_id)

    def test_a_cancel_flagged_queued_job_is_never_claimed(self, db: Session) -> None:
        """Belt and braces: the claim query itself excludes cancelled work."""
        job = q.enqueue(db, task="test.cancellable")
        db.commit()
        job.cancel_requested = True
        db.commit()
        assert q.claim_job(db, worker="w1") is None

    def test_cancellation_raised_by_a_handler_is_honoured(self, db: Session) -> None:
        @registry.register("test.selfcancel")
        def _handler(ctx: JobContext) -> dict:
            raise JobCancelled("nothing left to do")

        job = q.enqueue(db, task="test.selfcancel")
        db.commit()
        job_id = job.id
        _worker().run_once()

        db.expire_all()
        assert db.get(BackgroundJob, job_id).state is JobState.CANCELLED


class TestWorkerLifecycle:
    def test_run_registers_and_deregisters_the_worker(self, db: Session) -> None:
        @registry.register("test.quick")
        def _handler(ctx: JobContext) -> dict:
            return {}

        q.enqueue(db, task="test.quick")
        db.commit()

        worker = _worker(name="lifecycle-worker", max_jobs=1)
        assert worker.run() == 0

        db.expire_all()
        registration = (
            db.query(WorkerRegistration)
            .filter(WorkerRegistration.name == "lifecycle-worker")
            .one()
        )
        from app.database.models import WorkerState

        assert registration.state is WorkerState.STOPPED
        assert registration.stopped_at is not None

    def test_max_jobs_stops_the_loop(self, db: Session) -> None:
        @registry.register("test.counted")
        def _handler(ctx: JobContext) -> dict:
            return {}

        for _ in range(3):
            q.enqueue(db, task="test.counted")
        db.commit()

        worker = _worker(name="bounded", max_jobs=2)
        worker.run()
        assert worker.jobs_done == 2

        db.expire_all()
        remaining = (
            db.query(BackgroundJob)
            .filter(BackgroundJob.state == JobState.QUEUED)
            .count()
        )
        assert remaining == 1, "the untouched job must still be queued"

    def test_stop_flag_prevents_further_claims(self, db: Session) -> None:
        @registry.register("test.never")
        def _handler(ctx: JobContext) -> dict:
            return {}

        q.enqueue(db, task="test.never")
        db.commit()

        worker = _worker(name="stopped-before-start")
        worker.should_stop = True
        worker.run()

        db.expire_all()
        assert db.query(BackgroundJob).one().state is JobState.QUEUED


class TestLeaseLoss:
    def test_a_worker_that_lost_its_lease_stops_writing(self, db: Session) -> None:
        """Two workers must never both write a job's results."""
        from app.workers.registry import LeaseLost

        @registry.register("test.steal")
        def _handler(ctx: JobContext) -> dict:
            # Another worker takes over mid-flight.
            ctx.job.locked_by = "someone-else"
            ctx.db.flush()
            ctx.progress(50, "should raise")
            return {"wrote": "data"}

        job = q.enqueue(db, task="test.steal")
        db.commit()
        job_id = job.id

        _worker().run_once()

        db.expire_all()
        after = db.get(BackgroundJob, job_id)
        # Not completed: the handler was stopped before it could claim success.
        assert after.state is not JobState.COMPLETED
        assert after.result == {}
        assert LeaseLost is not None
