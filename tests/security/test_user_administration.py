"""Account administration.

Two things here would be serious if they broke: a password leaking into a
response or an audit row, and the platform being left with no administrator.
Both are tested directly rather than inferred.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import AuditLog, User, UserRole
from tests.conftest import ADMIN_PASSWORD, _make_user, auth_headers

NEW_PASSWORD = "Rotated-Password-2026!"


# --- passwords ------------------------------------------------------------


def test_a_password_reset_never_returns_the_password(
    client: TestClient, admin_headers: dict, db: Session
):
    target = _make_user(db, UserRole.VIEWER, "rotate-me@foundry.test")

    response = client.post(
        f"/api/v1/users/{target.id}/password",
        headers=admin_headers,
        json={"new_password": NEW_PASSWORD, "reason": "Account handover."},
    )

    assert response.status_code == 200
    assert NEW_PASSWORD not in response.text
    assert response.json()["reset"] is True


def test_a_password_never_reaches_the_audit_log(
    client: TestClient, admin_headers: dict, db: Session
):
    """The audit row records that a reset happened, never what it was set to."""
    target = _make_user(db, UserRole.VIEWER, "rotate-audit@foundry.test")
    client.post(
        f"/api/v1/users/{target.id}/password",
        headers=admin_headers,
        json={"new_password": NEW_PASSWORD, "reason": "Account handover."},
    )

    entries = db.scalars(
        select(AuditLog).where(AuditLog.action == "user.password_reset")
    ).all()
    assert entries
    for entry in entries:
        serialised = f"{entry.summary} {entry.payload}"
        assert NEW_PASSWORD not in serialised
        assert "password" not in (entry.payload or {})


def test_a_reset_password_actually_works_for_signing_in(
    client: TestClient, admin_headers: dict, db: Session
):
    """A reset that does not change the credential would be worse than none."""
    target = _make_user(db, UserRole.VIEWER, "rotate-login@foundry.test")
    client.post(
        f"/api/v1/users/{target.id}/password",
        headers=admin_headers,
        json={"new_password": NEW_PASSWORD, "reason": "Account handover."},
    )

    old = client.post(
        "/api/v1/auth/login",
        data={"username": target.email, "password": ADMIN_PASSWORD},
    )
    new = client.post(
        "/api/v1/auth/login",
        data={"username": target.email, "password": NEW_PASSWORD},
    )

    assert old.status_code == 401
    assert new.status_code == 200


def test_a_weak_password_is_refused_without_echoing_it(
    client: TestClient, admin_headers: dict, db: Session
):
    target = _make_user(db, UserRole.VIEWER, "weak@foundry.test")
    weak = "password1234"

    response = client.post(
        f"/api/v1/users/{target.id}/password",
        headers=admin_headers,
        json={"new_password": weak, "reason": "Testing the policy."},
    )

    assert response.status_code == 422
    # The message describes the policy, not the attempted value.
    assert weak not in response.text


def test_a_password_reset_requires_a_reason(
    client: TestClient, admin_headers: dict, db: Session
):
    target = _make_user(db, UserRole.VIEWER, "noreason@foundry.test")
    response = client.post(
        f"/api/v1/users/{target.id}/password",
        headers=admin_headers,
        json={"new_password": NEW_PASSWORD, "reason": ""},
    )
    assert response.status_code == 422


def test_only_an_administrator_may_reset_a_password(
    client: TestClient, reviewer_user: User, db: Session
):
    headers = auth_headers(client, reviewer_user.email)
    target = _make_user(db, UserRole.VIEWER, "target@foundry.test")

    response = client.post(
        f"/api/v1/users/{target.id}/password",
        headers=headers,
        json={"new_password": NEW_PASSWORD, "reason": "Trying it on."},
    )
    assert response.status_code == 403


# --- the last administrator -----------------------------------------------


def test_the_only_administrator_cannot_be_deactivated(
    client: TestClient, admin_headers: dict, admin_user: User, db: Session
):
    """Recovering from an empty admin set needs direct database access."""
    response = client.patch(
        f"/api/v1/users/{admin_user.id}",
        headers=admin_headers,
        json={"is_active": False, "reason": "Leaving the organisation."},
    )

    assert response.status_code == 409
    assert "only active administrator" in response.json()["detail"]
    db.refresh(admin_user)
    assert admin_user.is_active is True


def test_the_only_administrator_cannot_be_demoted(
    client: TestClient, admin_headers: dict, admin_user: User, db: Session
):
    response = client.patch(
        f"/api/v1/users/{admin_user.id}",
        headers=admin_headers,
        json={"role": "viewer", "reason": "Stepping back."},
    )

    assert response.status_code == 409
    db.refresh(admin_user)
    assert admin_user.role is UserRole.ADMIN


def test_an_administrator_can_be_demoted_once_another_exists(
    client: TestClient, admin_headers: dict, admin_user: User, db: Session
):
    _make_user(db, UserRole.ADMIN, "second-admin@foundry.test")

    response = client.patch(
        f"/api/v1/users/{admin_user.id}",
        headers=admin_headers,
        json={"role": "viewer", "reason": "Handed over to the second admin."},
    )

    assert response.status_code == 200
    assert response.json()["role"] == "viewer"


def test_the_listing_reports_how_many_active_administrators_remain(
    client: TestClient, admin_headers: dict, db: Session
):
    body = client.get("/api/v1/users", headers=admin_headers).json()
    assert body["active_admins"] == 1

    _make_user(db, UserRole.ADMIN, "second-admin@foundry.test")
    body = client.get("/api/v1/users", headers=admin_headers).json()
    assert body["active_admins"] == 2


# --- role changes ---------------------------------------------------------


def test_a_role_change_requires_a_reason(
    client: TestClient, admin_headers: dict, db: Session
):
    """A role change is an access-control decision; the reason is audited."""
    target = _make_user(db, UserRole.VIEWER, "promote@foundry.test")
    response = client.patch(
        f"/api/v1/users/{target.id}",
        headers=admin_headers,
        json={"role": "reviewer"},
    )
    assert response.status_code == 422


def test_a_role_change_is_recorded_with_its_reason(
    client: TestClient, admin_headers: dict, db: Session
):
    target = _make_user(db, UserRole.VIEWER, "promote2@foundry.test")
    client.patch(
        f"/api/v1/users/{target.id}",
        headers=admin_headers,
        json={"role": "reviewer", "reason": "Joined the review team."},
    )

    entry = db.scalars(
        select(AuditLog).where(AuditLog.action == "user.updated")
    ).first()
    assert entry is not None
    assert entry.payload["reason"] == "Joined the review team."
    assert entry.payload["changes"]["role"] == {"from": "viewer", "to": "reviewer"}


def test_promoting_to_subject_matter_reviewer_requires_a_qualification(
    client: TestClient, admin_headers: dict, db: Session
):
    """This role approves doses. A recorded qualification is the point of it."""
    target = _make_user(db, UserRole.VIEWER, "vet@foundry.test")

    refused = client.patch(
        f"/api/v1/users/{target.id}",
        headers=admin_headers,
        json={"role": "subject_matter_reviewer", "reason": "Veterinary approvals."},
    )
    assert refused.status_code == 422
    assert "qualification" in refused.json()["detail"]

    allowed = client.patch(
        f"/api/v1/users/{target.id}",
        headers=admin_headers,
        json={
            "role": "subject_matter_reviewer",
            "qualification": "Registered veterinary practitioner, TNVC/2019/4471.",
            "reason": "Veterinary approvals.",
        },
    )
    assert allowed.status_code == 200
    assert allowed.json()["role"] == "subject_matter_reviewer"


def test_a_user_response_reports_the_capabilities_its_role_holds(
    client: TestClient, admin_headers: dict, db: Session
):
    target = _make_user(db, UserRole.DATA_COLLECTOR, "collector2@foundry.test")
    body = client.get(f"/api/v1/users/{target.id}", headers=admin_headers).json()
    assert body["capabilities"] == ["collect", "view"]


def test_an_update_with_no_changes_is_a_no_op(
    client: TestClient, admin_headers: dict, db: Session
):
    target = _make_user(db, UserRole.VIEWER, "noop@foundry.test")
    response = client.patch(
        f"/api/v1/users/{target.id}",
        headers=admin_headers,
        json={"role": "viewer", "reason": "No actual change."},
    )

    assert response.status_code == 200
    assert (
        db.scalars(select(AuditLog).where(AuditLog.action == "user.updated")).first()
        is None
    )


def test_a_missing_user_is_a_404(client: TestClient, admin_headers: dict):
    import uuid

    response = client.patch(
        f"/api/v1/users/{uuid.uuid4()}",
        headers=admin_headers,
        json={"role": "viewer", "reason": "Does not exist."},
    )
    assert response.status_code == 404


@pytest.mark.parametrize("role", ["reviewer", "data_collector", "publisher", "viewer"])
def test_no_other_role_may_change_an_account(
    client: TestClient, db: Session, role: str
):
    actor = _make_user(db, UserRole(role), f"{role}-actor@foundry.test")
    headers = auth_headers(client, actor.email)
    target = _make_user(db, UserRole.VIEWER, f"{role}-target@foundry.test")

    response = client.patch(
        f"/api/v1/users/{target.id}",
        headers=headers,
        json={"role": "admin", "reason": "Promoting myself's friend."},
    )
    assert response.status_code == 403
