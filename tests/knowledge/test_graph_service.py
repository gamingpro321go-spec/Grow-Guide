"""Knowledge graph service behaviour.

These tests pin the decisions that make the graph trustworthy rather than
merely functional: normalisation, mandatory provenance, non-destructive
merges, and -- most importantly -- that a differently-scoped disagreement is
not reported as a contradiction.
"""
from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.database.models import (
    EntityType,
    GraphEvent,
    GraphRelationship,
    KnowledgeClaim,
    RelationshipType,
    SourceDocument,
    User,
    VerificationStatus,
)
from app.knowledge import graph as g


def _entity(db: Session, name: str, entity_type: EntityType = EntityType.CROP, **kw):
    entity, _ = g.upsert_entity(db, entity_type=entity_type, name=name, **kw)
    return entity


# --- normalisation --------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Oryza sativa", "oryza sativa"),
        ("  ORYZA   SATIVA.  ", "oryza sativa"),
        ("Rice (paddy)", "rice paddy"),
        # A hyphen collapses to a space on purpose: "Oryza-sativa" and
        # "Oryza sativa" are the same organism and must be one node.
        ("Oryza-sativa", "oryza sativa"),
        ("", ""),
    ],
)
def test_normalise_name_collapses_case_punctuation_and_whitespace(raw, expected):
    assert g.normalise_name(raw) == expected


def test_normalise_name_leaves_tamil_script_intact():
    """Vernacular names must normalise as predictably as Latin ones."""
    assert g.normalise_name("  நெல்  ") == "நெல்"


# --- entities -------------------------------------------------------------


def test_upsert_entity_creates_then_deduplicates_on_normalised_name(db: Session):
    first, created_first = g.upsert_entity(
        db, entity_type=EntityType.CROP, name="Oryza sativa"
    )
    second, created_second = g.upsert_entity(
        db, entity_type=EntityType.CROP, name="  oryza   SATIVA. "
    )

    assert created_first is True
    assert created_second is False
    assert first.id == second.id


def test_same_name_under_a_different_entity_type_is_a_different_node(db: Session):
    crop = _entity(db, "Neem", EntityType.CROP)
    tree = _entity(db, "Neem", EntityType.TREE)
    assert crop.id != tree.id


def test_upsert_enriches_an_existing_entity_rather_than_duplicating(db: Session):
    g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy", aliases=["rice"])
    entity, created = g.upsert_entity(
        db,
        entity_type=EntityType.CROP,
        name="Paddy",
        aliases=["nel"],
        scientific_name="Oryza sativa",
        attributes={"season": "kharif"},
    )

    assert created is False
    assert set(entity.aliases) == {"rice", "nel"}
    assert entity.scientific_name == "Oryza sativa"
    assert entity.attributes["season"] == "kharif"
    assert entity.revision == 2


def test_automated_writers_never_create_a_preverified_entity(db: Session):
    """A machine extraction is not a verification, here as everywhere else."""
    for method in ("ai", "rules", "import"):
        entity = _entity(db, f"crop-{method}", created_method=method)
        assert entity.verification_status is VerificationStatus.MACHINE_EXTRACTED


def test_blank_entity_name_is_refused(db: Session):
    with pytest.raises(g.GraphError):
        g.upsert_entity(db, entity_type=EntityType.CROP, name="   ")


def test_entity_creation_writes_an_event(db: Session):
    entity = _entity(db, "Sorghum")
    events = db.query(GraphEvent).filter(GraphEvent.target_id == entity.id).all()
    assert [e.action for e in events] == ["created"]


def test_review_is_the_only_route_to_a_verified_entity(db: Session, admin_user: User):
    entity = _entity(db, "Paddy", created_method="ai")
    assert entity.verification_status is VerificationStatus.MACHINE_EXTRACTED

    g.review_entity(db, entity=entity, verified=True, reviewer=admin_user)
    assert entity.verification_status is VerificationStatus.HUMAN_REVIEWED
    assert entity.reviewed_by_id == admin_user.id


