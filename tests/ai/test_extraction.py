"""Document intelligence.

The guarantees under test: extraction is refused without recorded permission,
quantities are copied exactly as written, candidates are proposed separately
from being written, and everything written lands machine-extracted with the
document as its provenance.
"""
from __future__ import annotations

import urllib.error

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import extraction, providers
from app.database.models import (
    EntityType,
    GraphEntity,
    GraphRelationship,
    KnowledgeSource,
    PermissionStatus,
    RelationshipType,
    SourceDocument,
    User,
    VerificationStatus,
)


@pytest.fixture(autouse=True)
def _clear_probe_cache():
    providers.reset_probe_cache()
    yield
    providers.reset_probe_cache()


@pytest.fixture
def no_model(monkeypatch):
    def boom(*_args, **_kwargs):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(providers, "_request", boom)


# --- permission -----------------------------------------------------------


def test_extraction_is_refused_without_recorded_permission(
    db: Session, tnau_source: KnowledgeSource
):
    """Having the text stored is not permission to derive from it."""
    doc = SourceDocument(
        source_id=tnau_source.id,
        url="https://agritech.tnau.ac.in/agriculture/paddy.html",
        title="Paddy Cultivation",
        document_type="html",
        language="en",
    )
    db.add(doc)
    db.commit()

    with pytest.raises(extraction.ExtractionNotPermitted) as exc:
        extraction.extract_document(db, document=doc, use_model=False)

    assert "extract_content" in str(exc.value)
    assert "pending" in str(exc.value)


def test_writing_candidates_rechecks_permission(
    db: Session, sectioned_document: SourceDocument, permitted_source: KnowledgeSource
):
    """Permission can be revoked between proposing and writing."""
    result = extraction.extract_document(db, document=sectioned_document, use_model=False)
    assert result.candidates

    permitted_source.permission_status = PermissionStatus.RESTRICTED
    db.commit()

    with pytest.raises(extraction.ExtractionNotPermitted):
        extraction.write_candidates(
            db, document=sectioned_document, candidates=result.candidates
        )


# --- deterministic extraction --------------------------------------------


def test_the_rules_pass_finds_vocabulary_entities(
    db: Session, sectioned_document: SourceDocument
):
    candidates = extraction.extract_with_rules(db, document=sectioned_document)
    names = {(c.entity_type, c.name) for c in candidates if c.kind == "entity"}

    assert ("nutrient", "nitrogen") in names
    assert ("nutrient", "phosphorus") in names
    assert ("soil_type", "clay loam") in names
    assert ("soil_type", "sandy loam") in names
    assert ("growth_stage", "tillering") in names


def test_a_quantity_near_a_nutrient_becomes_a_requirement_candidate(
    db: Session, sectioned_document: SourceDocument
):
    candidates = extraction.extract_with_rules(db, document=sectioned_document)
    requirements = [c for c in candidates if c.kind == "relationship"]

    assert requirements
    nitrogen = next(c for c in requirements if c.object == "nitrogen")
    assert nitrogen.relationship_type == "requires_nutrient"
    # Copied exactly as written: not "120", not "120.0", not converted.
    assert nitrogen.value == "120 kg/ha"
    assert nitrogen.evidence_text


def test_the_rules_pass_is_deterministic(db: Session, sectioned_document: SourceDocument):
    """A review queue is meaningless if a re-run reshuffles its contents."""
    first = extraction.extract_with_rules(db, document=sectioned_document)
    second = extraction.extract_with_rules(db, document=sectioned_document)
    assert [c.as_dict() for c in first] == [c.as_dict() for c in second]


def test_deterministic_extraction_still_runs_with_no_model(
    db: Session, sectioned_document: SourceDocument, no_model
):
    """This is the production path, and it must produce real candidates."""
    result = extraction.extract_document(db, document=sectioned_document)

    assert result.model_used is False
    assert result.candidates
    assert "could not be reached" in (result.degraded_reason or "")
    assert "Deterministic extraction still ran" in (result.degraded_reason or "")


def test_extraction_reports_that_its_output_is_unverified(
    db: Session, sectioned_document: SourceDocument, no_model
):
    body = extraction.extract_document(db, document=sectioned_document).as_dict()
    assert "machine-extracted and unverified" in body["verification_notice"]
    assert "until a reviewer says so" in body["verification_notice"]


# --- the model pass -------------------------------------------------------


def _model(monkeypatch, response: str):
    monkeypatch.setattr(
        providers,
        "_request",
        lambda *a, **k: {"response": response, "model": "llama3.2"},
    )


