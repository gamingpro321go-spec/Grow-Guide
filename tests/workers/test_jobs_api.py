"""Job queue and worker monitoring API."""
from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import JobState, WorkerState
from app.workers import queue as q


class TestListingAndStats:
    def test_empty_queue_reports_zeroes_not_an_error(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        body = client.get("/api/v1/jobs-queue/statistics", headers=admin_headers).json()
        assert body["ready_now"] == 0
        assert body["by_state"] == {}
        assert body["oldest_ready_age_seconds"] is None
        # The task list comes from the registry, so an operator can see what
        # this build is actually able to run.
        assert "maintenance.noop" in body["registered_tasks"]

    def test_statistics_reflect_real_rows(
        self, client: TestClient, admin_headers: dict, db: Session
    ) -> None:
        q.enqueue(db, task="maintenance.noop")
        q.enqueue(db, task="maintenance.noop", queue="ingestion")
        db.commit()
        q.claim_job(db, worker="w1")
        db.commit()

        body = client.get("/api/v1/jobs-queue/statistics", headers=admin_headers).json()
        assert body["running"] == 1
        assert body["by_state"]["running"] == 1
        assert set(body["by_queue"]) == {"default", "ingestion"}

    def test_jobs_can_be_filtered(
        self, client: TestClient, admin_headers: dict, db: Session
    ) -> None:
        q.enqueue(db, task="maintenance.noop", queue="default")
        q.enqueue(db, task="documents.ingest", queue="ingestion")
        db.commit()

        assert (
            client.get("/api/v1/jobs-queue?queue=ingestion", headers=admin_headers).json()[
                "total"
            ]
            == 1
        )
        assert (
            client.get(
                "/api/v1/jobs-queue?task=maintenance.noop", headers=admin_headers
            ).json()["total"]
            == 1
        )
        assert (
            client.get("/api/v1/jobs-queue?state=queued", headers=admin_headers).json()[
                "total"
            ]
            == 2
        )

    def test_job_detail_includes_its_history(
        self, client: TestClient, admin_headers: dict, db: Session
    ) -> None:
        job = q.enqueue(db, task="maintenance.noop")
        db.commit()
        q.claim_job(db, worker="w1")
        db.commit()

        body = client.get(f"/api/v1/jobs-queue/{job.id}", headers=admin_headers).json()
        assert [e["action"] for e in body["events"]] == ["enqueued", "claimed"]

    def test_unknown_job_is_404(self, client: TestClient, admin_headers: dict) -> None:
        assert (
            client.get(f"/api/v1/jobs-queue/{uuid.uuid4()}", headers=admin_headers).status_code
            == 404
        )


class TestTracebackVisibility:
    def test_a_viewer_does_not_receive_the_traceback(
        self, client: TestClient, viewer_headers: dict, db: Session
    ) -> None:
        """A traceback names internal paths; it is for administrators."""
        q.enqueue(db, task="maintenance.noop", max_attempts=1)
        db.commit()
        job = q.claim_job(db, worker="w1")
        q.fail_job(
            db,
            job=job,
            error="boom",
            detail="Traceback (most recent call last): /app/backend/secret/path.py",
            worker="w1",
        )
        db.commit()

        body = client.get(f"/api/v1/jobs-queue/{job.id}", headers=viewer_headers).json()
        assert body["error"] == "boom", "the summary is still useful to a viewer"
        assert body["error_detail"] is None

    def test_an_admin_does_receive_the_traceback(
        self, client: TestClient, admin_headers: dict, db: Session
    ) -> None:
        q.enqueue(db, task="maintenance.noop", max_attempts=1)
        db.commit()
        job = q.claim_job(db, worker="w1")
        q.fail_job(db, job=job, error="boom", detail="Traceback: ...", worker="w1")
        db.commit()

        body = client.get(f"/api/v1/jobs-queue/{job.id}", headers=admin_headers).json()
        assert body["error_detail"] == "Traceback: ..."


class TestEnqueueEndpoint:
    def test_admin_can_queue_a_known_task(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        response = client.post(
            "/api/v1/jobs-queue",
            json={"task": "maintenance.noop", "payload": {"echo": "x"}, "priority": 5},
            headers=admin_headers,
        )
        assert response.status_code == 201, response.text
        assert response.json()["state"] == "queued"
        assert response.json()["priority"] == 5

    def test_an_unknown_task_is_refused_up_front(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        """Better to refuse now than dead-letter it later."""
        response = client.post(
            "/api/v1/jobs-queue",
            json={"task": "does.not.exist"},
            headers=admin_headers,
        )
        assert response.status_code == 422
        assert "Unknown task" in response.json()["detail"]

    def test_dedupe_key_is_honoured_through_the_api(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        payload = {"task": "maintenance.noop", "dedupe_key": "api:1"}
        first = client.post("/api/v1/jobs-queue", json=payload, headers=admin_headers).json()
        second = client.post("/api/v1/jobs-queue", json=payload, headers=admin_headers).json()
        assert first["id"] == second["id"]

    def test_priority_is_bounded(self, client: TestClient, admin_headers: dict) -> None:
        response = client.post(
            "/api/v1/jobs-queue",
            json={"task": "maintenance.noop", "priority": 99999},
            headers=admin_headers,
        )
        assert response.status_code == 422


class TestControls:
    def test_cancel_a_queued_job(
        self, client: TestClient, admin_headers: dict, db: Session
    ) -> None:
        job = q.enqueue(db, task="maintenance.noop")
        db.commit()
        response = client.post(
            f"/api/v1/jobs-queue/{job.id}/cancel",
            json={"reason": "no longer needed"},
            headers=admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["state"] == "cancelled"

    def test_cancelling_a_finished_job_is_a_conflict(
        self, client: TestClient, admin_headers: dict, db: Session
    ) -> None:
        job = q.enqueue(db, task="maintenance.noop")
        db.commit()
        claimed = q.claim_job(db, worker="w1")
        q.complete_job(db, job=claimed, worker="w1")
        db.commit()

        response = client.post(
            f"/api/v1/jobs-queue/{job.id}/cancel",
            json={"reason": "too late"},
            headers=admin_headers,
        )
        assert response.status_code == 409

    def test_retry_a_dead_lettered_job(
        self, client: TestClient, admin_headers: dict, db: Session
    ) -> None:
        q.enqueue(db, task="maintenance.noop", max_attempts=1)
        db.commit()
        job = q.claim_job(db, worker="w1")
        q.fail_job(db, job=job, error="boom", worker="w1")
        db.commit()

        response = client.post(
            f"/api/v1/jobs-queue/{job.id}/retry", headers=admin_headers
        )
        assert response.status_code == 200
        assert response.json()["state"] == "queued"

    def test_retrying_a_running_job_is_a_conflict(
        self, client: TestClient, admin_headers: dict, db: Session
    ) -> None:
        q.enqueue(db, task="maintenance.noop")
        db.commit()
        job = q.claim_job(db, worker="w1")
        db.commit()
        response = client.post(
            f"/api/v1/jobs-queue/{job.id}/retry", headers=admin_headers
        )
        assert response.status_code == 409

    def test_sweep_recovers_an_abandoned_job(
        self, client: TestClient, admin_headers: dict, db: Session
    ) -> None:
        q.enqueue(db, task="maintenance.noop", max_attempts=3)
        db.commit()
        job = q.claim_job(db, worker="doomed")
        job.lease_expires_at = q.utcnow() - timedelta(seconds=1)
        db.commit()

        body = client.post(
            "/api/v1/jobs-queue/maintenance/sweep", headers=admin_headers
        ).json()
        assert body["jobs_recovered"] == 1

        db.expire_all()
        assert db.get(type(job), job.id).state is JobState.RETRYING


class TestWorkerMonitoring:
    def test_liveness_is_derived_from_the_heartbeat(
        self, client: TestClient, admin_headers: dict, db: Session
    ) -> None:
        """A crashed worker never updates its own row, so state alone lies."""
        alive = q.register_worker(db, name="alive-worker", queues=["default"])
        dead = q.register_worker(db, name="dead-worker", queues=["default"])
        dead.last_heartbeat_at = q.utcnow() - timedelta(
            seconds=q.WORKER_LOST_SECONDS + 60
        )
        db.commit()

        body = client.get("/api/v1/jobs-queue/workers", headers=admin_headers).json()
        by_name = {w["name"]: w for w in body["items"]}

        assert by_name["alive-worker"]["is_alive"] is True
        assert by_name["dead-worker"]["is_alive"] is False, (
            "its stored state still says idle, but it has not reported in"
        )
        assert by_name["dead-worker"]["state"] == WorkerState.IDLE.value
        assert by_name["dead-worker"]["seconds_since_heartbeat"] > q.WORKER_LOST_SECONDS
        assert alive is not None

    def test_no_workers_is_reported_plainly(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        body = client.get("/api/v1/jobs-queue/workers", headers=admin_headers).json()
        assert body["items"] == []
        assert body["total"] == 0


class TestAccessControl:
    def test_viewer_may_read_but_not_control(
        self, client: TestClient, viewer_headers: dict, db: Session
    ) -> None:
        job = q.enqueue(db, task="maintenance.noop")
        db.commit()

        assert client.get("/api/v1/jobs-queue", headers=viewer_headers).status_code == 200
        assert (
            client.get("/api/v1/jobs-queue/workers", headers=viewer_headers).status_code
            == 200
        )
        assert (
            client.post(
                "/api/v1/jobs-queue",
                json={"task": "maintenance.noop"},
                headers=viewer_headers,
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/v1/jobs-queue/{job.id}/cancel",
                json={"reason": "nope"},
                headers=viewer_headers,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/jobs-queue/maintenance/sweep", headers=viewer_headers
            ).status_code
            == 403
        )

    def test_unauthenticated_access_is_refused(self, client: TestClient) -> None:
        assert client.get("/api/v1/jobs-queue").status_code == 401
        assert client.get("/api/v1/jobs-queue/statistics").status_code == 401
        assert client.post("/api/v1/jobs-queue", json={}).status_code == 401