def test_rejecting_an_entity_at_review_marks_it_disputed(db: Session, admin_user: User):
    entity = _entity(db, "Paddy")
    g.review_entity(db, entity=entity, verified=False, reviewer=admin_user)
    assert entity.verification_status is VerificationStatus.DISPUTED


# --- search ---------------------------------------------------------------


def test_find_entities_matches_name_alias_and_scientific_name(db: Session):
    _entity(db, "Paddy", aliases=["nel"], scientific_name="Oryza sativa")
    _entity(db, "Maize", EntityType.CROP)

    by_name, _ = g.find_entities(db, query="padd")
    by_scientific, _ = g.find_entities(db, query="oryza")
    by_alias, _ = g.find_entities(db, query="nel")

    assert [e.name for e in by_name] == ["Paddy"]
    assert [e.name for e in by_scientific] == ["Paddy"]
    assert "Paddy" in [e.name for e in by_alias]


def test_searching_a_merged_name_resolves_to_the_surviving_node(db: Session):
    """The merged name becomes an alias, so the search still answers."""
    keep = _entity(db, "Paddy")
    merge = _entity(db, "Rice crop")
    g.merge_entities(db, keep=keep, merge=merge, reason="Same crop.")

    visible, _ = g.find_entities(db, query="Rice crop")
    assert [e.id for e in visible] == [keep.id]

    # The merged row itself is reachable only when explicitly asked for.
    with_merged, _ = g.find_entities(db, query="Rice crop", include_merged=True)
    assert merge.id in {e.id for e in with_merged}
    assert merge.id not in {e.id for e in visible}


# --- merging --------------------------------------------------------------


def test_merge_moves_relationships_and_keeps_the_merged_row(
    db: Session, document: SourceDocument
):
    keep = _entity(db, "Paddy")
    merge = _entity(db, "Rice crop")
    soil = _entity(db, "Clay loam", EntityType.SOIL_TYPE)

    rel, _ = g.add_relationship(
        db,
        subject=merge,
        relationship_type=RelationshipType.GROWS_IN_SOIL,
        object_=soil,
        source_document_id=document.id,
    )

    g.merge_entities(db, keep=keep, merge=merge, reason="Same crop.")
    db.refresh(rel)

    # The edge now hangs off the survivor...
    assert rel.subject_entity_id == keep.id
    # ...the merged row survives so old references still resolve...
    assert merge.merged_into_id == keep.id
    assert db.get(type(merge), merge.id) is not None
    # ...and its name becomes an alias of the survivor.
    assert "Rice crop" in keep.aliases


def test_a_merge_that_would_create_a_self_loop_retires_the_edge(
    db: Session, document: SourceDocument
):
    keep = _entity(db, "Paddy")
    merge = _entity(db, "Rice crop")
    rel, _ = g.add_relationship(
        db,
        subject=keep,
        relationship_type=RelationshipType.GROWS_IN_SOIL,
        object_=merge,
        source_document_id=document.id,
    )

    g.merge_entities(db, keep=keep, merge=merge, reason="Same crop.")
    db.refresh(rel)

    assert rel.is_active is False
    assert "self-reference" in (rel.retired_reason or "")


def test_merging_different_entity_types_is_refused(db: Session):
    crop = _entity(db, "Neem crop", EntityType.CROP)
    tree = _entity(db, "Neem tree", EntityType.TREE)
    with pytest.raises(g.GraphError, match="different kinds of thing"):
        g.merge_entities(db, keep=crop, merge=tree, reason="Same plant.")


def test_an_entity_cannot_be_merged_into_itself(db: Session):
    crop = _entity(db, "Paddy")
    with pytest.raises(g.GraphError):
        g.merge_entities(db, keep=crop, merge=crop, reason="Oops.")


