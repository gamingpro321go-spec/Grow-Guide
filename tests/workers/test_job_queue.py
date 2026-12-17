"""The durable job queue.

The reason this module exists is that a worker will be killed mid-crawl --
by a deploy, an OOM, or a platform restart -- and the work must not be lost.
So the tests that matter most here are the recovery ones: a job whose worker
dies must come back, and a job that completed must not run twice.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.orm import Session

from app.database.models import BackgroundJob, JobEvent, JobState, WorkerState
from app.workers import queue as q


def _ev(db: Session, job: BackgroundJob) -> list[str]:
    return [
        e.action
        for e in db.query(JobEvent)
        .filter(JobEvent.job_id == job.id)
        .order_by(JobEvent.created_at, JobEvent.action)
        .all()
    ]


class TestEnqueue:
    def test_enqueue_creates_a_queued_job(self, db: Session) -> None:
        job = q.enqueue(db, task="maintenance.noop", payload={"echo": "hi"})
        db.commit()

        assert job.state is JobState.QUEUED
        assert job.attempts == 0
        assert job.payload == {"echo": "hi"}
        assert job.queue == "default"
        assert _ev(db, job) == ["enqueued"]

    def test_delay_defers_eligibility(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop", delay_seconds=3600)
        db.commit()
        assert q.claim_job(db, worker="w1") is None, "a delayed job must not be claimable"

    def test_dedupe_key_prevents_duplicate_live_jobs(self, db: Session) -> None:
        first = q.enqueue(db, task="documents.ingest", dedupe_key="doc:1")
        second = q.enqueue(db, task="documents.ingest", dedupe_key="doc:1")
        db.commit()

        assert first.id == second.id, "a double-click must not queue the work twice"
        assert db.query(BackgroundJob).count() == 1

    def test_dedupe_key_is_released_once_the_job_finishes(self, db: Session) -> None:
        """Otherwise a URL could only ever be ingested once, forever."""
        first = q.enqueue(db, task="documents.ingest", dedupe_key="doc:2")
        db.commit()
        claimed = q.claim_job(db, worker="w1")
        q.complete_job(db, job=claimed, result={}, worker="w1")
        db.commit()

        second = q.enqueue(db, task="documents.ingest", dedupe_key="doc:2")
        db.commit()
        assert second.id != first.id
        assert db.query(BackgroundJob).count() == 2


class TestClaiming:
    def test_claim_marks_running_and_takes_a_lease(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop")
        db.commit()

        job = q.claim_job(db, worker="worker-a")
        db.commit()

        assert job is not None
        assert job.state is JobState.RUNNING
        assert job.attempts == 1
        assert job.locked_by == "worker-a"
        assert job.lease_expires_at is not None
        assert "claimed" in _ev(db, job)

    def test_a_claimed_job_is_not_claimed_again(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop")
        db.commit()
        assert q.claim_job(db, worker="w1") is not None
        db.commit()
        assert q.claim_job(db, worker="w2") is None, "two workers must not share a job"

    def test_priority_beats_arrival_order(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop", payload={"n": "slow"}, priority=200)
        q.enqueue(db, task="maintenance.noop", payload={"n": "urgent"}, priority=10)
        db.commit()

        job = q.claim_job(db, worker="w1")
        assert job.payload["n"] == "urgent", "urgent work must overtake a backlog"

    def test_queues_are_isolated(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop", queue="ingestion")
        db.commit()
        assert q.claim_job(db, worker="w1", queues=["default"]) is None
        assert q.claim_job(db, worker="w1", queues=["ingestion"]) is not None

    def test_cancelled_jobs_are_never_claimed(self, db: Session) -> None:
        job = q.enqueue(db, task="maintenance.noop")
        db.commit()
        q.cancel_job(db, job=job, reason="not needed")
        db.commit()
        assert q.claim_job(db, worker="w1") is None

    def test_empty_queue_returns_none(self, db: Session) -> None:
        assert q.claim_job(db, worker="w1") is None


class TestHeartbeatAndProgress:
    def test_heartbeat_extends_the_lease_and_records_progress(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop")
        db.commit()
        job = q.claim_job(db, worker="w1")
        db.commit()
        before = job.lease_expires_at

        ok = q.heartbeat(db, job=job, worker="w1", percent=42, message="halfway")
        db.commit()

        assert ok is True
        assert job.progress_percent == 42
        assert job.progress_message == "halfway"
        assert q._aware(job.lease_expires_at) >= q._aware(before)

    def test_heartbeat_from_the_wrong_worker_is_refused(self, db: Session) -> None:
        """This is how a worker learns its job was reclaimed."""
        q.enqueue(db, task="maintenance.noop")
        db.commit()
        job = q.claim_job(db, worker="w1")
        db.commit()

        assert q.heartbeat(db, job=job, worker="someone-else") is False

    def test_progress_is_clamped(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop")
        db.commit()
        job = q.claim_job(db, worker="w1")
        q.heartbeat(db, job=job, worker="w1", percent=999)
        assert job.progress_percent == 100.0
        q.heartbeat(db, job=job, worker="w1", percent=-5)
        assert job.progress_percent == 0.0


class TestRetryAndBackoff:
    def test_failure_schedules_a_retry_with_backoff(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop", max_attempts=3)
        db.commit()
        job = q.claim_job(db, worker="w1")
        db.commit()

        q.fail_job(db, job=job, error="portal timed out", worker="w1")
        db.commit()

        assert job.state is JobState.RETRYING
        assert job.error == "portal timed out"
        assert q._aware(job.scheduled_at) > q.utcnow(), "backoff must defer the retry"
        assert "retry_scheduled" in _ev(db, job)

    def test_backoff_grows_between_attempts(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop", max_attempts=4)
        db.commit()
        delays: list[float] = []
        for _ in range(2):
            job = db.query(BackgroundJob).one()
            job.scheduled_at = q.utcnow() - timedelta(seconds=1)
            db.commit()
            claimed = q.claim_job(db, worker="w1")
            q.fail_job(db, job=claimed, error="again", worker="w1")
            db.commit()
            delays.append((q._aware(claimed.scheduled_at) - q.utcnow()).total_seconds())
        assert delays[1] > delays[0], "a repeatedly failing source deserves a longer pause"

    def test_exhausting_attempts_dead_letters(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop", max_attempts=1)
        db.commit()
        job = q.claim_job(db, worker="w1")
        q.fail_job(db, job=job, error="fatal", worker="w1")
        db.commit()

        assert job.state is JobState.DEAD_LETTERED
        assert job.dead_lettered_at is not None
        assert "dead_lettered" in _ev(db, job)

    def test_non_retryable_failure_dead_letters_immediately(self, db: Session) -> None:
        """A permission refusal will not change on a second attempt."""
        q.enqueue(db, task="documents.ingest", max_attempts=5)
        db.commit()
        job = q.claim_job(db, worker="w1")
        q.fail_job(db, job=job, error="not permitted", worker="w1", retryable=False)
        db.commit()

        assert job.state is JobState.DEAD_LETTERED
        assert job.attempts == 1, "it must not burn the remaining attempts"

    def test_a_retrying_job_is_claimable_once_its_backoff_elapses(
        self, db: Session
    ) -> None:
        q.enqueue(db, task="maintenance.noop", max_attempts=3)
        db.commit()
        job = q.claim_job(db, worker="w1")
        q.fail_job(db, job=job, error="transient", worker="w1")
        db.commit()
        assert q.claim_job(db, worker="w1") is None

        job.scheduled_at = q.utcnow() - timedelta(seconds=1)
        db.commit()
        again = q.claim_job(db, worker="w1")
        assert again is not None
        assert again.attempts == 2


class TestCrashRecovery:
    """The behaviour this whole module exists to provide."""

    def test_a_job_whose_worker_dies_is_returned_to_the_queue(
        self, db: Session
    ) -> None:
        q.enqueue(db, task="maintenance.noop", max_attempts=3)
        db.commit()
        job = q.claim_job(db, worker="doomed-worker")
        db.commit()

        # Simulate the process being killed: the lease simply stops being
        # renewed. Nothing marks the job failed, because nothing got the chance.
        job.lease_expires_at = q.utcnow() - timedelta(seconds=1)
        db.commit()

        recovered = q.recover_stale_jobs(db)
        db.commit()

        assert len(recovered) == 1
        assert job.state is JobState.RETRYING
        assert "lease_expired" in _ev(db, job)

        job.scheduled_at = q.utcnow() - timedelta(seconds=1)
        db.commit()
        assert q.claim_job(db, worker="fresh-worker") is not None

    def test_a_live_lease_is_never_reclaimed(self, db: Session) -> None:
        """A slow but healthy worker must not have its job stolen."""
        q.enqueue(db, task="maintenance.noop")
        db.commit()
        q.claim_job(db, worker="slow-but-alive")
        db.commit()

        assert q.recover_stale_jobs(db) == []

    def test_recovery_respects_max_attempts(self, db: Session) -> None:
        """A job that keeps killing its worker must eventually stop."""
        q.enqueue(db, task="maintenance.noop", max_attempts=1)
        db.commit()
        job = q.claim_job(db, worker="w1")
        job.lease_expires_at = q.utcnow() - timedelta(seconds=1)
        db.commit()

        q.recover_stale_jobs(db)
        db.commit()
        assert job.state is JobState.DEAD_LETTERED

    def test_a_completed_job_is_not_recovered(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop")
        db.commit()
        job = q.claim_job(db, worker="w1")
        q.complete_job(db, job=job, result={"ok": True}, worker="w1")
        db.commit()

        assert q.recover_stale_jobs(db) == []
        assert job.state is JobState.COMPLETED


class TestCancellation:
    def test_a_queued_job_cancels_immediately(self, db: Session) -> None:
        job = q.enqueue(db, task="maintenance.noop")
        db.commit()
        q.cancel_job(db, job=job, reason="operator changed their mind")
        db.commit()

        assert job.state is JobState.CANCELLED
        assert job.cancel_reason

    def test_a_running_job_is_flagged_not_killed(self, db: Session) -> None:
        """A running crawl stops at its next checkpoint, mid-write-safe."""
        q.enqueue(db, task="maintenance.noop")
        db.commit()
        job = q.claim_job(db, worker="w1")
        db.commit()

        q.cancel_job(db, job=job, reason="stop please")
        db.commit()

        assert job.state is JobState.RUNNING
        assert job.cancel_requested is True
        assert q.should_cancel(db, job) is True

    def test_a_finished_job_cannot_be_cancelled(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop")
        db.commit()
        job = q.claim_job(db, worker="w1")
        q.complete_job(db, job=job, worker="w1")
        db.commit()

        with pytest.raises(q.JobError, match="already completed"):
            q.cancel_job(db, job=job, reason="too late")


class TestManualRetry:
    def test_a_dead_lettered_job_can_be_requeued(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop", max_attempts=1)
        db.commit()
        job = q.claim_job(db, worker="w1")
        q.fail_job(db, job=job, error="boom", worker="w1")
        db.commit()
        assert job.state is JobState.DEAD_LETTERED

        q.retry_job(db, job=job)
        db.commit()

        assert job.state is JobState.QUEUED
        assert job.error is None
        assert job.max_attempts == job.attempts + 1, (
            "one more attempt, not a reset -- the history of tries is kept"
        )
        assert "manual_retry" in _ev(db, job)
        assert q.claim_job(db, worker="w2") is not None

    def test_a_completed_job_cannot_be_retried(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop")
        db.commit()
        job = q.claim_job(db, worker="w1")
        q.complete_job(db, job=job, worker="w1")
        db.commit()

        with pytest.raises(q.JobError, match="Only failed"):
            q.retry_job(db, job=job)


class TestWorkerRegistry:
    def test_register_and_heartbeat(self, db: Session) -> None:
        worker = q.register_worker(db, name="w1", queues=["default"], pid=123)
        db.commit()
        assert worker.state is WorkerState.IDLE
        assert worker.last_heartbeat_at is not None

        q.worker_heartbeat(db, name="w1", state=WorkerState.BUSY)
        db.commit()
        db.refresh(worker)
        assert worker.state is WorkerState.BUSY

    def test_re_registering_the_same_name_updates_in_place(self, db: Session) -> None:
        q.register_worker(db, name="w1", queues=["default"])
        q.register_worker(db, name="w1", queues=["ingestion"])
        db.commit()
        from app.database.models import WorkerRegistration

        assert db.query(WorkerRegistration).count() == 1

    def test_graceful_shutdown_marks_stopped(self, db: Session) -> None:
        worker = q.register_worker(db, name="w1")
        db.commit()
        q.deregister_worker(db, name="w1")
        db.commit()
        db.refresh(worker)
        assert worker.state is WorkerState.STOPPED
        assert worker.stopped_at is not None

    def test_a_silent_worker_is_marked_lost(self, db: Session) -> None:
        worker = q.register_worker(db, name="w1")
        worker.last_heartbeat_at = q.utcnow() - timedelta(
            seconds=q.WORKER_LOST_SECONDS + 60
        )
        db.commit()

        lost = q.expire_lost_workers(db)
        db.commit()
        assert len(lost) == 1
        assert worker.state is WorkerState.LOST


class TestStatistics:
    def test_statistics_are_counted_from_the_database(self, db: Session) -> None:
        q.enqueue(db, task="maintenance.noop")
        q.enqueue(db, task="maintenance.noop", queue="ingestion")
        db.commit()
        claimed = q.claim_job(db, worker="w1")
        db.commit()

        stats = q.queue_statistics(db)
        assert stats.by_state[JobState.RUNNING.value] == 1
        assert stats.running == 1
        assert set(stats.by_queue) == {"default", "ingestion"}
        assert claimed is not None

    def test_statistics_on_an_empty_queue(self, db: Session) -> None:
        stats = q.queue_statistics(db)
        assert stats.by_state == {}
        assert stats.ready_now == 0
        assert stats.oldest_ready_age_seconds is None
