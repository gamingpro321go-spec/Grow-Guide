"""The whole pipeline, end to end, on synthetic authorized data.

Every other test checks one component. This one walks the path a real piece of
agricultural knowledge takes and asserts it arrives intact:

    register a source -> record permission -> register a document ->
    store sections -> extract claims -> attach evidence -> build graph facts ->
    review and approve -> search -> grounded answer with citations ->
    build and publish an offline package -> validate it -> read it with no
    network

The content is written here, not collected. **TNAU Agritech has discovery-only
permission**, so nothing of theirs is downloaded, extracted, retained or
redistributed anywhere in this file; the fixture source is a fictional
department that grants redistribution explicitly.

The point of testing it as one sequence is that the dangerous failures live in
the joins, not the parts: a claim that loses its provenance between extraction
and publication is still a passing unit test everywhere along the way.
"""
from __future__ import annotations

import sqlite3
import tempfile
import urllib.error
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import answers as ai_answers
from app.ai import providers
from app.database.models import (
    DocumentSection,
    DocumentStatus,
    EntityType,
    EvidenceClass,
    KnowledgeCategory,
    KnowledgeClaim,
    KnowledgeRecord,
    KnowledgeSource,
    PackageStatus,
    PackageVersion,
    RelationshipType,
    SourceDocument,
    User,
    UserRole,
    VerificationStatus,
)
from app.knowledge import graph as g
from app.knowledge.evidence import attach_evidence, review_evidence
from app.packages.builder import PackageSpec, validate_package
from app.packages.publisher import build_and_publish
from app.services.sources import record_permission, register_source
from tests.conftest import _make_user, auth_headers

# Written for this test. Not collected from anywhere.
GUIDE_TITLE = "Paddy Nutrient Management, Example Department 2026"
NITROGEN_TEXT = (
    "For transplanted paddy in the Cauvery delta, apply 120 kg/ha of nitrogen "
    "in three split doses: half as a basal dressing, one quarter at tillering "
    "and one quarter at panicle initiation."
)
SOIL_TEXT = (
    "Clay loam retains moisture well and suits transplanted paddy. Sandy loam "
    "requires more frequent irrigation through the vegetative stage."
)


@pytest.fixture(autouse=True)
def _no_model(monkeypatch):
    """Production cannot reach a local model, so test the production path."""
    providers.reset_probe_cache()

    def unreachable(*_a, **_k):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(providers, "_request", unreachable)
    yield
    providers.reset_probe_cache()


@pytest.fixture
def publisher_headers(client: TestClient, db: Session) -> dict:
    user = _make_user(db, UserRole.PUBLISHER, "publisher@e2e.test")
    return auth_headers(client, user.email)