def test_an_already_merged_entity_cannot_be_merged_again(db: Session):
    a, b, c = _entity(db, "A"), _entity(db, "B"), _entity(db, "C")
    g.merge_entities(db, keep=a, merge=b, reason="Same.")
    with pytest.raises(g.GraphError, match="already been merged"):
        g.merge_entities(db, keep=c, merge=b, reason="Same again.")


def test_upsert_follows_a_merge_pointer_to_the_surviving_node(db: Session):
    keep = _entity(db, "Paddy")
    merge = _entity(db, "Rice crop")
    g.merge_entities(db, keep=keep, merge=merge, reason="Same crop.")

    resolved, created = g.upsert_entity(
        db, entity_type=EntityType.CROP, name="Rice crop"
    )
    assert created is False
    assert resolved.id == keep.id


# --- relationships --------------------------------------------------------


def test_a_relationship_without_provenance_is_refused(db: Session):
    """An unattributed assertion is the thing this platform exists to avoid."""
    crop = _entity(db, "Paddy")
    soil = _entity(db, "Clay loam", EntityType.SOIL_TYPE)

    with pytest.raises(g.GraphError, match="provenance"):
        g.add_relationship(
            db,
            subject=crop,
            relationship_type=RelationshipType.GROWS_IN_SOIL,
            object_=soil,
        )


def test_an_entity_cannot_be_related_to_itself(db: Session, document: SourceDocument):
    crop = _entity(db, "Paddy")
    with pytest.raises(g.GraphError, match="related to itself"):
        g.add_relationship(
            db,
            subject=crop,
            relationship_type=RelationshipType.GROWS_IN_SOIL,
            object_=crop,
            source_document_id=document.id,
        )


def test_the_same_assertion_from_the_same_document_is_one_edge(
    db: Session, document: SourceDocument
):
    crop = _entity(db, "Paddy")
    soil = _entity(db, "Clay loam", EntityType.SOIL_TYPE)
    first, created_first = g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.GROWS_IN_SOIL,
        object_=soil,
        source_document_id=document.id,
    )
    second, created_second = g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.GROWS_IN_SOIL,
        object_=soil,
        source_document_id=document.id,
    )

    assert created_first is True
    assert created_second is False
    assert first.id == second.id


def test_the_same_assertion_from_a_different_document_is_a_separate_edge(
    db: Session, document: SourceDocument, second_document: SourceDocument
):
    """Two sources agreeing is corroboration, and both are recorded."""
    crop = _entity(db, "Paddy")
    soil = _entity(db, "Clay loam", EntityType.SOIL_TYPE)
    first, _ = g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.GROWS_IN_SOIL,
        object_=soil,
        source_document_id=document.id,
    )
    second, created = g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.GROWS_IN_SOIL,
        object_=soil,
        source_document_id=second_document.id,
    )

    assert created is True
    assert first.id != second.id


def test_a_relationship_can_be_attributed_to_a_claim(
    db: Session, claim: KnowledgeClaim
):
    crop = _entity(db, "Paddy")
    nutrient = _entity(db, "Nitrogen", EntityType.NUTRIENT)
    rel, created = g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.REQUIRES_NUTRIENT,
        object_=nutrient,
        claim_id=claim.id,
    )

    assert created is True
    assert rel.claim_id == claim.id


def test_retiring_a_relationship_keeps_the_row_and_requires_a_reason(
    db: Session, document: SourceDocument
):
    crop = _entity(db, "Paddy")
    soil = _entity(db, "Clay loam", EntityType.SOIL_TYPE)
    rel, _ = g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.GROWS_IN_SOIL,
        object_=soil,
        source_document_id=document.id,
    )

    with pytest.raises(g.GraphError, match="reason"):
        g.retire_relationship(db, relationship=rel, reason="  ")

    g.retire_relationship(db, relationship=rel, reason="Superseded by a 2024 revision.")
    assert rel.is_active is False
    assert db.get(GraphRelationship, rel.id) is not None

    with pytest.raises(g.GraphError, match="already retired"):
        g.retire_relationship(db, relationship=rel, reason="Again.")


