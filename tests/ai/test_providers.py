"""Provider selection and availability reporting.

The property that matters: an unreachable model is reported honestly as a
degraded state, and a provider never returns placeholder text in place of a
real completion.
"""
from __future__ import annotations

import urllib.error

import pytest

from app.ai import providers
from app.core.config import settings


@pytest.fixture(autouse=True)
def _clear_probe_cache():
    providers.reset_probe_cache()
    yield
    providers.reset_probe_cache()


def test_an_unreachable_model_host_reports_degraded_not_an_error(monkeypatch):
    """Production cannot reach a local model; that must not read as a fault."""
    def boom(*_args, **_kwargs):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(providers, "_request", boom)
    status = providers.OllamaProvider(base_url="http://localhost:11434").status()

    assert status.available is False
    assert status.degraded is True
    assert "cannot reach a local model" in status.detail


def test_a_reachable_host_without_the_model_says_which_models_exist(monkeypatch):
    monkeypatch.setattr(
        providers,
        "_request",
        lambda *a, **k: {"models": [{"name": "phi3:latest"}]},
    )
    status = providers.OllamaProvider(model="llama3.2").status()

    assert status.available is False
    assert status.models_installed == ["phi3:latest"]
    assert "not installed" in status.detail


def test_a_tag_suffixed_model_counts_as_installed(monkeypatch):
    """Ollama reports 'llama3.2:latest' for a model pulled as 'llama3.2'."""
    monkeypatch.setattr(
        providers,
        "_request",
        lambda *a, **k: {"models": [{"name": "llama3.2:latest"}]},
    )
    status = providers.OllamaProvider(model="llama3.2").status()

    assert status.available is True
    assert status.model == "llama3.2:latest"


def test_an_unreachable_model_raises_rather_than_returning_filler(monkeypatch):
    def boom(*_args, **_kwargs):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(providers, "_request", boom)
    with pytest.raises(providers.AiUnavailable):
        providers.OllamaProvider().complete(prompt="anything")


def test_an_empty_completion_is_an_error_not_an_answer(monkeypatch):
    monkeypatch.setattr(providers, "_request", lambda *a, **k: {"response": "   "})
    with pytest.raises(providers.AiProviderError):
        providers.OllamaProvider().complete(prompt="anything")


def test_completions_are_deterministic_by_default(monkeypatch):
    """Re-running extraction on one document must not shuffle its candidates."""
    captured = {}

    def capture(url, payload, timeout):
        captured.update(payload or {})
        return {"response": "ok", "model": "llama3.2"}

    monkeypatch.setattr(providers, "_request", capture)
    providers.OllamaProvider().complete(prompt="x")

    assert captured["options"]["temperature"] == 0.0
    assert captured["stream"] is False


@pytest.mark.parametrize("choice", ["claude", "gemini"])
def test_a_hosted_provider_without_a_key_never_attempts_a_request(monkeypatch, choice):
    """Nothing can be billed if no request is made."""
    monkeypatch.setattr(settings, "default_ai_provider", choice)
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    monkeypatch.setattr(settings, "google_api_key", None)

    provider = providers.build_provider()
    status = provider.status()

    assert isinstance(provider, providers.UnavailableProvider)
    assert status.available is False
    assert "no API key is set" in status.detail
    with pytest.raises(providers.AiUnavailable):
        provider.complete(prompt="x")


def test_switching_generation_off_yields_an_unavailable_provider(monkeypatch):
    monkeypatch.setattr(settings, "default_ai_provider", "none")
    status = providers.build_provider().status()
    assert status.available is False
    assert status.degraded is True


def test_a_failed_probe_is_never_cached(monkeypatch):
    """A model that has just started must be picked up immediately."""
    calls = {"n": 0}

    def flaky(*_a, **_k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.URLError("down")
        return {"models": [{"name": "llama3.2:latest"}]}

    monkeypatch.setattr(settings, "default_ai_provider", "ollama")
    monkeypatch.setattr(settings, "ollama_model", "llama3.2")
    monkeypatch.setattr(providers, "_request", flaky)

    assert providers.provider_status().available is False
    assert providers.provider_status().available is True


def test_a_successful_probe_is_cached(monkeypatch):
    calls = {"n": 0}

    def counting(*_a, **_k):
        calls["n"] += 1
        return {"models": [{"name": "llama3.2:latest"}]}

    monkeypatch.setattr(settings, "default_ai_provider", "ollama")
    monkeypatch.setattr(settings, "ollama_model", "llama3.2")
    monkeypatch.setattr(settings, "ai_probe_cache_seconds", 60.0)
    monkeypatch.setattr(providers, "_request", counting)

    providers.provider_status()
    providers.provider_status()
    assert calls["n"] == 1