def _pipeline(db: Session, admin_user: User) -> dict:
    """Run the pipeline up to approved, searchable knowledge.

    Returns the objects later stages need. Written as a helper so each test
    can assert on a different part of the same realistic state.
    """
    # 1. Register an authorized source.
    source = register_source(
        db,
        name="Example Agricultural Department",
        base_url="https://extension.example.gov/",
        category="agriculture",
        created_by=admin_user,
        organisation="Example Department of Agriculture",
        region="Tamil Nadu, India",
        languages=["en"],
        collection_scope="domain_discovery",
        permitted_file_types=["text/html"],
        request_delay_seconds=0,
    )
    db.flush()

    # 2. Record permission, with a legal basis. Redistribution is required for
    #    anything to reach a package or a phone.
    record_permission(
        db,
        source=source,
        status="redistribution_allowed",
        recorded_by=admin_user,
        basis="Open government licence, reference EX/AG/2026/41.",
        evidence_url="https://extension.example.gov/licence",
    )
    db.flush()

    # 3. Register a document and 4. store its extracted sections.
    document = SourceDocument(
        source_id=source.id,
        url="https://extension.example.gov/paddy-nutrients.html",
        title=GUIDE_TITLE,
        document_type="html",
        language="en",
        status=DocumentStatus.APPROVED,
        is_current=True,
    )
    db.add(document)
    db.flush()

    for ordinal, (kind, text, path, page) in enumerate(
        [
            ("heading", "Nutrient management", "Nutrient management", 1),
            ("paragraph", NITROGEN_TEXT, "Nutrient management", 1),
            ("paragraph", SOIL_TEXT, "Soil suitability", 2),
        ]
    ):
        db.add(
            DocumentSection(
                document_id=document.id,
                ordinal=ordinal,
                kind=kind,
                text=text,
                section_path=path,
                page_number=page,
                language="en",
                character_count=len(text),
            )
        )
    db.flush()

    # 5. Extract a claim, preserving the value exactly as written.
    record = KnowledgeRecord(
        title="Paddy nitrogen requirement",
        category=KnowledgeCategory.AGRICULTURE,
        source_id=source.id,
        language="en",
    )
    db.add(record)
    db.flush()
    claim = KnowledgeClaim(
        record_id=record.id,
        claim_type="nutrient_requirement",
        statement=(
            "Transplanted paddy requires 120 kg/ha of nitrogen in three "
            "split doses."
        ),
        crop_name="Paddy",
        region="Tamil Nadu",
        season="kharif",
        original_value_text="120 kg/ha",
        original_unit="kg/ha",
        source_id=source.id,
        source_url=document.url,
        language="en",
    )
    db.add(claim)
    db.flush()

    # 6. Attach evidence pointing at the exact section it came from.
    section = db.scalar(
        select(DocumentSection).where(
            DocumentSection.document_id == document.id,
            DocumentSection.ordinal == 1,
        )
    )
    evidence = attach_evidence(
        db,
        claim=claim,
        document=document,
        section_id=section.id,
        quoted_excerpt=NITROGEN_TEXT,
        evidence_class=EvidenceClass.GOVERNMENT_EXTENSION,
        page_number=1,
        section_reference="Nutrient management",
        actor=admin_user,
    )

    # 7. Build graph facts, citing the claim.
    crop, _ = g.upsert_entity(db, entity_type=EntityType.CROP, name="Paddy")
    nitrogen, _ = g.upsert_entity(
        db, entity_type=EntityType.NUTRIENT, name="Nitrogen"
    )
    relationship, _ = g.add_relationship(
        db,
        subject=crop,
        relationship_type=RelationshipType.REQUIRES_NUTRIENT,
        object_=nitrogen,
        attributes={"value": "120 kg/ha"},
        qualifiers={"region": "Tamil Nadu", "season": "kharif"},
        claim_id=claim.id,
        source_document_id=document.id,
        actor=admin_user,
    )

    # 8/9. Human review and approval, the only route to a verified state.
    review_evidence(db, evidence=evidence, verified=True, reviewer=admin_user)
    g.review_entity(db, entity=crop, verified=True, reviewer=admin_user)
    g.review_entity(db, entity=nitrogen, verified=True, reviewer=admin_user)
    g.review_relationship(
        db, relationship=relationship, verified=True, reviewer=admin_user
    )
    claim.verification_status = VerificationStatus.HUMAN_REVIEWED
    db.commit()

    return {
        "source": source,
        "document": document,
        "claim": claim,
        "evidence": evidence,
        "crop": crop,
        "relationship": relationship,
    }


@pytest.fixture
def pipeline(db: Session, admin_user: User) -> dict:
    return _pipeline(db, admin_user)


# --- the knowledge path ---------------------------------------------------


def test_the_claim_is_traceable_to_the_exact_section_it_came_from(
    pipeline: dict, db: Session
):
    """Provenance survives every hop, which is the whole point."""
    evidence = pipeline["evidence"]

    assert evidence.document_id == pipeline["document"].id
    assert evidence.section_id is not None
    assert evidence.quoted_excerpt == NITROGEN_TEXT
    assert evidence.page_number == 1
    assert evidence.verification_status is VerificationStatus.HUMAN_REVIEWED

    section = db.get(DocumentSection, evidence.section_id)
    assert "120 kg/ha" in section.text


def test_the_graph_fact_cites_the_claim_and_keeps_its_conditions(pipeline: dict):
    relationship = pipeline["relationship"]

    assert relationship.claim_id == pipeline["claim"].id
    assert relationship.source_document_id == pipeline["document"].id
    # The conditions are what stop a delta recommendation being read as
    # universal.
    assert relationship.qualifiers == {"region": "Tamil Nadu", "season": "kharif"}
    assert relationship.attributes["value"] == "120 kg/ha"