def test_reasserting_a_retired_edge_reinstates_it(db: Session, document: SourceDocument):
    crop = _entity(db, "Paddy")
    soil = _entity(db, "Clay loam", EntityType.SOIL_TYPE)
    rel, _ = g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.GROWS_IN_SOIL,
        object_=soil,
        source_document_id=document.id,
    )
    g.retire_relationship(db, relationship=rel, reason="Retired for a test.")

    again, created = g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.GROWS_IN_SOIL,
        object_=soil,
        source_document_id=document.id,
    )
    assert created is False
    assert again.id == rel.id
    assert again.is_active is True
    assert again.retired_reason is None


def test_model_confidence_is_never_treated_as_verification(
    db: Session, document: SourceDocument
):
    crop = _entity(db, "Paddy")
    soil = _entity(db, "Clay loam", EntityType.SOIL_TYPE)
    rel, _ = g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.GROWS_IN_SOIL,
        object_=soil,
        source_document_id=document.id,
        confidence=0.99,
        created_method="ai",
    )
    assert rel.confidence == 0.99
    assert rel.verification_status is VerificationStatus.MACHINE_EXTRACTED


# --- traversal ------------------------------------------------------------


def _chain(db: Session, document: SourceDocument):
    """crop -> pest -> treatment, so traversal depth is observable."""
    crop = _entity(db, "Paddy")
    pest = _entity(db, "Brown planthopper", EntityType.PEST)
    treatment = _entity(db, "Neem oil spray", EntityType.TREATMENT)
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
    return crop, pest, treatment


def test_neighbours_returns_both_directions(db: Session, document: SourceDocument):
    crop, pest, treatment = _chain(db, document)

    around_pest = g.neighbours(db, entity=pest)
    directions = {n.entity_name: n.direction for n in around_pest}

    assert directions == {"Paddy": "incoming", "Neem oil spray": "incoming"}


def test_traversal_depth_one_stops_before_the_treatment(
    db: Session, document: SourceDocument
):
    crop, _, _ = _chain(db, document)
    result = g.traverse(db, start=crop, depth=1)
    assert {n["name"] for n in result["nodes"]} == {"Paddy", "Brown planthopper"}


def test_traversal_depth_two_reaches_the_treatment(db: Session, document: SourceDocument):
    crop, _, _ = _chain(db, document)
    result = g.traverse(db, start=crop, depth=2)
    assert {n["name"] for n in result["nodes"]} == {
        "Paddy",
        "Brown planthopper",
        "Neem oil spray",
    }
    assert result["truncated"] is False


def test_traversal_is_bounded_by_the_node_budget(db: Session, document: SourceDocument):
    """A hub node must not be able to return the whole graph."""
    crop = _entity(db, "Paddy")
    for i in range(12):
        pest = _entity(db, f"Pest {i}", EntityType.PEST)
        g.add_relationship(
            db,
            subject=crop,
            relationship_type=RelationshipType.AFFECTED_BY_PEST,
            object_=pest,
            source_document_id=document.id,
        )

    result = g.traverse(db, start=crop, depth=2, max_nodes=5)
    assert len(result["nodes"]) <= 5
    assert result["truncated"] is True


def test_traversal_depth_is_clamped_to_the_maximum(db: Session, document: SourceDocument):
    crop, _, _ = _chain(db, document)
    assert g.traverse(db, start=crop, depth=99)["depth"] == g.MAX_DEPTH


