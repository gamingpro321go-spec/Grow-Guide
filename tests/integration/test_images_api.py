"""The image HTTP surface.

Centres on the two things a router can get wrong here: the retention
permission boundary, and route ordering -- a literal path registered after a
UUID parameter is swallowed by it.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import ImageAsset, KnowledgeSource, UserRole
from app.services.sources import record_permission
from tests.conftest import _make_user, auth_headers
from tests.images.test_hashing import encode, structured


@pytest.fixture
def reviewer_headers(client: TestClient, db: Session) -> dict:
    user = _make_user(db, UserRole.REVIEWER, "image-reviewer@foundry.test")
    return auth_headers(client, user.email)


def _register(client, headers, source_id, url, **extra):
    response = client.post(
        "/api/v1/images",
        headers=headers,
        json={"source_id": str(source_id), "image_url": url, **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _upload(client, headers, image_id, data, *, store_binary=True, name="a.png"):
    return client.post(
        f"/api/v1/images/{image_id}/analyse",
        headers=headers,
        params={"store_binary": store_binary},
        files={"file": (name, data, "image/png")},
    )


# --- routing --------------------------------------------------------------


def test_the_duplicates_route_is_not_swallowed_by_the_image_id_route(
    client: TestClient, admin_headers: dict
):
    """Pins the declaration order.

    "duplicates" is not a UUID, so if this path were registered after
    /{image_id} the request would fail parameter validation with a 422 instead
    of reaching the handler.
    """
    response = client.get("/api/v1/images/duplicates/candidates", headers=admin_headers)
    assert response.status_code == 200
    assert response.json()["total"] == 0


def test_image_endpoints_require_authentication(client: TestClient):
    for path in (
        "/api/v1/images",
        "/api/v1/images/statistics",
        "/api/v1/images/duplicates/candidates",
    ):
        assert client.get(path).status_code == 401, path


def test_a_viewer_may_read_but_not_register(
    client: TestClient, viewer_headers: dict, tnau_source: KnowledgeSource
):
    assert client.get("/api/v1/images", headers=viewer_headers).status_code == 200
    blocked = client.post(
        "/api/v1/images",
        headers=viewer_headers,
        json={"source_id": str(tnau_source.id), "image_url": "https://a.invalid/x.jpg"},
    )
    assert blocked.status_code == 403


# --- registration ---------------------------------------------------------


def test_registering_records_metadata_and_nothing_else(
    client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource
):
    body = _register(
        client,
        admin_headers,
        tnau_source.id,
        "https://agritech.tnau.ac.in/images/paddy.jpg",
        caption="Paddy",
    )

    assert body["is_downloaded"] is False
    assert body["storage_key"] is None
    assert body["reuse_permission"] == "unknown"
    assert body["content_sha256"] is None
    assert body["verification_status"] == "unverified"


def test_registering_against_an_unknown_source_is_a_404(
    client: TestClient, admin_headers: dict
):
    response = client.post(
        "/api/v1/images",
        headers=admin_headers,
        json={"source_id": str(uuid.uuid4()), "image_url": "https://a.invalid/x.jpg"},
    )
    assert response.status_code == 404


def test_a_missing_image_is_a_404(client: TestClient, admin_headers: dict):
    response = client.get(f"/api/v1/images/{uuid.uuid4()}", headers=admin_headers)
    assert response.status_code == 404


# --- retention ------------------------------------------------------------


def test_retention_reports_that_a_text_permission_is_not_enough(
    client: TestClient, admin_headers: dict, permitted_source: KnowledgeSource
):
    body = client.get(
        f"/api/v1/images/retention/{permitted_source.id}", headers=admin_headers
    ).json()

    assert body["may_retain"] is False
    assert body["image_grant_recorded"] is False
    assert body["reason"]


def test_retention_reports_a_recorded_image_grant(
    client: TestClient,
    admin_headers: dict,
    permitted_source: KnowledgeSource,
    admin_user,
    db: Session,
):
    record_permission(
        db,
        source=permitted_source,
        status="extraction_allowed",
        recorded_by=admin_user,
        basis="Written permission from the department, reference AG/2026/114.",
        image_level_permission=True,
    )
    db.commit()

    body = client.get(
        f"/api/v1/images/retention/{permitted_source.id}", headers=admin_headers
    ).json()
    assert body["may_retain"] is True
    assert body["image_grant_recorded"] is True


# --- analysis -------------------------------------------------------------


def test_retaining_a_binary_without_an_image_grant_is_a_403(
    client: TestClient, admin_headers: dict, permitted_source: KnowledgeSource
):
    asset = _register(
        client, admin_headers, permitted_source.id, "https://permitted.example.org/a.png"
    )
    response = _upload(client, admin_headers, asset["id"], encode(structured(0.0)))

    assert response.status_code == 403
    assert "image-level grant" in response.json()["detail"]


def test_a_refused_retention_is_recorded_in_the_audit_log(
    client: TestClient, admin_headers: dict, permitted_source: KnowledgeSource
):
    """An attempt to keep unauthorised material must be visible."""
    asset = _register(
        client, admin_headers, permitted_source.id, "https://permitted.example.org/a.png"
    )
    _upload(client, admin_headers, asset["id"], encode(structured(0.0)))

    logs = client.get(
        "/api/v1/audit-logs",
        headers=admin_headers,
        params={"action": "image.retention_blocked"},
    ).json()
    assert logs["total"] >= 1


def test_fingerprinting_without_retention_succeeds(
    client: TestClient, admin_headers: dict, permitted_source: KnowledgeSource
):
    asset = _register(
        client, admin_headers, permitted_source.id, "https://permitted.example.org/a.png"
    )
    response = _upload(
        client, admin_headers, asset["id"], encode(structured(0.0)), store_binary=False
    )

    assert response.status_code == 200
    body = response.json()
    assert body["width"] == 400
    assert body["height"] == 300
    assert body["image_format"] == "PNG"
    assert len(body["content_sha256"]) == 64
    assert body["is_downloaded"] is False


def test_retention_succeeds_once_an_image_grant_is_recorded(
    client: TestClient,
    admin_headers: dict,
    permitted_source: KnowledgeSource,
    admin_user,
    db: Session,
):
    record_permission(
        db,
        source=permitted_source,
        status="extraction_allowed",
        recorded_by=admin_user,
        basis="Written permission from the department, reference AG/2026/114.",
        image_level_permission=True,
    )
    db.commit()
    asset = _register(
        client, admin_headers, permitted_source.id, "https://permitted.example.org/a.png"
    )

    response = _upload(client, admin_headers, asset["id"], encode(structured(0.0)))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["is_downloaded"] is True
    assert body["storage_key"]


def test_an_empty_upload_is_rejected(
    client: TestClient, admin_headers: dict, permitted_source: KnowledgeSource
):
    asset = _register(
        client, admin_headers, permitted_source.id, "https://permitted.example.org/a.png"
    )
    response = _upload(client, admin_headers, asset["id"], b"", store_binary=False)
    assert response.status_code == 400


def test_a_corrupt_upload_records_the_failure_and_still_returns_200(
    client: TestClient, admin_headers: dict, permitted_source: KnowledgeSource
):
    """Not an HTTP error: the request succeeded, the image did not decode."""
    asset = _register(
        client, admin_headers, permitted_source.id, "https://permitted.example.org/a.png"
    )
    response = _upload(
        client, admin_headers, asset["id"], b"definitely not an image", store_binary=False
    )

    assert response.status_code == 200
    body = response.json()
    assert body["analysis_error"]
    assert body["content_sha256"] is None


# --- duplicates and review ------------------------------------------------


def test_duplicate_candidates_are_proposed_but_not_merged(
    client: TestClient, admin_headers: dict, permitted_source: KnowledgeSource
):
    data = encode(structured(0.0))
    first = _register(
        client, admin_headers, permitted_source.id, "https://permitted.example.org/1.png"
    )
    second = _register(
        client, admin_headers, permitted_source.id, "https://permitted.example.org/2.png"
    )
    _upload(client, admin_headers, first["id"], data, store_binary=False)
    _upload(client, admin_headers, second["id"], data, store_binary=False)

    body = client.get(
        "/api/v1/images/duplicates/candidates", headers=admin_headers
    ).json()
    assert body["total"] == 1
    assert body["items"][0]["kind"] == "exact"

    # Still unmerged.
    for image_id in (first["id"], second["id"]):
        current = client.get(f"/api/v1/images/{image_id}", headers=admin_headers).json()
        assert current["duplicate_of_id"] is None


def test_a_reviewer_can_confirm_a_duplicate(
    client: TestClient, reviewer_headers: dict, permitted_source: KnowledgeSource
):
    data = encode(structured(0.0))
    original = _register(
        client, reviewer_headers, permitted_source.id, "https://permitted.example.org/1.png"
    )
    copy = _register(
        client, reviewer_headers, permitted_source.id, "https://permitted.example.org/2.png"
    )
    _upload(client, reviewer_headers, original["id"], data, store_binary=False)
    _upload(client, reviewer_headers, copy["id"], data, store_binary=False)

    response = client.post(
        f"/api/v1/images/{copy['id']}/duplicate-of",
        headers=reviewer_headers,
        json={"original_image_id": original["id"], "notes": "Same file, two pages."},
    )
    assert response.status_code == 200
    assert response.json()["duplicate_of_id"] == original["id"]


def test_reviewing_records_the_decision_and_the_label(
    client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource
):
    asset = _register(
        client, admin_headers, tnau_source.id, "https://agritech.tnau.ac.in/images/a.jpg"
    )
    response = client.post(
        f"/api/v1/images/{asset['id']}/review",
        headers=admin_headers,
        json={"verified": True, "subject_label": "Paddy leaf"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["verification_status"] == "human_reviewed"
    assert body["subject_label"] == "Paddy leaf"
    assert body["reviewed_at"] is not None


def test_statistics_on_an_empty_library_report_zero(
    client: TestClient, admin_headers: dict
):
    body = client.get("/api/v1/images/statistics", headers=admin_headers).json()
    assert body["total"] == 0
    assert body["by_format"] == {}
    assert body["binaries_retained"] == 0


def test_statistics_reflect_real_rows(
    client: TestClient, admin_headers: dict, permitted_source: KnowledgeSource, db: Session
):
    asset = _register(
        client, admin_headers, permitted_source.id, "https://permitted.example.org/a.png"
    )
    _upload(client, admin_headers, asset["id"], encode(structured(0.0)), store_binary=False)

    body = client.get("/api/v1/images/statistics", headers=admin_headers).json()
    assert body["total"] == 1
    assert body["analysed"] == 1
    assert body["binaries_retained"] == 0
    assert body["by_format"] == {"PNG": 1}
    assert db.query(ImageAsset).count() == 1


def test_the_overview_reports_the_image_library_as_available(
    client: TestClient, admin_headers: dict
):
    body = client.get("/api/v1/overview", headers=admin_headers).json()
    module = next(m for m in body["modules"] if m["key"] == "image-library")
    assert module["state"] == "available"