def test_the_value_is_never_converted_anywhere_along_the_path(pipeline: dict):
    """A rounded dose is a wrong dose."""
    assert pipeline["claim"].original_value_text == "120 kg/ha"
    assert pipeline["relationship"].attributes["value"] == "120 kg/ha"
    assert "120 kg/ha" in pipeline["evidence"].quoted_excerpt


def test_search_finds_the_approved_knowledge(
    pipeline: dict, client: TestClient, admin_headers: dict
):
    body = client.get(
        "/api/v1/ai/search", headers=admin_headers, params={"q": "nitrogen split doses"}
    ).json()

    assert body["total"] >= 1
    assert "120 kg/ha" in body["passages"][0]["text"]
    assert body["passages"][0]["citation"]


def test_a_grounded_answer_quotes_the_source_with_citations(
    pipeline: dict, db: Session
):
    """With no model reachable -- the production case -- it quotes."""
    answer = ai_answers.answer_question(
        db, question="How much nitrogen does transplanted paddy need?"
    )

    assert answer.mode == "extractive"
    assert answer.is_generated is False
    assert "120 kg/ha" in answer.text
    assert answer.passages
    assert GUIDE_TITLE in answer.passages[0].citation()


def test_the_mobile_answer_reaches_the_phone_with_attribution(
    pipeline: dict, client: TestClient
):
    """Unauthenticated, redistribution-gated, and cited."""
    body = client.post(
        "/api/v1/mobile/ask",
        json={"question": "How much nitrogen does transplanted paddy need?"},
    ).json()

    assert body["mode"] == "extractive"
    assert "120 kg/ha" in body["answer"]
    assert body["citations"]
    assert body["citations"][0]["source_name"] == "Example Agricultural Department"
    assert "Attribution" in body["redistribution_notice"]


def test_the_verified_graph_fact_is_browsable_from_the_phone(
    pipeline: dict, client: TestClient
):
    crop = pipeline["crop"]
    body = client.get(f"/api/v1/mobile/graph/entities/{crop.id}/related").json()

    assert body["count"] == 1
    related = body["related"][0]
    assert related["name"] == "Nitrogen"
    assert related["conditions"] == {"region": "Tamil Nadu", "season": "kharif"}
    assert related["has_source"] is True


# --- publication and the offline package ---------------------------------


def _build(db: Session, admin_user: User, workdir: Path, **overrides):
    spec = PackageSpec(
        key=overrides.pop("key", "example-paddy"),
        display_name="Example paddy knowledge",
        version=overrides.pop("version", "1.0.0"),
        language="en",
        region="Tamil Nadu",
        description="Synthetic test package.",
        **overrides,
    )
    return build_and_publish(db, spec, output_dir=workdir, actor=admin_user)


def test_the_package_builds_publishes_and_validates(
    pipeline: dict, db: Session, admin_user: User
):
    with tempfile.TemporaryDirectory() as tmp:
        result = _build(db, admin_user, Path(tmp))
        db.commit()

        assert result.version.status is PackageStatus.PUBLISHED
        assert result.version.record_count == 1
        assert result.version.checksum_sha256
        assert result.validation_problems == []

        # 15. Verify the artefact independently of the build.
        validation = validate_package(
            result.build.path, expected_sha256=result.build.checksum_sha256
        )
        assert validation.ok, validation.problems


def test_the_published_package_is_readable_with_no_network(
    pipeline: dict, db: Session, admin_user: User
):
    """16/17. Open the artefact as a plain SQLite file and read it.

    No server, no session, no network -- exactly what a phone in a field with
    no signal does.
    """
    with tempfile.TemporaryDirectory() as tmp:
        result = _build(db, admin_user, Path(tmp))
        db.commit()

        connection = sqlite3.connect(f"file:{result.build.path}?mode=ro", uri=True)
        try:
            tables = {
                row[0]
                for row in connection.execute(
                    "select name from sqlite_master where type='table'"
                )
            }
            assert "documents" in tables
            assert "sections" in tables

            rows = connection.execute(
                "select text from sections where text like '%120 kg/ha%'"
            ).fetchall()
            assert rows, "the recommendation did not survive into the package"
            assert "120 kg/ha" in rows[0][0]

            # Attribution has to travel with the content.
            sources = connection.execute(
                "select name from sources"
            ).fetchall()
            assert any("Example Agricultural Department" in r[0] for r in sources)
        finally:
            connection.close()