def test_verified_only_traversal_excludes_unreviewed_edges(
    db: Session, document: SourceDocument, admin_user: User
):
    crop, pest, _ = _chain(db, document)
    unverified = g.traverse(db, start=crop, depth=1, verified_only=True)
    assert {n["name"] for n in unverified["nodes"]} == {"Paddy"}

    rel = db.query(GraphRelationship).filter(
        GraphRelationship.subject_entity_id == crop.id
    ).one()
    g.review_relationship(db, relationship=rel, verified=True, reviewer=admin_user)

    verified = g.traverse(db, start=crop, depth=1, verified_only=True)
    assert {n["name"] for n in verified["nodes"]} == {"Paddy", "Brown planthopper"}


def test_retired_edges_are_not_traversed(db: Session, document: SourceDocument):
    crop, _, _ = _chain(db, document)
    rel = db.query(GraphRelationship).filter(
        GraphRelationship.subject_entity_id == crop.id
    ).one()
    g.retire_relationship(db, relationship=rel, reason="Withdrawn by the source.")

    assert {n["name"] for n in g.traverse(db, start=crop, depth=2)["nodes"]} == {"Paddy"}


# --- conflicts ------------------------------------------------------------


def _nutrient_edge(db, crop, nutrient, doc, value, qualifiers):
    rel, _ = g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.REQUIRES_NUTRIENT,
        object_=nutrient,
        attributes={"value": value},
        qualifiers=qualifiers,
        source_document_id=doc.id,
    )
    return rel


def test_two_sources_disagreeing_under_identical_conditions_is_a_conflict(
    db: Session, document: SourceDocument, second_document: SourceDocument
):
    crop = _entity(db, "Paddy")
    nitrogen = _entity(db, "Nitrogen", EntityType.NUTRIENT)
    scope = {"region": "Tamil Nadu", "season": "kharif"}
    _nutrient_edge(db, crop, nitrogen, document, "120 kg/ha", scope)
    _nutrient_edge(db, crop, nitrogen, second_document, "150 kg/ha", scope)

    conflicts = g.detect_conflicts(db)
    assert len(conflicts) == 1
    assert conflicts[0].left_value == "120 kg/ha"
    assert conflicts[0].right_value == "150 kg/ha"
    assert conflicts[0].shared_qualifiers == scope


def test_differently_scoped_values_are_not_a_conflict(
    db: Session, document: SourceDocument, second_document: SourceDocument
):
    """Two regions needing different nitrogen rates both hold.

    Flagging this -- or worse, silently preferring one -- would be the single
    most damaging thing this module could do to a farmer.
    """
    crop = _entity(db, "Paddy")
    nitrogen = _entity(db, "Nitrogen", EntityType.NUTRIENT)
    _nutrient_edge(
        db, crop, nitrogen, document, "120 kg/ha", {"region": "Tamil Nadu"}
    )
    _nutrient_edge(db, crop, nitrogen, second_document, "150 kg/ha", {"region": "Punjab"})

    assert g.detect_conflicts(db) == []


def test_two_sources_agreeing_is_not_a_conflict(
    db: Session, document: SourceDocument, second_document: SourceDocument
):
    crop = _entity(db, "Paddy")
    nitrogen = _entity(db, "Nitrogen", EntityType.NUTRIENT)
    scope = {"region": "Tamil Nadu"}
    _nutrient_edge(db, crop, nitrogen, document, "120 kg/ha", scope)
    _nutrient_edge(db, crop, nitrogen, second_document, "120 kg/ha", scope)

    assert g.detect_conflicts(db) == []


def test_conflicting_objects_under_the_same_conditions_are_flagged(
    db: Session, document: SourceDocument, second_document: SourceDocument
):
    crop = _entity(db, "Paddy")
    clay = _entity(db, "Clay loam", EntityType.SOIL_TYPE)
    sandy = _entity(db, "Sandy", EntityType.SOIL_TYPE)
    for doc, soil in ((document, clay), (second_document, sandy)):
        g.add_relationship(
            db,
            subject=crop,
            relationship_type=RelationshipType.GROWS_IN_SOIL,
            object_=soil,
            qualifiers={"region": "Tamil Nadu"},
            source_document_id=doc.id,
        )

    conflicts = g.detect_conflicts(db)
    assert len(conflicts) == 1
    assert "different" in conflicts[0].reason


