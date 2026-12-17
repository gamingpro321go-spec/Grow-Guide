"""The AI HTTP surface.

What a router can get wrong independently of the service: role checks, the
permission refusal status code, and whether a response ever presents generated
text as approved knowledge.
"""
from __future__ import annotations

import urllib.error
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import providers
from app.core.config import settings
from app.database.models import (
    GraphEntity,
    GraphRelationship,
    KnowledgeSource,
    SourceDocument,
    UserRole,
)
from tests.conftest import _make_user, auth_headers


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


@pytest.fixture
def reviewer_headers(client: TestClient, db: Session) -> dict:
    user = _make_user(db, UserRole.REVIEWER, "ai-reviewer@foundry.test")
    return auth_headers(client, user.email)


# --- status ---------------------------------------------------------------


def test_status_requires_authentication(client: TestClient):
    assert client.get("/api/v1/ai/status").status_code == 401


def test_status_reports_an_unreachable_model_as_degraded(
    client: TestClient, admin_headers: dict, no_model
):
    body = client.get(
        "/api/v1/ai/status", headers=admin_headers, params={"refresh": True}
    ).json()

    assert body["available"] is False
    assert body["degraded"] is True
    assert body["paid_api_configured"] is False


def test_status_never_returns_a_key(
    client: TestClient, admin_headers: dict, monkeypatch, no_model
):
    """Only whether a key exists, never the key."""
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-should-never-appear")
    response = client.get(
        "/api/v1/ai/status", headers=admin_headers, params={"refresh": True}
    )

    assert response.json()["paid_api_configured"] is True
    assert "sk-should-never-appear" not in response.text


# --- search ---------------------------------------------------------------


def test_search_returns_citable_passages(
    client: TestClient, admin_headers: dict, sectioned_document: SourceDocument
):
    body = client.get(
        "/api/v1/ai/search", headers=admin_headers, params={"q": "nitrogen split doses"}
    ).json()

    assert body["total"] >= 1
    passage = body["passages"][0]
    assert "120 kg/ha" in passage["text"]
    assert passage["citation"]
    assert passage["page_number"] == 1


def test_search_excludes_a_source_without_extraction_permission(
    client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource, db: Session
):
    doc = SourceDocument(
        source_id=tnau_source.id,
        url="https://agritech.tnau.ac.in/agriculture/paddy.html",
        title="Pending",
        document_type="html",
        language="en",
    )
    db.add(doc)
    db.commit()

    body = client.get(
        "/api/v1/ai/search", headers=admin_headers, params={"q": "nitrogen"}
    ).json()
    assert body["total"] == 0


# --- ask ------------------------------------------------------------------


def test_asking_with_nothing_ingested_declines_rather_than_generating(
    client: TestClient, admin_headers: dict
):
    body = client.post(
        "/api/v1/ai/ask",
        headers=admin_headers,
        json={"question": "How much nitrogen does paddy need?"},
    ).json()

    assert body["mode"] == "no_answer"
    assert body["generated"] is False
    assert body["passages"] == []


def test_an_answer_always_carries_a_verification_notice(
    client: TestClient, admin_headers: dict, sectioned_document: SourceDocument, no_model
):
    body = client.post(
        "/api/v1/ai/ask",
        headers=admin_headers,
        json={"question": "nitrogen split doses"},
    ).json()

    assert body["mode"] == "extractive"
    assert "not approved agricultural advice" in body["verification_notice"]
    assert body["passages"]


def test_a_very_short_question_is_rejected(client: TestClient, admin_headers: dict):
    response = client.post(
        "/api/v1/ai/ask", headers=admin_headers, json={"question": "a"}
    )
    assert response.status_code == 422


def test_asking_is_recorded_in_the_audit_log(
    client: TestClient, admin_headers: dict, sectioned_document: SourceDocument, no_model
):
    client.post(
        "/api/v1/ai/ask",
        headers=admin_headers,
        json={"question": "nitrogen split doses"},
    )
    logs = client.get(
        "/api/v1/audit-logs", headers=admin_headers, params={"action": "ai.question_answered"}
    ).json()
    assert logs["total"] >= 1


# --- extraction -----------------------------------------------------------


def test_extraction_requires_a_reviewer(
    client: TestClient, viewer_headers: dict, sectioned_document: SourceDocument
):
    response = client.post(
        f"/api/v1/ai/documents/{sectioned_document.id}/extract",
        headers=viewer_headers,
        json={"use_model": False},
    )
    assert response.status_code == 403


def test_extracting_an_unknown_document_is_a_404(
    client: TestClient, admin_headers: dict
):
    response = client.post(
        f"/api/v1/ai/documents/{uuid.uuid4()}/extract",
        headers=admin_headers,
        json={"use_model": False},
    )
    assert response.status_code == 404


def test_extraction_without_permission_is_a_403_that_says_what_is_missing(
    client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource, db: Session
):
    doc = SourceDocument(
        source_id=tnau_source.id,
        url="https://agritech.tnau.ac.in/agriculture/paddy.html",
        title="Paddy Cultivation",
        document_type="html",
        language="en",
    )
    db.add(doc)
    db.commit()

    response = client.post(
        f"/api/v1/ai/documents/{doc.id}/extract",
        headers=admin_headers,
        json={"use_model": False},
    )
    assert response.status_code == 403
    assert "extract_content" in response.json()["detail"]


def test_extraction_proposes_without_writing_by_default(
    client: TestClient, admin_headers: dict, sectioned_document: SourceDocument, db: Session
):
    body = client.post(
        f"/api/v1/ai/documents/{sectioned_document.id}/extract",
        headers=admin_headers,
        json={"use_model": False},
    ).json()

    assert body["candidate_count"] > 0
    assert body["written_entities"] == 0
    assert body["written_relationships"] == 0
    assert db.scalar(select(func.count()).select_from(GraphEntity)) == 0


def test_writing_is_an_explicit_opt_in(
    client: TestClient,
    reviewer_headers: dict,
    sectioned_document: SourceDocument,
    db: Session,
):
    body = client.post(
        f"/api/v1/ai/documents/{sectioned_document.id}/extract",
        headers=reviewer_headers,
        json={"use_model": False, "write": True},
    ).json()

    assert body["written_entities"] > 0
    assert body["written_relationships"] > 0
    assert db.scalar(select(func.count()).select_from(GraphEntity)) > 0

    # And everything written is reported as unverified.
    for entity in db.scalars(select(GraphEntity)):
        assert entity.verification_status.value == "machine_extracted"
    for relationship in db.scalars(select(GraphRelationship)):
        assert relationship.source_document_id == sectioned_document.id


def test_extracted_rows_show_up_in_the_graph_api(
    client: TestClient, reviewer_headers: dict, sectioned_document: SourceDocument
):
    """The two modules are wired together, not just adjacent."""
    client.post(
        f"/api/v1/ai/documents/{sectioned_document.id}/extract",
        headers=reviewer_headers,
        json={"use_model": False, "write": True},
    )

    stats = client.get("/api/v1/graph/statistics", headers=reviewer_headers).json()
    assert stats["entities"] > 0
    assert stats["relationships"] > 0
    assert stats["unattributed_relationships"] == 0
    assert stats["awaiting_review"] == stats["entities"]
