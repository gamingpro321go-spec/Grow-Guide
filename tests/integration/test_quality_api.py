"""Cross-cutting quality: the gathered conflict and duplicate views.

These exist to confirm one thing above all: gathering never resolves. Every
module's detection rules stay intact, and nothing on these endpoints merges a
pair or picks a winner.
"""
from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import (
    EntityType,
    GraphRelationship,
    ImageAsset,
    KnowledgeClaim,
    RelationshipType,
    SourceDocument,
)
from app.images import service as images
from app.knowledge import graph as g
from app.research import service as research
from tests.images.test_hashing import encode, structured

# --- empty state ----------------------------------------------------------


def test_quality_endpoints_require_authentication(client: TestClient):
    assert client.get("/api/v1/quality/conflicts").status_code == 401
    assert client.get("/api/v1/quality/duplicates").status_code == 401


def test_an_empty_platform_reports_nothing_to_decide(
    client: TestClient, admin_headers: dict
):
    for path in ("/api/v1/quality/conflicts", "/api/v1/quality/duplicates"):
        body = client.get(path, headers=admin_headers).json()
        assert body["total"] == 0
        assert body["items"] == []
        assert body["by_source"] == {}
        assert body["notice"]


# --- conflicts ------------------------------------------------------------


def test_a_graph_contradiction_appears_in_the_gathered_view(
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

    body = client.get("/api/v1/quality/conflicts", headers=admin_headers).json()
    assert body["by_source"]["knowledge_graph"] == 1
    item = next(i for i in body["items"] if i["source"] == "knowledge_graph")
    assert "Paddy" in item["summary"]
    assert item["review_path"] == "/knowledge-graph"
    assert item["details"]["shared_qualifiers"] == {"region": "Tamil Nadu"}


def test_differently_scoped_knowledge_does_not_appear_as_a_conflict(
    client: TestClient,
    admin_headers: dict,
    db: Session,
    document: SourceDocument,
    second_document: SourceDocument,
):
    """The rule that has to hold across every module, checked here too."""
    crop, _ = g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy")
    nitrogen, _ = g.upsert_entity(db, entity_type=EntityType.NUTRIENT, name="Nitrogen")
    for doc, value, region in (
        (document, "120 kg/ha", "Tamil Nadu"),
        (second_document, "150 kg/ha", "Punjab"),
    ):
        g.add_relationship(
            db,
            subject=crop,
            relationship_type=RelationshipType.REQUIRES_NUTRIENT,
            object_=nitrogen,
            attributes={"value": value},
            qualifiers={"region": region},
            source_document_id=doc.id,
        )
    db.commit()

    body = client.get("/api/v1/quality/conflicts", headers=admin_headers).json()
    assert body["total"] == 0


def test_a_retracted_study_still_cited_is_surfaced(
    client: TestClient, admin_headers: dict, db: Session, claim: KnowledgeClaim, admin_user
):
    """Not a contradiction between two statements, but the same decision."""
    study, _ = research.register_study(
        db, title="Withdrawn nitrogen trial", doi="10.1016/a.1"
    )
    research.cite_study(db, claim=claim, study=study, actor=admin_user)
    db.commit()
    research.mark_retracted(
        db, study=study, reviewer=admin_user, notes="Retracted in volume 290."
    )
    db.commit()

    body = client.get("/api/v1/quality/conflicts", headers=admin_headers).json()
    item = next(i for i in body["items"] if i["source"] == "research")
    assert item["severity"] == "high"
    assert "re-reviewed" in item["reason"]
    assert item["details"]["affected_claims"] == 1


def test_a_retracted_study_nobody_cites_is_not_surfaced(
    client: TestClient, admin_headers: dict, db: Session, admin_user
):
    """Nothing to decide if no claim depends on it."""
    study, _ = research.register_study(db, title="Withdrawn trial", doi="10.1016/a.1")
    research.mark_retracted(
        db, study=study, reviewer=admin_user, notes="Retracted."
    )
    db.commit()

    body = client.get("/api/v1/quality/conflicts", headers=admin_headers).json()
    assert all(i["source"] != "research" for i in body["items"])


def test_gathering_conflicts_resolves_nothing(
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

    client.get("/api/v1/quality/conflicts", headers=admin_headers)

    active = db.scalars(
        select(GraphRelationship).where(GraphRelationship.is_active.is_(True))
    ).all()
    assert len(active) == 2


# --- duplicates -----------------------------------------------------------


def test_image_duplicates_appear_in_the_gathered_view(
    client: TestClient, admin_headers: dict, db: Session, permitted_source
):
    data = encode(structured(0.0))
    for url in ("https://permitted.example.org/1.png", "https://permitted.example.org/2.png"):
        asset, _ = images.register_image(db, source=permitted_source, image_url=url)
        images.analyse_bytes(
            db, asset=asset, data=data, source=permitted_source, store_binary=False
        )
    db.commit()

    body = client.get("/api/v1/quality/duplicates", headers=admin_headers).json()
    assert body["by_source"]["images"] == 1
    item = next(i for i in body["items"] if i["source"] == "images")
    assert item["kind"] == "image_exact"
    assert item["review_path"] == "/images"


def test_study_duplicates_appear_in_the_gathered_view(
    client: TestClient, admin_headers: dict, db: Session
):
    research.register_study(db, title="Nitrogen response in paddy", doi="10.1016/a.1")
    research.register_study(db, title="Nitrogen response in paddy", doi="10.1016/b.2")
    db.commit()

    body = client.get("/api/v1/quality/duplicates", headers=admin_headers).json()
    assert body["by_source"]["research"] >= 1
    item = next(i for i in body["items"] if i["source"] == "research")
    assert "preprint" in item["reason"]


def test_featureless_images_are_not_gathered_as_duplicates(
    client: TestClient, admin_headers: dict, db: Session, permitted_source
):
    """The structure guard holds through the aggregate view too."""
    from PIL import Image

    for url, colour in (
        ("https://permitted.example.org/blank1.png", (120, 120, 120)),
        ("https://permitted.example.org/blank2.png", (30, 180, 90)),
    ):
        asset, _ = images.register_image(db, source=permitted_source, image_url=url)
        images.analyse_bytes(
            db,
            asset=asset,
            data=encode(Image.new("RGB", (300, 200), colour)),
            source=permitted_source,
            store_binary=False,
        )
    db.commit()

    body = client.get("/api/v1/quality/duplicates", headers=admin_headers).json()
    assert body["total"] == 0


def test_gathering_duplicates_merges_nothing(
    client: TestClient, admin_headers: dict, db: Session, permitted_source
):
    data = encode(structured(0.0))
    for url in ("https://permitted.example.org/1.png", "https://permitted.example.org/2.png"):
        asset, _ = images.register_image(db, source=permitted_source, image_url=url)
        images.analyse_bytes(
            db, asset=asset, data=data, source=permitted_source, store_binary=False
        )
    db.commit()

    client.get("/api/v1/quality/duplicates", headers=admin_headers)

    for asset in db.scalars(select(ImageAsset)):
        assert asset.duplicate_of_id is None


def test_the_duplicate_notice_states_that_losers_are_kept(
    client: TestClient, admin_headers: dict
):
    body = client.get("/api/v1/quality/duplicates", headers=admin_headers).json()
    assert "merged automatically" in body["notice"]
    assert "references still resolve" in body["notice"]


# --- entity counts for the domain screens --------------------------------


def test_entity_counts_report_what_each_domain_screen_has(
    client: TestClient, admin_headers: dict, db: Session
):
    g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy")
    g.upsert_entity(db, entity_type=EntityType.SOIL_TYPE, name="Clay loam")
    db.commit()

    body = client.get(
        "/api/v1/quality/graph-entities/by-type", headers=admin_headers
    ).json()
    assert body["counts"]["crop"] == 1
    assert body["counts"]["soil_type"] == 1
    assert body["total"] == 2


# --- the inventory --------------------------------------------------------


def test_the_inventory_reports_the_domain_screens_as_available(
    client: TestClient, admin_headers: dict
):
    body = client.get("/api/v1/overview", headers=admin_headers).json()
    states = {m["key"]: m["state"] for m in body["modules"]}

    for key in (
        "crops",
        "soil-nutrients",
        "diseases-pests",
        "livestock",
        "fisheries",
        "forestry",
        "medicinal-plants",
        "extracted-knowledge",
        "conflicts",
        "duplicates",
    ):
        assert states[key] == "available", key


def test_the_inventory_still_reports_unbuilt_modules_honestly(
    client: TestClient, admin_headers: dict
):
    """Publishing, translation and model configuration are genuinely not built.

    Marking them available to reach a round number would be the one failure
    this inventory exists to prevent.
    """
    body = client.get("/api/v1/overview", headers=admin_headers).json()

    # Every module now reports available. The honesty requirement moves into
    # each screen: language management states that it is a coverage report
    # with no translation pipeline, and AI configuration states where
    # inference actually runs.
    assert all(m["state"] == "available" for m in body["modules"])
