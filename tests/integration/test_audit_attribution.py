"""Audit actor attribution for both API and CLI paths.

Before this fix, every CLI-originated action was stored with a NULL actor and
rendered as "anonymous", which cannot evidence who authorised a collection.
"""
from __future__ import annotations

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collectors import safety
from app.database.models import AuditLog, KnowledgeSource, User
from app.services import audit
from app.services.sources import record_permission

BASE = "https://agritech.tnau.ac.in"
ROBOTS = "User-agent: *\nDisallow: /admin/\n"
HOME = '<html lang="en"><head><title>Portal</title></head><body></body></html>'


@pytest.fixture(autouse=True)
def _pin_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(safety, "resolve_host", lambda host: ["93.184.216.34"])


def _site() -> respx.MockRouter:
    router = respx.mock(assert_all_called=False)
    router.get(f"{BASE}/robots.txt").mock(
        return_value=httpx.Response(
            200, text=ROBOTS, headers={"content-type": "text/plain"}
        )
    )
    router.get(f"{BASE}/").mock(
        return_value=httpx.Response(200, text=HOME, headers={"content-type": "text/html"})
    )
    router.route(host="agritech.tnau.ac.in").mock(return_value=httpx.Response(404))
    return router


def _rows(db: Session, action: str) -> list[AuditLog]:
    return list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.action == action)
            .order_by(AuditLog.created_at)
        )
    )


class TestActorModel:
    def test_user_actor_carries_the_user(self, db: Session, admin_user: User) -> None:
        actor = audit.user_actor(admin_user)
        assert actor.actor_type == "user"
        assert actor.user is admin_user

    def test_cli_and_system_actors_are_labelled(self) -> None:
        assert audit.cli_actor("discover").label == "cli:discover"
        assert audit.system_actor("worker").label == "system:worker"
        assert audit.cli_actor("discover").user is None

    def test_an_automated_actor_may_not_borrow_a_user_identity(
        self, admin_user: User
    ) -> None:
        """No code path can attribute automated work to a person."""
        with pytest.raises(ValueError, match="must not borrow a human identity"):
            audit.Actor(actor_type="system", user=admin_user)
        with pytest.raises(ValueError, match="must not borrow a human identity"):
            audit.Actor(actor_type="cli", user=admin_user)

    def test_a_user_actor_requires_a_user(self) -> None:
        with pytest.raises(ValueError, match="requires the User who acted"):
            audit.Actor(actor_type="user")

    def test_unknown_actor_types_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="actor_type must be one of"):
            audit.Actor(actor_type="robot")

    def test_an_unattributed_row_is_still_labelled(self, db: Session) -> None:
        """A caller that passes no actor gets an explicit system actor."""
        entry = audit.record(db, action="test.event", summary="no actor given")
        assert entry.actor_type == "system"
        assert entry.actor_label == "system:unattributed"
        assert entry.actor_id is None
        assert audit.actor_display(entry) == "system:unattributed"

    def test_actor_display_prefers_the_human(
        self, db: Session, admin_user: User
    ) -> None:
        entry = audit.record(
            db, action="test.event", actor=audit.user_actor(admin_user)
        )
        assert audit.actor_display(entry) == admin_user.email


class TestAppendOnly:
    def test_an_audit_row_cannot_be_updated(
        self, db: Session, admin_user: User
    ) -> None:
        entry = audit.record(db, action="test.event", actor=admin_user)
        db.commit()
        entry.summary = "rewritten"
        with pytest.raises(audit.AppendOnlyViolation, match="append-only"):
            db.flush()
        db.rollback()

    def test_an_audit_row_cannot_be_deleted(
        self, db: Session, admin_user: User
    ) -> None:
        entry = audit.record(db, action="test.event", actor=admin_user)
        db.commit()
        db.delete(entry)
        with pytest.raises(audit.AppendOnlyViolation, match="append-only"):
            db.flush()
        db.rollback()

    def test_the_row_survives_the_attempt(
        self, db: Session, admin_user: User
    ) -> None:
        audit.record(db, action="test.survives", actor=admin_user)
        db.commit()
        try:
            db.delete(_rows(db, "test.survives")[0])
            db.flush()
        except audit.AppendOnlyViolation:
            db.rollback()
        assert len(_rows(db, "test.survives")) == 1


