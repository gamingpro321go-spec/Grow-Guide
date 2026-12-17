"""Knowledge graph HTTP surface.

Covers the things a router can get wrong even when the service is correct:
role enforcement, 404s for dangling provenance, and that the explorer is
served measured counts rather than invented ones.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import (
    EntityType,
    KnowledgeClaim,
    RelationshipType,
    SourceDocument,
    UserRole,
)
from app.knowledge import graph as g
from tests.conftest import _make_user, auth_headers


@pytest.fixture
def reviewer_headers(client: TestClient, db: Session) -> dict:
    user = _make_user(db, UserRole.REVIEWER, "graph-reviewer@foundry.test")
    return auth_headers(client, user.email)


def _create_entity(client, headers, name, entity_type="crop", **extra):
    response = client.post(
        "/api/v1/graph/entities",
        headers=headers,
        json={"entity_type": entity_type, "name": name, **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


# --- vocabulary and statistics -------------------------------------------


def test_vocabulary_is_served_from_the_enums(client: TestClient, admin_headers: dict):
    """The dashboard must never hard-code types the backend would reject."""
    response = client.get("/api/v1/graph/vocabulary", headers=admin_headers)
    assert response.status_code == 200
    body = response.json()

    assert set(body["entity_types"]) == {e.value for e in EntityType}
    assert set(body["relationship_types"]) == {r.value for r in RelationshipType}
    assert set(body["conflict_candidate_types"]).issubset(set(body["relationship_types"]))


def test_statistics_on_an_empty_graph_report_zero(client: TestClient, admin_headers: dict):
    """An empty graph says so. It does not get populated to look alive."""
    response = client.get("/api/v1/graph/statistics", headers=admin_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["entities"] == 0
    assert body["relationships"] == 0
    assert body["by_entity_type"] == {}
    assert body["unattributed_relationships"] == 0


# --- authentication and roles --------------------------------------------


def test_graph_endpoints_require_authentication(client: TestClient):
    for path in (
        "/api/v1/graph/entities",
        "/api/v1/graph/statistics",
        "/api/v1/graph/vocabulary",
        "/api/v1/graph/relationships",
        "/api/v1/graph/conflicts",
    ):
        assert client.get(path).status_code == 401, path


def test_a_viewer_may_read_but_not_write(client: TestClient, viewer_headers: dict):
    assert client.get("/api/v1/graph/entities", headers=viewer_headers).status_code == 200

    blocked = client.post(
        "/api/v1/graph/entities",
        headers=viewer_headers,
        json={"entity_type": "crop", "name": "Paddy"},
    )
    assert blocked.status_code == 403


def test_a_reviewer_may_write(client: TestClient, reviewer_headers: dict):
    _create_entity(client, reviewer_headers, "Paddy")


# --- entities -------------------------------------------------------------


def test_creating_a_duplicate_name_returns_the_canonical_node(
    client: TestClient, admin_headers: dict
):
    first = _create_entity(client, admin_headers, "Oryza sativa")
    second = _create_entity(client, admin_headers, "  oryza   SATIVA. ")
    assert first["id"] == second["id"]


def test_a_blank_entity_name_is_rejected(client: TestClient, admin_headers: dict):
    response = client.post(
        "/api/v1/graph/entities",
        headers=admin_headers,
        json={"entity_type": "crop", "name": "   "},
    )
    assert response.status_code == 422


def test_an_unknown_entity_type_is_rejected(client: TestClient, admin_headers: dict):
    response = client.post(
        "/api/v1/graph/entities",
        headers=admin_headers,
        json={"entity_type": "spaceship", "name": "Paddy"},
    )
    assert response.status_code == 422


def test_a_manually_created_entity_starts_unverified(
    client: TestClient, admin_headers: dict
):
    entity = _create_entity(client, admin_headers, "Paddy")
    assert entity["verification_status"] == "unverified"
    assert entity["created_method"] == "manual"


def test_entity_search_filters_by_type(client: TestClient, admin_headers: dict):
    _create_entity(client, admin_headers, "Paddy", "crop")
    _create_entity(client, admin_headers, "Clay loam", "soil_type")

    response = client.get(
        "/api/v1/graph/entities", headers=admin_headers, params={"entity_type": "soil_type"}
    )
    assert [e["name"] for e in response.json()["items"]] == ["Clay loam"]


def test_a_missing_entity_is_a_404(client: TestClient, admin_headers: dict):
    response = client.get(
        f"/api/v1/graph/entities/{uuid.uuid4()}", headers=admin_headers
    )
    assert response.status_code == 404


def test_reviewing_an_entity_records_the_reviewer(
    client: TestClient, admin_headers: dict
):
    entity = _create_entity(client, admin_headers, "Paddy")
    response = client.post(
        f"/api/v1/graph/entities/{entity['id']}/review",
        headers=admin_headers,
        json={"verified": True, "notes": "Checked against the TNAU crop list."},
    )
    assert response.status_code == 200
    assert response.json()["verification_status"] == "human_reviewed"
    assert response.json()["reviewed_at"] is not None


def test_expert_review_is_distinct_from_ordinary_review(
    client: TestClient, admin_headers: dict
):
    entity = _create_entity(client, admin_headers, "Paddy")
    response = client.post(
        f"/api/v1/graph/entities/{entity['id']}/review",
        headers=admin_headers,
        json={"verified": True, "expert": True},
    )
    assert response.json()["verification_status"] == "expert_verified"


def test_entity_events_are_readable(client: TestClient, admin_headers: dict):
    entity = _create_entity(client, admin_headers, "Paddy")
    response = client.get(
        f"/api/v1/graph/entities/{entity['id']}/events", headers=admin_headers
    )
    assert response.status_code == 200
    assert [e["action"] for e in response.json()] == ["created"]


def test_merge_endpoint_folds_one_entity_into_another(
    client: TestClient, admin_headers: dict
):
    keep = _create_entity(client, admin_headers, "Paddy")
    merge = _create_entity(client, admin_headers, "Rice crop")

    response = client.post(
        f"/api/v1/graph/entities/{keep['id']}/merge",
        headers=admin_headers,
        json={"merge_entity_id": merge["id"], "reason": "Same crop, two spellings."},
    )
    assert response.status_code == 200
    assert "Rice crop" in response.json()["aliases"]

    folded = client.get(
        f"/api/v1/graph/entities/{merge['id']}", headers=admin_headers
    ).json()
    assert folded["merged_into_id"] == keep["id"]


def test_merging_mismatched_types_is_a_400(client: TestClient, admin_headers: dict):
    crop = _create_entity(client, admin_headers, "Neem crop", "crop")
    tree = _create_entity(client, admin_headers, "Neem tree", "tree")
    response = client.post(
        f"/api/v1/graph/entities/{crop['id']}/merge",
        headers=admin_headers,
        json={"merge_entity_id": tree["id"], "reason": "Same plant."},
    )
    assert response.status_code == 400


# --- relationships --------------------------------------------------------


def test_a_relationship_without_provenance_is_a_400(
    client: TestClient, admin_headers: dict
):
    crop = _create_entity(client, admin_headers, "Paddy", "crop")
    soil = _create_entity(client, admin_headers, "Clay loam", "soil_type")

    response = client.post(
        "/api/v1/graph/relationships",
        headers=admin_headers,
        json={
            "subject_entity_id": crop["id"],
            "relationship_type": "grows_in_soil",
            "object_entity_id": soil["id"],
        },
    )
    assert response.status_code == 400
    assert "provenance" in response.json()["detail"]


def test_provenance_pointing_at_a_missing_document_is_a_404(
    client: TestClient, admin_headers: dict
):
    """A dangling reference would make the edge untraceable."""
    crop = _create_entity(client, admin_headers, "Paddy", "crop")
    soil = _create_entity(client, admin_headers, "Clay loam", "soil_type")

    response = client.post(
        "/api/v1/graph/relationships",
        headers=admin_headers,
        json={
            "subject_entity_id": crop["id"],
            "relationship_type": "grows_in_soil",
            "object_entity_id": soil["id"],
            "source_document_id": str(uuid.uuid4()),
        },
    )
    assert response.status_code == 404
    assert "document" in response.json()["detail"].lower()


def test_provenance_pointing_at_a_missing_claim_is_a_404(
    client: TestClient, admin_headers: dict
):
    crop = _create_entity(client, admin_headers, "Paddy", "crop")
    nutrient = _create_entity(client, admin_headers, "Nitrogen", "nutrient")

    response = client.post(
        "/api/v1/graph/relationships",
        headers=admin_headers,
        json={
            "subject_entity_id": crop["id"],
            "relationship_type": "requires_nutrient",
            "object_entity_id": nutrient["id"],
            "claim_id": str(uuid.uuid4()),
        },
    )
    assert response.status_code == 404


def test_a_relationship_with_a_real_document_is_created(
    client: TestClient, admin_headers: dict, document: SourceDocument
):
    crop = _create_entity(client, admin_headers, "Paddy", "crop")
    soil = _create_entity(client, admin_headers, "Clay loam", "soil_type")

    response = client.post(
        "/api/v1/graph/relationships",
        headers=admin_headers,
        json={
            "subject_entity_id": crop["id"],
            "relationship_type": "grows_in_soil",
            "object_entity_id": soil["id"],
            "source_document_id": str(document.id),
            "qualifiers": {"region": "Tamil Nadu"},
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["subject_name"] == "Paddy"
    assert body["object_name"] == "Clay loam"
    assert body["verification_status"] == "unverified"
    assert body["qualifiers"] == {"region": "Tamil Nadu"}


def test_a_relationship_can_cite_a_claim(
    client: TestClient, admin_headers: dict, claim: KnowledgeClaim
):
    """The graph and the claims describe the same world; the link is real."""
    crop = _create_entity(client, admin_headers, "Paddy", "crop")
    nutrient = _create_entity(client, admin_headers, "Nitrogen", "nutrient")

    response = client.post(
        "/api/v1/graph/relationships",
        headers=admin_headers,
        json={
            "subject_entity_id": crop["id"],
            "relationship_type": "requires_nutrient",
            "object_entity_id": nutrient["id"],
            "claim_id": str(claim.id),
        },
    )
    assert response.status_code == 201
    assert response.json()["claim_id"] == str(claim.id)


def test_confidence_outside_zero_to_one_is_rejected(
    client: TestClient, admin_headers: dict, document: SourceDocument
):
    crop = _create_entity(client, admin_headers, "Paddy", "crop")
    soil = _create_entity(client, admin_headers, "Clay loam", "soil_type")
    response = client.post(
        "/api/v1/graph/relationships",
        headers=admin_headers,
        json={
            "subject_entity_id": crop["id"],
            "relationship_type": "grows_in_soil",
            "object_entity_id": soil["id"],
            "source_document_id": str(document.id),
            "confidence": 1.7,
        },
    )
    assert response.status_code == 422


def test_retiring_a_relationship_requires_a_reason(
    client: TestClient, admin_headers: dict, document: SourceDocument, db: Session
):
    crop = _create_entity(client, admin_headers, "Paddy", "crop")
    soil = _create_entity(client, admin_headers, "Clay loam", "soil_type")
    rel = client.post(
        "/api/v1/graph/relationships",
        headers=admin_headers,
        json={
            "subject_entity_id": crop["id"],
            "relationship_type": "grows_in_soil",
            "object_entity_id": soil["id"],
            "source_document_id": str(document.id),
        },
    ).json()

    without_reason = client.post(
        f"/api/v1/graph/relationships/{rel['id']}/retire",
        headers=admin_headers,
        json={"reason": ""},
    )
    assert without_reason.status_code == 422

    retired = client.post(
        f"/api/v1/graph/relationships/{rel['id']}/retire",
        headers=admin_headers,
        json={"reason": "Superseded by the 2024 package of practices."},
    )
    assert retired.status_code == 200
    assert retired.json()["is_active"] is False

    # Retired edges are hidden from the default listing but still retrievable.
    default = client.get("/api/v1/graph/relationships", headers=admin_headers).json()
    assert default["total"] == 0
    including = client.get(
        "/api/v1/graph/relationships",
        headers=admin_headers,
        params={"include_retired": True},
    ).json()
    assert including["total"] == 1


# --- traversal and conflicts ---------------------------------------------


def test_traversal_returns_nodes_and_edges(
    client: TestClient, admin_headers: dict, document: SourceDocument, db: Session
):
    crop, _ = g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy")
    pest, _ = g.upsert_entity(
        db, entity_type=EntityType.PEST, name="Brown planthopper"
    )
    g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.AFFECTED_BY_PEST,
        object_=pest,
        source_document_id=document.id,
    )
    db.commit()

    response = client.get(
        f"/api/v1/graph/entities/{crop.id}/graph",
        headers=admin_headers,
        params={"depth": 1},
    )
    assert response.status_code == 200
    body = response.json()
    assert {n["name"] for n in body["nodes"]} == {"Paddy", "Brown planthopper"}
    assert len(body["edges"]) == 1
    assert body["edges"][0]["from_id"] == str(crop.id)
    assert body["edges"][0]["to_id"] == str(pest.id)
    assert body["truncated"] is False


def test_traversal_depth_beyond_the_maximum_is_rejected(
    client: TestClient, admin_headers: dict
):
    entity = _create_entity(client, admin_headers, "Paddy")
    response = client.get(
        f"/api/v1/graph/entities/{entity['id']}/graph",
        headers=admin_headers,
        params={"depth": 99},
    )
    assert response.status_code == 422


def test_conflicts_endpoint_reports_a_genuine_contradiction(
    client: TestClient,
    admin_headers: dict,
    db: Session,
    document: SourceDocument,
    second_document: SourceDocument,
):
    crop, _ = g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy")
    nitrogen, _ = g.upsert_entity(db, entity_type=EntityType.NUTRIENT, name="Nitrogen")
    for doc, value in ((document, "120 kg/ha"), (second_document, "150 kg/ha")):
        g.add_relationship(
            db,
            subject=crop,
            relationship_type=RelationshipType.REQUIRES_NUTRIENT,
            object_=nitrogen,
            attributes={"value": value},
            qualifiers={"region": "Tamil Nadu"},
            source_document_id=doc.id,
        )
    db.commit()

    response = client.get("/api/v1/graph/conflicts", headers=admin_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["subject_name"] == "Paddy"
    assert body["items"][0]["shared_qualifiers"] == {"region": "Tamil Nadu"}

    # Reporting a conflict must not resolve it.
    listing = client.get("/api/v1/graph/relationships", headers=admin_headers).json()
    assert listing["total"] == 2


def test_statistics_reflect_real_rows(
    client: TestClient, admin_headers: dict, db: Session, document: SourceDocument
):
    crop, _ = g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy")
    pest, _ = g.upsert_entity(db, entity_type=EntityType.PEST, name="Stem borer")
    g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.AFFECTED_BY_PEST,
        object_=pest,
        source_document_id=document.id,
    )
    db.commit()

    body = client.get("/api/v1/graph/statistics", headers=admin_headers).json()
    assert body["entities"] == 2
    assert body["relationships"] == 1
    assert body["by_entity_type"] == {"crop": 1, "pest": 1}
    assert body["by_relationship_type"] == {"affected_by_pest": 1}
    assert body["awaiting_review"] == 2
    assert body["unattributed_relationships"] == 0


def test_entity_relationship_listing_includes_both_directions(
    client: TestClient, admin_headers: dict, db: Session, document: SourceDocument
):
    crop, _ = g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy")
    pest, _ = g.upsert_entity(db, entity_type=EntityType.PEST, name="Stem borer")
    treatment, _ = g.upsert_entity(
        db, entity_type=EntityType.TREATMENT, name="Neem oil spray"
    )
    g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.AFFECTED_BY_PEST,
        object_=pest,
        source_document_id=document.id,
    )
    g.add_relationship(
        db,
        subject=treatment,
        relationship_type=RelationshipType.TREATMENT_ADDRESSES,
        object_=pest,
        source_document_id=document.id,
    )
    db.commit()

    body = client.get(
        f"/api/v1/graph/entities/{pest.id}/relationships", headers=admin_headers
    ).json()
    assert body["total"] == 2


# --- integration with the platform inventory ------------------------------


def test_the_overview_reports_the_graph_as_available_and_counts_it(
    client: TestClient, admin_headers: dict, db: Session, document: SourceDocument
):
    """The dashboard inventory must reflect what is actually built."""
    crop, _ = g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy")
    pest, _ = g.upsert_entity(db, entity_type=EntityType.PEST, name="Stem borer")
    g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.AFFECTED_BY_PEST,
        object_=pest,
        source_document_id=document.id,
    )
    db.commit()

    body = client.get("/api/v1/overview", headers=admin_headers).json()
    module = next(m for m in body["modules"] if m["key"] == "knowledge-graph")

    assert module["state"] == "available"
    assert body["counts"]["graph_entities"] == 2
    assert body["counts"]["graph_relationships"] == 1
