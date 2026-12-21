"""The research HTTP surface."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import KnowledgeClaim, SourceDocument, UserRole
from tests.conftest import _make_user, auth_headers


@pytest.fixture
def reviewer_headers(client: TestClient, db: Session) -> dict:
    user = _make_user(db, UserRole.REVIEWER, "research-reviewer@foundry.test")
    return auth_headers(client, user.email)


def _create(client, headers, title, **extra):
    response = client.post(
        "/api/v1/research/studies", headers=headers, json={"title": title, **extra}
    )
    assert response.status_code == 201, response.text
    return response.json()


# --- routing and auth -----------------------------------------------------


def test_literal_paths_are_not_swallowed_by_the_study_id_route(
    client: TestClient, admin_headers: dict
):
    """"dois" and "claims" are not UUIDs; declaration order has to protect them."""
    assert (
        client.get(
            "/api/v1/research/dois/validate",
            headers=admin_headers,
            params={"value": "10.1016/a.1"},
        ).status_code
        == 200
    )
    assert client.get("/api/v1/research/statistics", headers=admin_headers).status_code == 200


def test_research_endpoints_require_authentication(client: TestClient):
    for path in ("/api/v1/research/studies", "/api/v1/research/statistics"):
        assert client.get(path).status_code == 401, path


def test_a_viewer_may_read_but_not_create(client: TestClient, viewer_headers: dict):
    assert client.get("/api/v1/research/studies", headers=viewer_headers).status_code == 200
    blocked = client.post(
        "/api/v1/research/studies", headers=viewer_headers, json={"title": "A study"}
    )
    assert blocked.status_code == 403


# --- DOI validation -------------------------------------------------------


def test_doi_validation_canonicalises_without_storing(
    client: TestClient, admin_headers: dict
):
    body = client.get(
        "/api/v1/research/dois/validate",
        headers=admin_headers,
        params={"value": "https://doi.org/10.1016/J.FCR.2020.1"},
    ).json()

    assert body["valid"] is True
    assert body["doi"] == "10.1016/J.FCR.2020.1"
    assert body["normalised"] == "10.1016/j.fcr.2020.1"
    assert body["url"] == "https://doi.org/10.1016/J.FCR.2020.1"
    # Nothing was looked up, and the response says so rather than implying
    # the paper was confirmed to exist.
    assert "Existence is not checked" in body["reason"]
    assert client.get("/api/v1/research/studies", headers=admin_headers).json()["total"] == 0


def test_a_malformed_doi_is_reported_as_invalid_with_a_reason(
    client: TestClient, admin_headers: dict
):
    body = client.get(
        "/api/v1/research/dois/validate", headers=admin_headers, params={"value": "nope"}
    ).json()
    assert body["valid"] is False
    assert body["doi"] is None
    assert body["reason"]


# --- studies --------------------------------------------------------------


def test_a_created_study_starts_unverified(client: TestClient, admin_headers: dict):
    body = _create(client, admin_headers, "Nitrogen trial", doi="10.1016/a.1")

    assert body["verification_status"] == "unverified"
    assert body["is_retracted"] is False
    assert body["citing_claims"] == 0
    assert body["normalised_doi"] == "10.1016/a.1"


def test_creating_the_same_doi_twice_returns_the_canonical_record(
    client: TestClient, admin_headers: dict
):
    first = _create(client, admin_headers, "Nitrogen trial", doi="10.1016/a.1")
    second = _create(
        client, admin_headers, "Nitrogen trial again", doi="https://doi.org/10.1016/A.1"
    )
    assert first["id"] == second["id"]


def test_a_malformed_doi_is_a_400(client: TestClient, admin_headers: dict):
    response = client.post(
        "/api/v1/research/studies",
        headers=admin_headers,
        json={"title": "A study", "doi": "not-a-doi"},
    )
    assert response.status_code == 400


def test_a_missing_study_is_a_404(client: TestClient, admin_headers: dict):
    assert (
        client.get(
            f"/api/v1/research/studies/{uuid.uuid4()}", headers=admin_headers
        ).status_code
        == 404
    )


def test_studies_can_be_filtered_by_doi_presence(
    client: TestClient, admin_headers: dict
):
    _create(client, admin_headers, "With a DOI", doi="10.1016/a.1")
    _create(client, admin_headers, "Grey literature bulletin")

    with_doi = client.get(
        "/api/v1/research/studies", headers=admin_headers, params={"has_doi": True}
    ).json()
    without = client.get(
        "/api/v1/research/studies", headers=admin_headers, params={"has_doi": False}
    ).json()

    assert [s["title"] for s in with_doi["items"]] == ["With a DOI"]
    assert [s["title"] for s in without["items"]] == ["Grey literature bulletin"]


def test_reviewing_a_study_records_the_decision(
    client: TestClient, reviewer_headers: dict
):
    study = _create(client, reviewer_headers, "Nitrogen trial", doi="10.1016/a.1")
    response = client.post(
        f"/api/v1/research/studies/{study['id']}/review",
        headers=reviewer_headers,
        json={"verified": True, "notes": "Methodology checked."},
    )
    assert response.status_code == 200
    assert response.json()["verification_status"] == "human_reviewed"


# --- citation and the guidance boundary -----------------------------------


def test_citing_a_study_creates_unverified_evidence(
    client: TestClient, reviewer_headers: dict, claim: KnowledgeClaim
):
    study = _create(
        client,
        reviewer_headers,
        "Nitrogen trial",
        doi="10.1016/a.1",
        evidence_class="peer_reviewed",
    )
    response = client.post(
        f"/api/v1/research/studies/{study['id']}/cite",
        headers=reviewer_headers,
        json={"claim_id": str(claim.id)},
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["verification_status"] == "unverified"
    assert "does not make a claim verified" in body["notice"]


def test_claim_support_reports_research_only_backing(
    client: TestClient, reviewer_headers: dict, claim: KnowledgeClaim
):
    study = _create(
        client,
        reviewer_headers,
        "Nitrogen trial",
        doi="10.1016/a.1",
        evidence_class="peer_reviewed",
    )
    client.post(
        f"/api/v1/research/studies/{study['id']}/cite",
        headers=reviewer_headers,
        json={"claim_id": str(claim.id)},
    )

    body = client.get(
        f"/api/v1/research/claims/{claim.id}/support", headers=reviewer_headers
    ).json()
    assert body["primary_research_only"] is True
    assert body["may_present_as_extension_guidance"] is False
    assert body["corroborated"] is False


def test_claim_support_for_an_unknown_claim_is_a_404(
    client: TestClient, admin_headers: dict
):
    assert (
        client.get(
            f"/api/v1/research/claims/{uuid.uuid4()}/support", headers=admin_headers
        ).status_code
        == 404
    )


# --- retraction -----------------------------------------------------------


def test_a_retraction_reports_the_claims_that_need_rereview(
    client: TestClient, reviewer_headers: dict, claim: KnowledgeClaim
):
    study = _create(client, reviewer_headers, "Nitrogen trial", doi="10.1016/a.1")
    client.post(
        f"/api/v1/research/studies/{study['id']}/cite",
        headers=reviewer_headers,
        json={"claim_id": str(claim.id)},
    )

    response = client.post(
        f"/api/v1/research/studies/{study['id']}/retraction",
        headers=reviewer_headers,
        json={"notes": "Retraction notice published in volume 290."},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["is_retracted"] is True
    assert body["affected_claims"] == 1
    assert str(claim.id) in body["affected_claim_ids"]

    # The study is kept, not deleted.
    assert (
        client.get(
            f"/api/v1/research/studies/{study['id']}", headers=reviewer_headers
        ).status_code
        == 200
    )


def test_a_retraction_without_notes_is_rejected(
    client: TestClient, reviewer_headers: dict
):
    study = _create(client, reviewer_headers, "Nitrogen trial", doi="10.1016/a.1")
    response = client.post(
        f"/api/v1/research/studies/{study['id']}/retraction",
        headers=reviewer_headers,
        json={"notes": ""},
    )
    assert response.status_code == 422


def test_citing_a_retracted_study_is_a_409(
    client: TestClient, reviewer_headers: dict, claim: KnowledgeClaim
):
    study = _create(client, reviewer_headers, "Withdrawn trial", doi="10.1016/a.1")
    client.post(
        f"/api/v1/research/studies/{study['id']}/retraction",
        headers=reviewer_headers,
        json={"notes": "Retracted by the journal."},
    )

    response = client.post(
        f"/api/v1/research/studies/{study['id']}/cite",
        headers=reviewer_headers,
        json={"claim_id": str(claim.id)},
    )
    assert response.status_code == 409
    assert "retracted" in response.json()["detail"]


# --- document DOIs and statistics -----------------------------------------


def test_dois_cited_in_a_document_are_listed(
    client: TestClient, admin_headers: dict, sectioned_document: SourceDocument, db: Session
):
    from app.database.models import DocumentSection

    db.add(
        DocumentSection(
            document_id=sectioned_document.id,
            ordinal=99,
            kind="reference",
            text="See 10.1016/j.fcr.2020.107890 for the trial data.",
            section_path="References",
            language="en",
        )
    )
    db.commit()

    body = client.get(
        f"/api/v1/research/documents/{sectioned_document.id}/dois", headers=admin_headers
    ).json()
    assert body["dois"] == ["10.1016/j.fcr.2020.107890"]


def test_statistics_on_an_empty_library_report_zero(
    client: TestClient, admin_headers: dict
):
    body = client.get("/api/v1/research/statistics", headers=admin_headers).json()
    assert body["total"] == 0
    assert body["by_evidence_class"] == {}


def test_the_overview_reports_research_as_available(
    client: TestClient, admin_headers: dict
):
    body = client.get("/api/v1/overview", headers=admin_headers).json()
    module = next(m for m in body["modules"] if m["key"] == "research")
    assert module["state"] == "available"
