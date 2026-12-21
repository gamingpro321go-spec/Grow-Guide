"""Language coverage and AI configuration.

Both screens exist to tell an operator an uncomfortable truth rather than a
reassuring summary, so the tests are mostly about what the responses refuse to
imply: that translation exists, or that a model reachable from a laptop is
reachable from production.
"""
from __future__ import annotations

import urllib.error

import pytest
from fastapi.testclient import TestClient

from app.ai import providers
from app.core.config import settings
from app.database.models import SourceDocument


@pytest.fixture(autouse=True)
def _clear_probe_cache():
    providers.reset_probe_cache()
    yield
    providers.reset_probe_cache()


@pytest.fixture
def no_model(monkeypatch):
    def unreachable(*_a, **_k):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(providers, "_request", unreachable)


# --- language coverage ----------------------------------------------------


def test_coverage_requires_authentication(client: TestClient):
    assert client.get("/api/v1/languages/coverage").status_code == 401


def test_coverage_states_plainly_that_there_is_no_translation_pipeline(
    client: TestClient, admin_headers: dict
):
    """The screen must not be mistaken for a translation feature."""
    body = client.get("/api/v1/languages/coverage", headers=admin_headers).json()

    assert body["has_translation_pipeline"] is False
    assert "not a translation engine" in body["notice"]
    assert body["caveats"]


def test_target_languages_appear_even_with_no_content(
    client: TestClient, admin_headers: dict
):
    """A gap is the useful part, so a zero row must not be omitted."""
    body = client.get("/api/v1/languages/coverage", headers=admin_headers).json()
    codes = {row["code"]: row for row in body["languages"]}

    assert "en" in codes
    assert "ta" in codes
    assert codes["ta"]["is_target"] is True
    assert codes["ta"]["approved_claims"] == 0


def test_coverage_counts_real_rows(
    client: TestClient, admin_headers: dict, sectioned_document: SourceDocument
):
    body = client.get("/api/v1/languages/coverage", headers=admin_headers).json()
    english = next(r for r in body["languages"] if r["code"] == "en")

    assert english["documents"] >= 1
    assert english["sections"] >= 1


def test_a_language_with_documents_but_no_approved_claims_is_distinguishable(
    client: TestClient, admin_headers: dict, sectioned_document: SourceDocument
):
    """Documents are raw material; only approved claims can answer a question."""
    body = client.get("/api/v1/languages/coverage", headers=admin_headers).json()
    english = next(r for r in body["languages"] if r["code"] == "en")

    assert english["documents"] >= 1
    assert english["approved_claims"] == 0


# --- AI configuration -----------------------------------------------------


def test_configuration_requires_authentication(client: TestClient):
    assert client.get("/api/v1/ai/configuration").status_code == 401


def test_configuration_never_returns_a_key(
    client: TestClient, admin_headers: dict, monkeypatch, no_model
):
    """The one thing this endpoint must never do."""
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-ant-must-not-appear")
    monkeypatch.setattr(settings, "google_api_key", "AIza-must-not-appear")

    response = client.get(
        "/api/v1/ai/configuration", headers=admin_headers, params={"refresh": True}
    )
    body = response.json()

    assert body["anthropic_key_configured"] is True
    assert body["google_key_configured"] is True
    assert "sk-ant-must-not-appear" not in response.text
    assert "AIza-must-not-appear" not in response.text


def test_configuration_reports_where_inference_actually_runs(
    client: TestClient, admin_headers: dict, no_model
):
    """The field most easily misread, so it is spelled out rather than implied."""
    body = client.get(
        "/api/v1/ai/configuration", headers=admin_headers, params={"refresh": True}
    ).json()

    assert body["available"] is False
    assert body["degraded"] is True
    assert "Nowhere" in body["inference_location"]
    assert "citations" in body["production_behaviour"]


def test_configuration_warns_that_a_local_model_is_not_reachable_from_production(
    client: TestClient, admin_headers: dict, monkeypatch
):
    """A laptop model answering locally is the most dangerous false positive."""
    monkeypatch.setattr(
        providers,
        "_request",
        lambda *a, **k: {"models": [{"name": "llama3.2:latest"}]},
    )
    monkeypatch.setattr(settings, "ollama_model", "llama3.2")
    monkeypatch.setattr(settings, "default_ai_provider", "ollama")

    body = client.get(
        "/api/v1/ai/configuration", headers=admin_headers, params={"refresh": True}
    ).json()

    assert body["available"] is True
    assert "This machine" in body["inference_location"]
    assert "cannot reach localhost" in body["production_behaviour"]
    assert "does NOT generate" in body["production_behaviour"]


def test_configuration_states_that_no_key_is_required(
    client: TestClient, admin_headers: dict, no_model
):
    body = client.get(
        "/api/v1/ai/configuration", headers=admin_headers, params={"refresh": True}
    ).json()
    notices = " ".join(body["notices"]).lower()

    assert "no api key is required" in notices
    assert "nothing can be billed" in notices
    assert "never treated as verification" in notices


def test_every_module_in_the_inventory_now_reports_available(
    client: TestClient, admin_headers: dict
):
    body = client.get("/api/v1/overview", headers=admin_headers).json()
    assert all(m["state"] == "available" for m in body["modules"])
    assert len(body["modules"]) == 29
