"""The unauthenticated mobile surface for answers and graph browsing.

These endpoints are reachable without a credential, so the gates are the whole
test. Two things must hold absolutely:

* Only sources with a recorded **redistribution** grant contribute. Internal
  extraction permission is not permission to send text to someone's phone.
* Only human-verified graph facts are returned. A machine-extracted candidate
  is exactly what a farmer must never be shown.
"""
from __future__ import annotations

import urllib.error

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.ai import providers
from app.database.models import (
    EntityType,
    KnowledgeSource,
    PermissionStatus,
    RelationshipType,
    SourceDocument,
    User,
)
from app.knowledge import graph as g


@pytest.fixture(autouse=True)
def _no_model(monkeypatch):
    """Production has no reachable model; answers must still work."""
    providers.reset_probe_cache()

    def boom(*_a, **_k):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(providers, "_request", boom)
    yield
    providers.reset_probe_cache()


def _make_redistributable(db: Session, source: KnowledgeSource) -> None:
    source.permission_status = PermissionStatus.REDISTRIBUTION_ALLOWED
    db.commit()


# --- the redistribution gate ----------------------------------------------


def test_extraction_permission_alone_does_not_reach_the_phone(
    client: TestClient, sectioned_document: SourceDocument, permitted_source: KnowledgeSource
):
    """The most important test on this surface.

    extraction_allowed lets the platform process the text internally. Serving
    it to an installed app is redistribution and needs its own grant. If this
    ever passes material through, an internal permission has silently become a
    public one.
    """
    assert permitted_source.permission_status is PermissionStatus.EXTRACTION_ALLOWED

    body = client.post(
        "/api/v1/mobile/ask", json={"question": "nitrogen split doses"}
    ).json()

    assert body["mode"] == "no_answer"
    assert body["citations"] == []
    assert "120 kg/ha" not in body["answer"]


def test_a_redistribution_grant_lets_the_passage_through(
    client: TestClient,
    db: Session,
    sectioned_document: SourceDocument,
    permitted_source: KnowledgeSource,
):
    _make_redistributable(db, permitted_source)

    body = client.post(
        "/api/v1/mobile/ask", json={"question": "nitrogen split doses"}
    ).json()

    assert body["mode"] == "extractive"
    assert body["citations"]
    assert "120 kg/ha" in body["answer"]
    assert body["citations"][0]["source_name"] == "Permitted Extension Portal"


def test_the_answer_states_the_attribution_requirement(
    client: TestClient, db: Session, sectioned_document: SourceDocument, permitted_source
):
    _make_redistributable(db, permitted_source)
    body = client.post(
        "/api/v1/mobile/ask", json={"question": "nitrogen split doses"}
    ).json()

    assert "granted redistribution" in body["redistribution_notice"]
    assert "Attribution" in body["redistribution_notice"]


def test_every_mobile_answer_states_it_is_unverified(
    client: TestClient, db: Session, sectioned_document: SourceDocument, permitted_source
):
    _make_redistributable(db, permitted_source)
    body = client.post(
        "/api/v1/mobile/ask", json={"question": "nitrogen split doses"}
    ).json()
    assert "not approved agricultural advice" in body["verification_notice"]


# --- never fabricating ----------------------------------------------------


def test_with_nothing_collected_the_app_is_told_so_rather_than_guessed_at(
    client: TestClient,
):
    """A fabricated answer reaching someone about to apply a chemical is the
    single worst outcome this platform could produce."""
    body = client.post(
        "/api/v1/mobile/ask",
        json={"question": "How much nitrogen does transplanted paddy need?"},
    ).json()

    assert body["mode"] == "no_answer"
    assert body["generated"] is False
    assert body["citations"] == []


def test_a_model_is_never_consulted_when_nothing_was_retrieved(
    client: TestClient, monkeypatch
):
    calls = {"n": 0}

    def must_not_be_called(*_a, **_k):
        calls["n"] += 1
        return {"response": "Apply 150 kg/ha.", "model": "llama3.2"}

    monkeypatch.setattr(providers, "_request", must_not_be_called)
    body = client.post(
        "/api/v1/mobile/ask", json={"question": "nitrogen for paddy"}
    ).json()

    assert calls["n"] == 0
    assert "150" not in body["answer"]


def test_a_question_that_is_too_short_is_rejected(client: TestClient):
    response = client.post("/api/v1/mobile/ask", json={"question": "a"})
    assert response.status_code == 422


