"""Role separation of duties.

These tests exist because the separations are the whole point of having seven
roles rather than three. A role model that silently lets a collector grant
itself permission to collect is worse than no role model, because it looks
like a control.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.roles import (
    CAPABILITY_DESCRIPTIONS,
    ROLE_CAPABILITIES,
    Capability,
    capabilities_for,
    role_has,
    roles_with,
)
from app.database.models import KnowledgeSource, UserRole
from tests.conftest import _make_user, auth_headers


def headers_for(client: TestClient, db: Session, role: UserRole) -> dict:
    user = _make_user(db, role, f"{role.value}@roles.test")
    return auth_headers(client, user.email)


# --- the table itself -----------------------------------------------------


def test_every_role_has_an_explicit_entry():
    """Adding a role must force a decision, not inherit a default."""
    assert set(ROLE_CAPABILITIES) == set(UserRole)


def test_every_capability_is_described():
    assert set(CAPABILITY_DESCRIPTIONS) == set(Capability)


def test_every_role_can_at_least_read():
    for role in UserRole:
        assert Capability.VIEW in capabilities_for(role), role


def test_a_viewer_holds_nothing_but_reading():
    assert capabilities_for(UserRole.VIEWER) == frozenset({Capability.VIEW})


def test_no_role_is_a_superset_of_every_other():
    """The model is not a ladder.

    If one role held everything, the separations would be decorative: anyone
    needing two capabilities would be given that role and the controls would
    stop meaning anything.
    """
    everything = frozenset(Capability)
    assert all(capabilities_for(role) != everything for role in UserRole)


def test_an_administrator_cannot_approve_high_risk_recommendations():
    """The single most important line in the role table.

    A system administrator is not a veterinary or agro-chemical authority. The
    one approval where a wrong answer injures an animal or a person is the one
    an administrator cannot grant themselves.
    """
    assert role_has(UserRole.ADMIN, Capability.ADMINISTER)
    assert not role_has(UserRole.ADMIN, Capability.REVIEW_HIGH_RISK)
    assert roles_with(Capability.REVIEW_HIGH_RISK) == [
        UserRole.SUBJECT_MATTER_REVIEWER
    ]


def test_a_collector_cannot_record_permission():
    """Whoever wants the data must not be the one deciding it may be taken."""
    assert role_has(UserRole.DATA_COLLECTOR, Capability.COLLECT)
    assert not role_has(UserRole.DATA_COLLECTOR, Capability.RECORD_PERMISSION)


def test_a_permission_officer_cannot_collect():
    """The other half of the same separation."""
    assert role_has(UserRole.PERMISSION_OFFICER, Capability.RECORD_PERMISSION)
    assert not role_has(UserRole.PERMISSION_OFFICER, Capability.COLLECT)


def test_a_publisher_cannot_approve_the_knowledge_it_releases():
    assert role_has(UserRole.PUBLISHER, Capability.PUBLISH)
    assert not role_has(UserRole.PUBLISHER, Capability.REVIEW)


def test_a_reviewer_cannot_publish():
    assert role_has(UserRole.REVIEWER, Capability.REVIEW)
    assert not role_has(UserRole.REVIEWER, Capability.PUBLISH)


def test_a_subject_matter_reviewer_also_holds_ordinary_review():
    """High-risk review is additional, not an alternative."""
    caps = capabilities_for(UserRole.SUBJECT_MATTER_REVIEWER)
    assert Capability.REVIEW in caps
    assert Capability.REVIEW_HIGH_RISK in caps


# --- enforcement at the HTTP boundary ------------------------------------


def test_a_collector_may_register_a_source(client: TestClient, db: Session):
    headers = headers_for(client, db, UserRole.DATA_COLLECTOR)
    response = client.post(
        "/api/v1/sources",
        headers=headers,
        json={
            "name": "Example Extension Portal",
            "base_url": "https://collector.example.org/",
            "category": "agriculture",
        },
    )
    assert response.status_code == 201, response.text
    # And the new source starts with no grant, so registering conferred nothing.
    assert response.json()["permission_status"] == "pending"


def test_a_collector_cannot_record_a_permission_over_http(
    client: TestClient, db: Session, tnau_source: KnowledgeSource
):
    """The separation that matters most, enforced at the boundary.

    A collector who could record a permission could grant itself extraction
    rights over any source it registered.
    """
    headers = headers_for(client, db, UserRole.DATA_COLLECTOR)
    response = client.post(
        f"/api/v1/sources/{tnau_source.id}/permissions",
        headers=headers,
        json={
            "status": "extraction_allowed",
            "basis": "I would like the data.",
        },
    )
    assert response.status_code == 403
    assert "record_permission" in response.json()["detail"]
    assert "permission_officer" in response.json()["detail"]


def test_a_permission_officer_may_record_a_permission(
    client: TestClient, db: Session, tnau_source: KnowledgeSource
):
    headers = headers_for(client, db, UserRole.PERMISSION_OFFICER)
    response = client.post(
        f"/api/v1/sources/{tnau_source.id}/permissions",
        headers=headers,
        json={
            "status": "extraction_allowed",
            "basis": "Written permission from the department, reference AG/2026/114.",
        },
    )
    assert response.status_code == 201, response.text


def test_a_permission_officer_cannot_register_a_source(
    client: TestClient, db: Session
):
    headers = headers_for(client, db, UserRole.PERMISSION_OFFICER)
    response = client.post(
        "/api/v1/sources",
        headers=headers,
        json={
            "name": "Example Portal",
            "base_url": "https://officer.example.org/",
            "category": "agriculture",
        },
    )
    assert response.status_code == 403
    assert "collect" in response.json()["detail"]


def test_a_publisher_cannot_review_graph_facts(client: TestClient, db: Session):
    headers = headers_for(client, db, UserRole.PUBLISHER)
    response = client.post(
        "/api/v1/graph/entities",
        headers=headers,
        json={"entity_type": "crop", "name": "Paddy"},
    )
    assert response.status_code == 403
    assert "review" in response.json()["detail"]


def test_a_collector_cannot_review_graph_facts(client: TestClient, db: Session):
    headers = headers_for(client, db, UserRole.DATA_COLLECTOR)
    response = client.post(
        "/api/v1/graph/entities",
        headers=headers,
        json={"entity_type": "crop", "name": "Paddy"},
    )
    assert response.status_code == 403


def test_a_reviewer_cannot_run_a_collection(
    client: TestClient, db: Session, tnau_source: KnowledgeSource
):
    headers = headers_for(client, db, UserRole.REVIEWER)
    response = client.post(
        f"/api/v1/sources/{tnau_source.id}/discovery",
        headers=headers,
        json={"max_pages": 1},
    )
    assert response.status_code == 403
    assert "collect" in response.json()["detail"]


@pytest.mark.parametrize("role", list(UserRole))
def test_every_role_can_read_the_overview(client: TestClient, db: Session, role):
    headers = headers_for(client, db, role)
    assert client.get("/api/v1/overview", headers=headers).status_code == 200


@pytest.mark.parametrize(
    "role", [r for r in UserRole if r is not UserRole.ADMIN]
)
def test_no_other_role_can_list_accounts(client: TestClient, db: Session, role):
    headers = headers_for(client, db, role)
    assert client.get("/api/v1/users", headers=headers).status_code == 403


# --- the matrix endpoint --------------------------------------------------


def test_the_matrix_is_served_from_the_same_table_the_backend_enforces(
    client: TestClient, admin_headers: dict
):
    """So the dashboard cannot offer a button the API refuses."""
    body = client.get("/api/v1/users/roles", headers=admin_headers).json()

    assert {r["role"] for r in body["roles"]} == {r.value for r in UserRole}
    for row in body["roles"]:
        expected = sorted(c.value for c in capabilities_for(UserRole(row["role"])))
        assert row["capabilities"] == expected
        assert row["description"]


def test_the_matrix_records_that_administrators_lack_high_risk_review(
    client: TestClient, admin_headers: dict
):
    body = client.get("/api/v1/users/roles", headers=admin_headers).json()
    admin = next(r for r in body["roles"] if r["role"] == "admin")

    assert "review_high_risk" in admin["missing"]
    assert any("do not hold high-risk review" in note for note in body["notes"])


def test_a_viewer_can_read_the_matrix(client: TestClient, viewer_headers: dict):
    """Everyone should be able to see what their own role permits."""
    assert client.get("/api/v1/users/roles", headers=viewer_headers).status_code == 200


def test_me_capabilities_reports_the_signed_in_role(
    client: TestClient, db: Session
):
    headers = headers_for(client, db, UserRole.DATA_COLLECTOR)
    body = client.get("/api/v1/users/me/capabilities", headers=headers).json()
    assert body == ["collect", "view"]


def test_the_can_endpoint_explains_a_refusal_before_it_happens(
    client: TestClient, db: Session
):
    headers = headers_for(client, db, UserRole.DATA_COLLECTOR)
    body = client.get("/api/v1/users/me/can/record_permission", headers=headers).json()

    assert body["allowed"] is False
    assert body["role"] == "data_collector"
    assert "permission_officer" in body["roles_that_hold_it"]


def test_an_unknown_capability_is_a_404(client: TestClient, admin_headers: dict):
    response = client.get("/api/v1/users/me/can/teleport", headers=admin_headers)
    assert response.status_code == 404
    assert "not a capability" in response.json()["detail"]


def test_the_me_routes_are_not_swallowed_by_the_user_id_route(
    client: TestClient, admin_headers: dict
):
    """"me" is not a UUID; declaration order has to protect these."""
    assert (
        client.get("/api/v1/users/me/capabilities", headers=admin_headers).status_code
        == 200
    )


def test_the_overview_reports_users_and_roles_as_available(
    client: TestClient, admin_headers: dict
):
    body = client.get("/api/v1/overview", headers=admin_headers).json()
    module = next(m for m in body["modules"] if m["key"] == "users-roles")
    assert module["state"] == "available"
