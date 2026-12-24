"""Language-model providers, and the honest absence of one.

The platform must work with no paid API key, so the default provider is a
locally hosted model served by Ollama. That costs nothing to run, but it has
one property that shapes the whole design: **a hosted web service cannot reach
a developer's localhost.** On Render the probe simply fails.

So "no model available" is a first-class, supported state rather than an
error. Everything downstream is written to degrade to deterministic retrieval
-- real stored text, quoted with citations -- instead of guessing. A wrong
fertiliser rate invented to fill a gap is worse than no answer at all.

A provider here only ever produces *candidates*. Nothing it returns is
verified knowledge, and nothing it returns is published without a person
recording a decision.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Protocol

from app.core.config import settings


class AiUnavailable(RuntimeError):
    """No language model can be reached. Callers must degrade, not guess."""


class AiProviderError(RuntimeError):
    """The model was reached but could not produce a usable response."""


@dataclass(frozen=True)
class ProviderStatus:
    """What the dashboard is told. Never a guess, never a cached fiction."""

    name: str
    available: bool
    model: str | None = None
    detail: str = ""
    models_installed: list[str] = field(default_factory=list)
    endpoint: str | None = None
    #: True when this host genuinely cannot reach any model, so the platform
    #: is operating on deterministic retrieval alone.
    degraded: bool = False

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "available": self.available,
            "model": self.model,
            "detail": self.detail,
            "models_installed": list(self.models_installed),
            "endpoint": self.endpoint,
            "degraded": self.degraded,
        }


@dataclass(frozen=True)
class Completion:
    text: str
    model: str
    provider: str
    duration_ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class AiProvider(Protocol):
    name: str

    def status(self) -> ProviderStatus: ...

    def complete(
        self, *, prompt: str, system: str | None = None, temperature: float = 0.0
    ) -> Completion: ...


def _request(
    url: str,
    payload: dict | None,
    timeout: float,
    headers: dict[str, str] | None = None,
) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    request = urllib.request.Request(
        url,
        data=data,
        headers=req_headers,
        method="POST" if data else "GET",
    )
    if not url.startswith(("http://", "https://")):
        raise AiProviderError("Only http(s) model endpoints are supported.")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode())


class OllamaProvider:
    """A locally hosted model. Free to run, unreachable from a hosted API."""

    name = "ollama"

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.model = model or settings.ollama_model
        self.timeout = timeout or settings.ollama_timeout_seconds

    def status(self) -> ProviderStatus:
        try:
            body = _request(f"{self.base_url}/api/tags", None, timeout=5.0)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            return ProviderStatus(
                name=self.name,
                available=False,
                model=self.model,
                endpoint=self.base_url,
                degraded=True,
                detail=(
                    f"No model host answered at {self.base_url} ({exc.__class__.__name__}). "
                    "A hosted API server cannot reach a local model, so this is "
                    "expected in production. The platform answers from stored "
                    "text with citations instead of generating."
                ),
            )

        installed = [m.get("name", "") for m in body.get("models", [])]
        # Ollama reports "llama3.2:latest" for a model pulled as "llama3.2".
        matched = next(
            (m for m in installed if m == self.model or m.split(":")[0] == self.model),
            None,
        )
        if matched is None:
            return ProviderStatus(
                name=self.name,
                available=False,
                model=self.model,
                endpoint=self.base_url,
                models_installed=installed,
                degraded=True,
                detail=(
                    f"The model host is running but {self.model!r} is not installed. "
                    f"Installed: {', '.join(installed) or 'none'}."
                ),
            )
        return ProviderStatus(
            name=self.name,
            available=True,
            model=matched,
            endpoint=self.base_url,
            models_installed=installed,
            detail=f"Local model {matched} is reachable. No API cost is incurred.",
        )

    def complete(
        self, *, prompt: str, system: str | None = None, temperature: float = 0.0
    ) -> Completion:
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            # Deterministic by default: the same document must not produce a
            # different extraction on a re-run, or review becomes meaningless.
            "options": {"temperature": temperature},
        }
        if system:
            payload["system"] = system

        started = time.monotonic()
        try:
            body = _request(f"{self.base_url}/api/generate", payload, self.timeout)
        except (urllib.error.URLError, OSError) as exc:
            raise AiUnavailable(
                f"The local model at {self.base_url} could not be reached: {exc}"
            ) from exc
        except ValueError as exc:
            raise AiProviderError(f"The model returned malformed JSON: {exc}") from exc

        text = (body.get("response") or "").strip()
        if not text:
            raise AiProviderError("The model returned an empty response.")
        return Completion(
            text=text,
            model=body.get("model", self.model),
            provider=self.name,
            duration_ms=int((time.monotonic() - started) * 1000),
            prompt_tokens=body.get("prompt_eval_count"),
            completion_tokens=body.get("eval_count"),
        )


class UnavailableProvider:
    """Used when no provider is configured at all.

    It fails loudly on ``complete`` rather than returning placeholder text,
    because silently fabricated agricultural advice is the failure mode this
    platform exists to prevent.
    """

    name = "none"

    def __init__(self, reason: str = "No language model provider is configured.") -> None:
        self.reason = reason

    def status(self) -> ProviderStatus:
        return ProviderStatus(
            name=self.name, available=False, degraded=True, detail=self.reason
        )

    def complete(self, **_: object) -> Completion:
        raise AiUnavailable(self.reason)


class GeminiProvider:
    """Google Gemini REST API client (zero external SDK dependency)."""

    name = "gemini"

    def __init__(self, api_key: str, model: str = "gemini-3.5-flash", timeout: float = 60.0) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.base_url = "https://generativelanguage.googleapis.com/v1beta"

    def status(self) -> ProviderStatus:
        return ProviderStatus(
            name=self.name,
            available=bool(self.api_key),
            model=self.model,
            endpoint=self.base_url,
            degraded=not bool(self.api_key),
            detail=f"Google Gemini ({self.model}) is configured and ready for extraction & Q&A.",
        )

    def complete(
        self, *, prompt: str, system: str | None = None, temperature: float = 0.0
    ) -> Completion:
        payload: dict = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature},
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        url = f"{self.base_url}/models/{self.model}:generateContent?key={self.api_key}"
        started = time.monotonic()
        try:
            body = _request(url, payload, self.timeout)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            raise AiProviderError(f"Gemini API error ({exc.code}): {detail}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise AiUnavailable(f"Could not reach Gemini API: {exc}") from exc

        candidates = body.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        text = "".join(p.get("text", "") for p in parts).strip()
        if not text:
            raise AiProviderError("Gemini returned an empty response.")
        usage = body.get("usageMetadata") or {}
        return Completion(
            text=text,
            model=self.model,
            provider=self.name,
            duration_ms=int((time.monotonic() - started) * 1000),
            prompt_tokens=usage.get("promptTokenCount"),
            completion_tokens=usage.get("candidatesTokenCount"),
        )


class OpenAiProvider:
    """OpenAI / OpenAI-compatible REST API client (OpenAI, Groq, OpenRouter, etc.)."""

    name = "openai"

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini",
        timeout: float = 60.0,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def status(self) -> ProviderStatus:
        return ProviderStatus(
            name=self.name,
            available=bool(self.api_key),
            model=self.model,
            endpoint=self.base_url,
            degraded=not bool(self.api_key),
            detail=f"OpenAI-compatible model ({self.model}) at {self.base_url} is configured.",
        )

    def complete(
        self, *, prompt: str, system: str | None = None, temperature: float = 0.0
    ) -> Completion:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        payload = {"model": self.model, "messages": messages, "temperature": temperature}
        started = time.monotonic()
        try:
            body = _request(
                f"{self.base_url}/chat/completions",
                payload,
                self.timeout,
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            raise AiProviderError(f"OpenAI API error ({exc.code}): {detail}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise AiUnavailable(f"Could not reach OpenAI endpoint: {exc}") from exc

        choices = body.get("choices") or []
        text = ((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
        if not text:
            raise AiProviderError("OpenAI-compatible provider returned an empty response.")
        usage = body.get("usage") or {}
        return Completion(
            text=text,
            model=body.get("model", self.model),
            provider=self.name,
            duration_ms=int((time.monotonic() - started) * 1000),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )


class AnthropicProvider:
    """Anthropic Claude Messages REST API client."""

    name = "claude"

    def __init__(
        self,
        api_key: str,
        model: str = "claude-3-5-sonnet-latest",
        timeout: float = 60.0,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.base_url = "https://api.anthropic.com/v1"

    def status(self) -> ProviderStatus:
        return ProviderStatus(
            name=self.name,
            available=bool(self.api_key),
            model=self.model,
            endpoint=self.base_url,
            degraded=not bool(self.api_key),
            detail=f"Anthropic Claude ({self.model}) is configured and ready for extraction & Q&A.",
        )

    def complete(
        self, *, prompt: str, system: str | None = None, temperature: float = 0.0
    ) -> Completion:
        payload: dict = {
            "model": self.model,
            "max_tokens": 2048,
            "temperature": temperature,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            payload["system"] = system
        started = time.monotonic()
        try:
            body = _request(
                f"{self.base_url}/messages",
                payload,
                self.timeout,
                headers={
                    "x-api-key": self.api_key,
                    "anthropic-version": "2023-06-01",
                },
            )
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            raise AiProviderError(f"Anthropic API error ({exc.code}): {detail}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise AiUnavailable(f"Could not reach Anthropic API: {exc}") from exc

        blocks = body.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
        if not text:
            raise AiProviderError("Anthropic returned an empty response.")
        usage = body.get("usage") or {}
        return Completion(
            text=text,
            model=body.get("model", self.model),
            provider=self.name,
            duration_ms=int((time.monotonic() - started) * 1000),
            prompt_tokens=usage.get("input_tokens"),
            completion_tokens=usage.get("output_tokens"),
        )


def build_provider() -> AiProvider:
    """The configured provider using env settings merged with dashboard overrides."""
    from app.ai.runtime_config import effective_provider_settings

    cfg = effective_provider_settings()
    choice = cfg["provider"]
    if choice == "ollama":
        return OllamaProvider(base_url=cfg["ollama_base_url"], model=cfg["ollama_model"])
    if choice == "gemini":
        if not cfg["google_api_key"]:
            return UnavailableProvider(
                "Gemini is selected but no API key is set. Add one in AI Configuration."
            )
        return GeminiProvider(api_key=cfg["google_api_key"], model=cfg["gemini_model"])
    if choice == "openai":
        if not cfg["openai_api_key"]:
            return UnavailableProvider(
                "OpenAI is selected but no API key is set. Add one in AI Configuration."
            )
        return OpenAiProvider(
            api_key=cfg["openai_api_key"],
            base_url=cfg["openai_base_url"],
            model=cfg["openai_model"],
        )
    if choice == "claude":
        if not cfg["anthropic_api_key"]:
            return UnavailableProvider(
                "Claude is selected but no API key is set. Add one in AI Configuration."
            )
        return AnthropicProvider(api_key=cfg["anthropic_api_key"], model=cfg["anthropic_model"])
    return UnavailableProvider(
        "AI generation is switched off. Answers come from stored text with citations only."
    )


# A probe costs a network round trip, so a successful result is trusted for a
# short window. Failures are NOT cached: a model that has just come up should
# be picked up immediately.
_probe_cache: dict[str, tuple[float, ProviderStatus]] = {}


def provider_status(*, use_cache: bool = True) -> ProviderStatus:
    provider = build_provider()
    key = f"{provider.name}:{getattr(provider, 'base_url', '')}:{getattr(provider, 'model', '')}"
    ttl = settings.ai_probe_cache_seconds
    if use_cache and ttl > 0:
        cached = _probe_cache.get(key)
        if cached and (time.monotonic() - cached[0]) < ttl:
            return cached[1]

    status = provider.status()
    if status.available and ttl > 0:
        _probe_cache[key] = (time.monotonic(), status)
    else:
        _probe_cache.pop(key, None)
    return status


def reset_probe_cache() -> None:
    """Clear the availability cache. Used by tests and by configuration changes."""
    _probe_cache.clear()