def test_the_ask_endpoint_needs_no_credential(client: TestClient):
    """An APK must never carry an administrative credential."""
    response = client.post(
        "/api/v1/mobile/ask", json={"question": "nitrogen for paddy"}
    )
    assert response.status_code == 200


# --- the verification gate on graph browsing -----------------------------


def test_unverified_entities_are_not_served_to_the_app(
    client: TestClient, db: Session
):
    """A candidate awaiting review is not knowledge."""
    g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy", created_method="ai")
    db.commit()

    body = client.get("/api/v1/mobile/graph/entities").json()
    assert body["count"] == 0


def test_verified_entities_are_served(
    client: TestClient, db: Session, admin_user: User
):
    entity, _ = g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy")
    g.review_entity(db, entity=entity, verified=True, reviewer=admin_user)
    db.commit()

    body = client.get("/api/v1/mobile/graph/entities").json()
    assert [e["name"] for e in body["entities"]] == ["Paddy"]
    assert body["entities"][0]["verification_status"] == "human_reviewed"


def test_entity_search_matches_the_normalised_name(
    client: TestClient, db: Session, admin_user: User
):
    entity, _ = g.upsert_entity(db, entity_type=EntityType.CROP, name="Oryza sativa")
    g.review_entity(db, entity=entity, verified=True, reviewer=admin_user)
    db.commit()

    found = client.get("/api/v1/mobile/graph/entities", params={"q": "ORYZA"}).json()
    missing = client.get("/api/v1/mobile/graph/entities", params={"q": "wheat"}).json()

    assert found["count"] == 1
    assert missing["count"] == 0


def test_an_unknown_entity_type_is_rejected(client: TestClient):
    response = client.get(
        "/api/v1/mobile/graph/entities", params={"entity_type": "spaceship"}
    )
    assert response.status_code == 422


def test_an_unverified_entity_cannot_be_opened_by_id(
    client: TestClient, db: Session
):
    entity, _ = g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy")
    db.commit()

    response = client.get(f"/api/v1/mobile/graph/entities/{entity.id}/related")
    assert response.status_code == 404


def test_only_verified_relationships_are_returned(
    client: TestClient, db: Session, admin_user: User, document: SourceDocument
):
    crop, _ = g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy")
    verified_pest, _ = g.upsert_entity(
        db, entity_type=EntityType.PEST, name="Brown planthopper"
    )
    unverified_pest, _ = g.upsert_entity(
        db, entity_type=EntityType.PEST, name="Unreviewed pest"
    )
    g.review_entity(db, entity=crop, verified=True, reviewer=admin_user)

    good, _ = g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.AFFECTED_BY_PEST,
        object_=verified_pest,
        source_document_id=document.id,
    )
    g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.AFFECTED_BY_PEST,
        object_=unverified_pest,
        source_document_id=document.id,
    )
    g.review_relationship(db, relationship=good, verified=True, reviewer=admin_user)
    db.commit()

    body = client.get(f"/api/v1/mobile/graph/entities/{crop.id}/related").json()

    assert body["count"] == 1
    assert body["related"][0]["name"] == "Brown planthopper"
    assert body["related"][0]["has_source"] is True


def test_relationship_conditions_are_passed_through_to_the_app(
    client: TestClient, db: Session, admin_user: User, document: SourceDocument
):
    """A recommendation that holds only in one region must say so on the phone."""
    crop, _ = g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy")
    nutrient, _ = g.upsert_entity(db, entity_type=EntityType.NUTRIENT, name="Nitrogen")
    g.review_entity(db, entity=crop, verified=True, reviewer=admin_user)
    rel, _ = g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.REQUIRES_NUTRIENT,
        object_=nutrient,
        qualifiers={"region": "Tamil Nadu", "season": "kharif"},
        source_document_id=document.id,
    )
    g.review_relationship(db, relationship=rel, verified=True, reviewer=admin_user)
    db.commit()

    body = client.get(f"/api/v1/mobile/graph/entities/{crop.id}/related").json()

    assert body["related"][0]["conditions"] == {
        "region": "Tamil Nadu",
        "season": "kharif",
    }
    assert "must not be applied outside them" in body["note"]


def test_the_graph_endpoints_need_no_credential(client: TestClient):
    assert client.get("/api/v1/mobile/graph/entities").status_code == 200
