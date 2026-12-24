"""Persistent runtime AI provider & API key configuration.

Stores operator-supplied keys in ``storage/ai_config.json`` (never committed,
never returned raw by the API) so users can plug in a Gemini, OpenAI, or Claude
API key directly from the dashboard and use it immediately without restarting
the server.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from app.core.config import settings

_LOCK = threading.Lock()
_CONFIG_FILE = "ai_config.json"


def _config_path() -> Path:
    return Path(settings.storage_local_root) / _CONFIG_FILE


def load_runtime_config() -> dict[str, Any]:
    path = _config_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_runtime_config(updates: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        path = _config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        current = load_runtime_config()
        for key, value in updates.items():
            if value is None:
                continue
            if isinstance(value, str) and value.strip() == "":
                continue
            current[key] = value.strip() if isinstance(value, str) else value
        path.write_text(json.dumps(current, indent=2), encoding="utf-8")
        return current


def clear_provider_key(provider: str) -> dict[str, Any]:
    field_map = {
        "gemini": "google_api_key",
        "google": "google_api_key",
        "openai": "openai_api_key",
        "claude": "anthropic_api_key",
        "anthropic": "anthropic_api_key",
    }
    key_name = field_map.get(provider.lower())
    with _LOCK:
        path = _config_path()
        current = load_runtime_config()
        if key_name and key_name in current:
            current.pop(key_name, None)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(current, indent=2), encoding="utf-8")
        return current


def effective_provider_settings() -> dict[str, Any]:
    """Merge env settings with saved runtime dashboard overrides."""
    rt = load_runtime_config()
    return {
        "provider": rt.get("provider") or settings.default_ai_provider,
        "google_api_key": rt.get("google_api_key") or settings.google_api_key,
        "gemini_model": rt.get("gemini_model") or settings.gemini_model,
        "openai_api_key": rt.get("openai_api_key") or settings.openai_api_key,
        "openai_base_url": rt.get("openai_base_url") or settings.openai_base_url,
        "openai_model": rt.get("openai_model") or settings.openai_model,
        "anthropic_api_key": rt.get("anthropic_api_key") or settings.anthropic_api_key,
        "anthropic_model": rt.get("anthropic_model") or settings.anthropic_model,
        "ollama_base_url": rt.get("ollama_base_url") or settings.ollama_base_url,
        "ollama_model": rt.get("ollama_model") or settings.ollama_model,
    }
