"""The free-tier execution model.

What is being tested here is mostly *honesty*: that the platform does not claim
continuous processing it cannot deliver, and that the drain is genuinely
bounded so a web request cannot be made to run an unbounded queue.
"""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import JobState
from app.workers import inline
from app.workers import queue as q
from app.workers.registry import load_builtin_tasks


@pytest.fixture(autouse=True)
def _tasks():
    load_builtin_tasks()


def _enqueue(db: Session, count: int, task: str = "maintenance.noop") -> None:
    for index in range(count):
        q.enqueue(db, task=task, payload={"index": index}, dedupe_key=f"noop-{index}")
    db.commit()


# --- the stated model -----------------------------------------------------


def test_the_platform_does_not_claim_continuous_processing():
    """The central honesty check.

    A free plan has no background worker and the web service sleeps. Claiming
    otherwise would make every queue figure on the dashboard a lie.
    """
    model = inline.execution_model()

    assert model["continuous_processing"] is False
    assert model["has_background_worker"] is False
    assert model["mode"] == "bounded_inline_drain"


def test_the_model_states_what_it_does_not_guarantee():
    model = inline.execution_model()

    assert model["explicitly_not_guaranteed"]
    joined = " ".join(model["explicitly_not_guaranteed"]).lower()
    assert "sleeps when idle" in joined
    assert "no scheduler" in joined


def test_the_model_promises_durability_rather_than_timeliness():
    """The thing that IS true: nothing is lost, just possibly delayed."""
    model = inline.execution_model()
    guarantees = " ".join(model["guarantees"]).lower()

    assert "never lost" in guarantees
    assert "postgresql rows" in guarantees
    assert "recovered" in guarantees


def test_the_model_explains_how_to_get_real_continuous_processing():
    model = inline.execution_model()
    advice = " ".join(model["to_get_continuous_processing"]).lower()

    assert "app.workers.runner" in advice
    assert "costs nothing" in advice


def test_the_model_explains_why_there_is_no_background_thread():
    """A thread in a sleeping web process would show a healthy fake worker."""
    reason = inline.execution_model()["why_not_a_background_thread"].lower()
    assert "lies about being alive" in reason


# --- the drain is genuinely bounded --------------------------------------


def test_a_drain_stops_at_the_job_limit(db: Session):
    _enqueue(db, 8)

    result = inline.drain_once(max_jobs=3)

    assert result.jobs_processed == 3
    assert result.stopped_because == "job_limit"
    # And it says what it left behind rather than implying it finished.
    assert result.queue_remaining == 5
    assert any("still queued" in w for w in result.warnings)


def test_a_drain_on_an_empty_queue_does_nothing_and_says_so(db: Session):
    result = inline.drain_once()

    assert result.jobs_processed == 0
    assert result.stopped_because == "queue_empty"
    assert result.warnings == []


def test_a_drain_empties_a_queue_that_fits_within_the_limit(db: Session):
    _enqueue(db, 2)

    result = inline.drain_once(max_jobs=5)

    assert result.jobs_processed == 2
    assert result.stopped_because == "queue_empty"
    assert result.queue_remaining == 0


def test_the_time_budget_bounds_a_drain(db: Session):
    """A request handler must not be able to run the queue indefinitely."""
    _enqueue(db, 10)

    started = time.monotonic()
    result = inline.drain_once(max_jobs=10, budget_seconds=0.0)
    elapsed = time.monotonic() - started

    # The budget is checked before each job, so a zero budget starts none.
    assert result.jobs_processed == 0
    assert result.stopped_because == "time_budget"
    assert elapsed < 5.0


def test_a_drain_recovers_work_abandoned_when_the_service_slept(db: Session):
    """The case this design exists for.

    A free host can put the process to sleep mid-job. The lease lapses, and the
    next drain must reclaim it rather than leaving it RUNNING for ever.
    """
    job = q.enqueue(db, task="maintenance.noop", payload={})
    db.commit()

    claimed = q.claim_job(db, worker="about-to-sleep", queues=["default"])
    assert claimed is not None
    # Force the lease to have lapsed, exactly as sleeping would.
    claimed.lease_expires_at = q.utcnow().replace(year=2000)
    db.commit()

    result = inline.drain_once(max_jobs=1)

    assert result.recovered_stale >= 1
    db.refresh(job)
    # Reclaimed and requeued with its backoff, NOT left stuck in RUNNING and
    # not silently discarded. The backoff is deliberate: a job that died once
    # may die again, and hammering it inside one drain would waste the whole
    # budget on it.
    assert job.state is JobState.RETRYING
    assert job.attempts == 1
    assert job.scheduled_at is not None


def test_a_drained_job_is_processed_identically_to_a_worker_run(db: Session):
    """No special-casing: same lease, same heartbeat, same recovery."""
    job = q.enqueue(db, task="maintenance.noop", payload={"index": 0})
    db.commit()

    inline.drain_once(max_jobs=1)
    db.refresh(job)

    assert job.state is JobState.COMPLETED
    assert job.attempts == 1
    assert job.finished_at is not None


# --- the HTTP surface -----------------------------------------------------


def test_the_execution_model_is_readable_by_any_signed_in_user(
    client: TestClient, viewer_headers: dict
):
    """Everyone should be able to see why the queue is not moving."""
    response = client.get(
        "/api/v1/jobs-queue/maintenance/execution-model", headers=viewer_headers
    )
    assert response.status_code == 200
    assert response.json()["continuous_processing"] is False


def test_draining_requires_an_administrator(
    client: TestClient, viewer_headers: dict
):
    response = client.post(
        "/api/v1/jobs-queue/maintenance/drain", headers=viewer_headers
    )
    assert response.status_code == 403


def test_the_drain_endpoint_reports_what_it_did(
    client: TestClient, admin_headers: dict, db: Session
):
    _enqueue(db, 2)

    body = client.post(
        "/api/v1/jobs-queue/maintenance/drain",
        headers=admin_headers,
        params={"max_jobs": 1},
    ).json()

    assert body["jobs_processed"] == 1
    assert body["stopped_because"] == "job_limit"
    assert "not a background worker" in body["notice"]
    assert "wait indefinitely" in body["notice"]


def test_the_drain_endpoint_caps_how_much_can_be_asked_for(
    client: TestClient, admin_headers: dict
):
    """So a request cannot be turned into an unbounded queue run."""
    response = client.post(
        "/api/v1/jobs-queue/maintenance/drain",
        headers=admin_headers,
        params={"max_jobs": 10_000},
    )
    assert response.status_code == 422


def test_a_drain_is_recorded_in_the_audit_log(
    client: TestClient, admin_headers: dict, db: Session
):
    _enqueue(db, 1)
    client.post("/api/v1/jobs-queue/maintenance/drain", headers=admin_headers)

    logs = client.get(
        "/api/v1/audit-logs", headers=admin_headers, params={"action": "job.inline_drain"}
    ).json()
    assert logs["total"] >= 1


def test_startup_drain_is_off_by_default():
    """Opt-in: a startup drain would otherwise run work nobody asked for."""
    from app.core.config import settings

    assert settings.jobs_drain_on_startup is False