class TestApiAttribution:
    def test_api_actions_name_the_signed_in_user(
        self,
        client: TestClient,
        admin_headers: dict,
        admin_user: User,
        db: Session,
    ) -> None:
        response = client.post(
            "/api/v1/sources",
            json={
                "name": "Attribution Test Source",
                "base_url": "https://agritech.tnau.ac.in/",
                "category": "agriculture",
            },
            headers=admin_headers,
        )
        assert response.status_code == 201, response.text

        rows = _rows(db, "source.registered")
        assert rows, "registering a source is audited"
        assert all(row.actor_type == "user" for row in rows)
        assert all(row.actor_email == admin_user.email for row in rows)
        assert all(row.actor_id == admin_user.id for row in rows)
        assert all(row.ip_address for row in rows)

    def test_permission_changes_record_their_evidence(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        db: Session,
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/permissions",
            json={
                "status": "discovery_allowed",
                "basis": "robots.txt permits crawling; metadata only.",
                "evidence_url": f"{BASE}/robots.txt",
            },
            headers=admin_headers,
        )
        assert response.status_code == 201, response.text

        row = _rows(db, "source.permission_recorded")[-1]
        assert row.actor_type == "user"
        assert row.payload["from"] == "pending"
        assert row.payload["to"] == "discovery_allowed"

    def test_discovery_records_requested_and_completed(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        db: Session,
    ) -> None:
        record_permission(
            db, source=tnau_source, status="discovery_allowed", basis="metadata only"
        )
        db.commit()

        with _site():
            response = client.post(
                f"/api/v1/sources/{tnau_source.id}/discovery",
                json={"max_depth": 0, "max_urls": 3, "run_inline": True},
                headers=admin_headers,
            )
            assert response.status_code == 201, response.text
            job_id = response.json()["id"]
            run = client.post(f"/api/v1/jobs/{job_id}/run", headers=admin_headers)
            assert run.status_code == 200, run.text

        requested = _rows(db, "discovery.requested")
        completed = _rows(db, "discovery.completed")
        assert requested, "the request itself is recorded"
        assert completed, "completion is recorded separately"
        assert all(row.actor_type == "user" for row in requested)
        assert all(row.actor_type == "user" for row in completed)

    def test_a_blocked_discovery_is_still_requested_and_attributed(
        self,
        client: TestClient,
        admin_headers: dict,
        admin_user: User,
        tnau_source: KnowledgeSource,
        db: Session,
    ) -> None:
        """A job that never runs still records who asked for it."""
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/discovery",
            json={"max_urls": 3},
            headers=admin_headers,
        )
        assert response.json()["status"] == "blocked_by_permission"

        requested = _rows(db, "discovery.requested")
        assert len(requested) == 1
        assert requested[0].actor_email == admin_user.email
        assert requested[0].payload["status"] == "blocked_by_permission"

    def test_no_api_row_is_left_anonymous(
        self, client: TestClient, admin_headers: dict, db: Session
    ) -> None:
        client.post(
            "/api/v1/sources",
            json={
                "name": "Anonymity Check",
                "base_url": "https://agritech.tnau.ac.in/",
                "category": "agriculture",
            },
            headers=admin_headers,
        )
        rows = list(db.scalars(select(AuditLog)))
        assert rows
        for row in rows:
            assert row.actor_type in audit.ACTOR_TYPES
            assert audit.actor_display(row) != "anonymous"