def test_model_candidates_outside_the_allowed_vocabulary_are_discarded(
    db: Session, sectioned_document: SourceDocument, monkeypatch
):
    """A small local model invents relationship names; they are dropped."""
    _model(
        monkeypatch,
        '[{"subject": "Paddy", "relationship": "smells_like", "object": "rain"},'
        ' {"subject": "Paddy", "relationship": "requires_nutrient", '
        '"object": "nitrogen", "value": "120 kg/ha"}]',
    )
    result = extraction.extract_document(db, document=sectioned_document)
    from_model = [c for c in result.candidates if c.method == "ai"]

    assert from_model
    assert all(c.relationship_type != "smells_like" for c in from_model)
    assert any(c.relationship_type == "requires_nutrient" for c in from_model)


def test_model_output_wrapped_in_prose_is_still_parsed(
    db: Session, sectioned_document: SourceDocument, monkeypatch
):
    _model(
        monkeypatch,
        'Sure! Here is the JSON:\n[{"subject": "Paddy", '
        '"relationship": "grows_in_soil", "object": "clay loam"}]\nHope that helps.',
    )
    result = extraction.extract_document(db, document=sectioned_document)
    assert any(c.relationship_type == "grows_in_soil" for c in result.candidates)


def test_unparseable_model_output_yields_no_candidates_rather_than_a_guess(
    db: Session, sectioned_document: SourceDocument, monkeypatch
):
    _model(monkeypatch, "I think paddy needs a lot of nitrogen, roughly 150 kg/ha.")
    result = extraction.extract_document(db, document=sectioned_document)

    assert result.model_used is True
    assert all(c.method != "ai" for c in result.candidates)
    # Crucially, the model's invented figure is nowhere in the output.
    assert all("150" not in (c.value or "") for c in result.candidates)


def test_model_qualifiers_are_carried_through(
    db: Session, sectioned_document: SourceDocument, monkeypatch
):
    _model(
        monkeypatch,
        '[{"subject": "Paddy", "relationship": "requires_nutrient", '
        '"object": "nitrogen", "value": "120 kg/ha", "region": "Tamil Nadu", '
        '"season": ""}]',
    )
    result = extraction.extract_document(db, document=sectioned_document)
    candidate = next(c for c in result.candidates if c.method == "ai")

    assert candidate.qualifiers == {"region": "Tamil Nadu"}


# --- writing --------------------------------------------------------------


def test_extraction_writes_nothing_until_asked(
    db: Session, sectioned_document: SourceDocument, no_model
):
    extraction.extract_document(db, document=sectioned_document)
    assert db.scalar(select(func.count()).select_from(GraphEntity)) == 0
    assert db.scalar(select(func.count()).select_from(GraphRelationship)) == 0


def test_written_rows_are_machine_extracted_and_cite_the_document(
    db: Session, sectioned_document: SourceDocument, admin_user: User, no_model
):
    result = extraction.extract_document(db, document=sectioned_document)
    entities, relationships = extraction.write_candidates(
        db,
        document=sectioned_document,
        candidates=result.candidates,
        actor=admin_user,
    )
    db.commit()

    assert entities > 0
    assert relationships > 0

    for entity in db.scalars(select(GraphEntity)):
        assert entity.verification_status is VerificationStatus.MACHINE_EXTRACTED
        assert entity.created_method == "ai"

    for relationship in db.scalars(select(GraphRelationship)):
        assert relationship.verification_status is VerificationStatus.MACHINE_EXTRACTED
        assert relationship.source_document_id == sectioned_document.id


def test_a_written_requirement_keeps_the_sources_exact_wording(
    db: Session, sectioned_document: SourceDocument, no_model
):
    result = extraction.extract_document(db, document=sectioned_document)
    extraction.write_candidates(
        db, document=sectioned_document, candidates=result.candidates
    )
    db.commit()

    nitrogen = db.scalar(
        select(GraphEntity).where(
            GraphEntity.entity_type == EntityType.NUTRIENT,
            GraphEntity.normalised_name == "nitrogen",
        )
    )
    relationship = db.scalar(
        select(GraphRelationship).where(
            GraphRelationship.object_entity_id == nitrogen.id,
            GraphRelationship.relationship_type == RelationshipType.REQUIRES_NUTRIENT,
        )
    )
    assert relationship.attributes["value"] == "120 kg/ha"


def test_writing_the_same_candidates_twice_adds_nothing(
    db: Session, sectioned_document: SourceDocument, no_model
):
    """Re-running extraction must not multiply the graph."""
    result = extraction.extract_document(db, document=sectioned_document)
    extraction.write_candidates(
        db, document=sectioned_document, candidates=result.candidates
    )
    db.commit()
    entities = db.scalar(select(func.count()).select_from(GraphEntity))
    relationships = db.scalar(select(func.count()).select_from(GraphRelationship))

    again = extraction.write_candidates(
        db, document=sectioned_document, candidates=result.candidates
    )
    db.commit()

    assert again == (0, 0)
    assert db.scalar(select(func.count()).select_from(GraphEntity)) == entities
    assert db.scalar(select(func.count()).select_from(GraphRelationship)) == relationships