def test_a_retired_edge_is_not_part_of_a_conflict(
    db: Session, document: SourceDocument, second_document: SourceDocument
):
    crop = _entity(db, "Paddy")
    nitrogen = _entity(db, "Nitrogen", EntityType.NUTRIENT)
    scope = {"region": "Tamil Nadu"}
    left = _nutrient_edge(db, crop, nitrogen, document, "120 kg/ha", scope)
    _nutrient_edge(db, crop, nitrogen, second_document, "150 kg/ha", scope)
    assert len(g.detect_conflicts(db)) == 1

    g.retire_relationship(db, relationship=left, reason="Withdrawn by the source.")
    assert g.detect_conflicts(db) == []


def test_conflict_detection_never_resolves_anything(
    db: Session, document: SourceDocument, second_document: SourceDocument
):
    """Detection reports. A person decides. Both edges stay active."""
    crop = _entity(db, "Paddy")
    nitrogen = _entity(db, "Nitrogen", EntityType.NUTRIENT)
    scope = {"region": "Tamil Nadu"}
    left = _nutrient_edge(db, crop, nitrogen, document, "120 kg/ha", scope)
    right = _nutrient_edge(db, crop, nitrogen, second_document, "150 kg/ha", scope)

    g.detect_conflicts(db)
    db.refresh(left)
    db.refresh(right)

    assert left.is_active is True
    assert right.is_active is True


# --- statistics -----------------------------------------------------------


def test_statistics_are_measured_not_estimated(db: Session, document: SourceDocument):
    crop, _, _ = _chain(db, document)
    stats = g.graph_statistics(db)

    assert stats["entities"] == 3
    assert stats["relationships"] == 2
    assert stats["by_entity_type"]["pest"] == 1
    assert stats["awaiting_review"] == 3
    # The service refuses an edge without provenance, so this must be zero.
    assert stats["unattributed_relationships"] == 0


def test_statistics_exclude_merged_and_retired_rows(
    db: Session, document: SourceDocument
):
    keep = _entity(db, "Paddy")
    merge = _entity(db, "Rice crop")
    soil = _entity(db, "Clay loam", EntityType.SOIL_TYPE)
    rel, _ = g.add_relationship(
        db,
        subject=keep,
        relationship_type=RelationshipType.GROWS_IN_SOIL,
        object_=soil,
        source_document_id=document.id,
    )
    g.merge_entities(db, keep=keep, merge=merge, reason="Same crop.")
    g.retire_relationship(db, relationship=rel, reason="Superseded.")

    stats = g.graph_statistics(db)
    assert stats["entities"] == 2
    assert stats["merged_entities"] == 1
    assert stats["relationships"] == 0
    assert stats["retired_relationships"] == 1


def test_the_display_name_has_its_whitespace_tidied(db: Session):
    """A pasted name often carries doubled spaces; the label should not."""
    entity = _entity(db, "  Oryza   sativa  ")
    assert entity.name == "Oryza sativa"
    assert entity.normalised_name == "oryza sativa"


def test_tidying_does_not_lowercase_or_strip_punctuation(db: Session):
    """Only the dedupe key is normalised; the label keeps the source's form."""
    entity = _entity(db, "Oryza sativa L.")
    assert entity.name == "Oryza sativa L."
    assert entity.normalised_name == "oryza sativa l"


def test_an_entitys_own_name_is_never_stored_as_its_alias(db: Session):
    g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy")
    entity, _ = g.upsert_entity(
        db, entity_type=EntityType.CROP, name="  Paddy  ", aliases=["Paddy", "rice"]
    )
    assert entity.aliases == ["rice"]