def test_a_source_without_redistribution_contributes_nothing(
    db: Session, admin_user: User, tnau_source: KnowledgeSource
):
    """TNAU is discovery-only, and a package must prove it respects that.

    Its document is approved and current, so only the permission check stands
    between it and publication. The build must refuse it and say why.
    """
    document = SourceDocument(
        source_id=tnau_source.id,
        url="https://agritech.tnau.ac.in/agriculture/paddy.html",
        title="Discovery-only document",
        document_type="html",
        language="en",
        status=DocumentStatus.APPROVED,
        is_current=True,
    )
    db.add(document)
    db.commit()

    from app.packages.publisher import PackagePublishError

    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.raises(PackagePublishError) as exc,
    ):
        _build(db, admin_user, Path(tmp), key="should-be-empty")

    message = str(exc.value)
    assert "Refusing to publish an empty package" in message
    assert "redistribution" in message.lower()


def test_publishing_requires_the_publisher_capability(
    pipeline: dict, client: TestClient, reviewer_user: User
):
    """A reviewer approves knowledge; releasing it is a different act."""
    headers = auth_headers(client, reviewer_user.email)
    response = client.post(
        "/api/v1/packages/publish",
        headers=headers,
        json={
            "key": "example-paddy",
            "display_name": "Example paddy knowledge",
            "version": "1.0.0",
        },
    )

    assert response.status_code == 403
    assert "publish" in response.json()["detail"]


def test_a_publisher_can_release_through_the_api(
    pipeline: dict, client: TestClient, publisher_headers: dict, db: Session
):
    response = client.post(
        "/api/v1/packages/publish",
        headers=publisher_headers,
        json={
            "key": "example-paddy",
            "display_name": "Example paddy knowledge",
            "version": "1.0.0",
            "language": "en",
            "region": "Tamil Nadu",
        },
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "published"
    assert body["record_count"] == 1
    assert body["validated"] is True
    assert len(body["checksum_sha256"]) == 64
    assert "redistribution" in body["notice"]


def test_publishing_an_empty_package_is_refused_with_an_explanation(
    client: TestClient, publisher_headers: dict
):
    """An empty package installed on a phone looks exactly like a broken one."""
    response = client.post(
        "/api/v1/packages/publish",
        headers=publisher_headers,
        json={
            "key": "nothing-here",
            "display_name": "Nothing",
            "version": "1.0.0",
        },
    )

    assert response.status_code == 409
    assert "empty package" in response.json()["detail"]


def test_the_android_catalogue_sees_the_published_package(
    pipeline: dict, client: TestClient, publisher_headers: dict
):
    """14. The contract the installed app actually reads."""
    client.post(
        "/api/v1/packages/publish",
        headers=publisher_headers,
        json={
            "key": "example-paddy",
            "display_name": "Example paddy knowledge",
            "version": "1.0.0",
        },
    )

    body = client.get("/api/v1/packages").json()
    entry = next(p for p in body["packages"] if p["package_key"] == "example-paddy")

    # The field the client reads; renaming it would break installed copies.
    assert entry["package_key"] == "example-paddy"
    assert entry["checksum_sha256"]
    assert entry["version"] == "1.0.0"


def test_a_withdrawn_version_stops_being_served_but_is_not_deleted(
    pipeline: dict, client: TestClient, publisher_headers: dict, db: Session
):
    client.post(
        "/api/v1/packages/publish",
        headers=publisher_headers,
        json={
            "key": "example-paddy",
            "display_name": "Example paddy knowledge",
            "version": "1.0.0",
        },
    )

    response = client.post(
        "/api/v1/packages/example-paddy/unpublish",
        headers=publisher_headers,
        json={"version": "1.0.0", "reason": "Licence position changed."},
    )
    assert response.status_code == 200
    assert "retained in storage" in response.json()["notice"]

    # The row survives for the audit trail.
    version = db.scalar(
        select(PackageVersion).where(PackageVersion.version == "1.0.0")
    )
    assert version is not None
    assert version.status is not PackageStatus.PUBLISHED