class TestCliAttribution:
    def test_cli_actions_are_attributed_to_an_explicit_cli_actor(
        self, db: Session
    ) -> None:
        from app.cli import main

        assert main(["register-tnau"]) == 0
        row = _rows(db, "source.registered")[-1]
        assert row.actor_type == "cli"
        assert row.actor_label == "cli:register-tnau"
        # No identity is invented for an operator who did not sign in.
        assert row.actor_id is None
        assert row.actor_email is None

    def test_cli_can_attribute_to_a_named_account(
        self, db: Session, admin_user: User
    ) -> None:
        from app.cli import main

        assert main(["register-tnau", "--actor-email", admin_user.email]) == 0
        row = _rows(db, "source.registered")[-1]
        assert row.actor_type == "user"
        assert row.actor_email == admin_user.email
        assert row.actor_id == admin_user.id

    def test_an_unknown_actor_email_is_refused(self, db: Session) -> None:
        """A typo must not silently fall back to an unattributed row."""
        from app.cli import main

        assert main(["register-tnau", "--actor-email", "ghost@nowhere.test"]) == 1
        assert _rows(db, "source.registered") == []

    def test_bootstrap_admin_is_not_attributed_to_itself(self, db: Session) -> None:
        from app.cli import main

        assert (
            main(
                [
                    "create-admin",
                    "--email",
                    "cli-admin@foundry.test",
                    "--password",
                    "Foundry-Test-1234!",
                ]
            )
            == 0
        )
        row = _rows(db, "user.created")[-1]
        assert row.actor_type == "cli"
        assert row.actor_label == "cli:create-admin"
        assert row.payload["email"] == "cli-admin@foundry.test"

    def test_cli_permission_change_preserves_its_evidence(
        self, db: Session, admin_user: User
    ) -> None:
        from app.cli import main

        assert main(["register-tnau"]) == 0
        assert (
            main(
                [
                    "record-permission",
                    "tnau-agritech-portal",
                    "--status",
                    "discovery_allowed",
                    "--basis",
                    "Metadata-only audit honouring robots.txt.",
                    "--evidence-url",
                    f"{BASE}/robots.txt",
                    "--actor-email",
                    admin_user.email,
                ]
            )
            == 0
        )
        row = _rows(db, "source.permission_recorded")[-1]
        assert row.actor_type == "user"
        assert row.actor_email == admin_user.email
        assert row.payload["basis"].startswith("Metadata-only")
        assert row.payload["evidence_url"] == f"{BASE}/robots.txt"
        assert row.payload["from"] == "pending"
        assert row.payload["to"] == "discovery_allowed"

    def test_cli_discovery_records_requested_as_well_as_completed(
        self, db: Session
    ) -> None:
        from app.cli import main

        assert main(["register-tnau"]) == 0
        assert (
            main(
                [
                    "record-permission",
                    "tnau-agritech-portal",
                    "--status",
                    "discovery_allowed",
                    "--basis",
                    "Metadata only.",
                ]
            )
            == 0
        )
        with _site():
            assert (
                main(
                    [
                        "discover",
                        "tnau-agritech-portal",
                        "--depth",
                        "0",
                        "--max-urls",
                        "2",
                    ]
                )
                == 0
            )

        requested = _rows(db, "discovery.requested")
        completed = _rows(db, "discovery.completed")
        assert len(requested) == 1
        assert len(completed) == 1
        assert requested[0].actor_label == "cli:discover"
        assert completed[0].actor_label == "cli:discover"
        assert requested[0].created_at <= completed[0].created_at


class TestWorkerAttribution:
    def test_background_execution_is_labelled_as_system(
        self, db: Session, tnau_source: KnowledgeSource
    ) -> None:
        """Inline background runs have no signed-in user; that is recorded."""
        from app.services.discovery_jobs import (
            create_discovery_job,
            execute_discovery_job,
        )

        record_permission(
            db, source=tnau_source, status="discovery_allowed", basis="metadata only"
        )
        db.commit()
        job = create_discovery_job(db, source=tnau_source, max_depth=0, max_urls=2)
        with _site():
            execute_discovery_job(db, job)  # no actor supplied
        db.commit()

        row = _rows(db, "discovery.completed")[-1]
        assert row.actor_type == "system"
        assert row.actor_label == "system:discovery-worker"
        assert row.actor_id is None


class TestAuditApi:
    def test_the_api_exposes_the_actor_kind(
        self, client: TestClient, admin_headers: dict, admin_user: User
    ) -> None:
        body = client.get("/api/v1/audit-logs", headers=admin_headers).json()
        assert body["total"] >= 1
        login = next(i for i in body["items"] if i["action"] == "auth.login")
        assert login["actor_type"] == "user"
        assert login["actor_email"] == admin_user.email
        assert login["actor_display"] == admin_user.email
