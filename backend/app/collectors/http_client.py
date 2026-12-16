"""The only outbound HTTP path in the platform.

Properties enforced here:
  * every request is pre-validated by the SSRF guard and domain allowlist;
  * redirects are followed manually and each hop is re-validated;
  * responses are size-capped and streamed, so an oversized body is aborted
    rather than buffered;
  * a politeness delay is applied between requests to the same host;
  * no authentication, cookies or anti-bot evasion is ever performed.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import httpx

from app.collectors.safety import (
    RequestPolicy,
    SSRFError,
    assert_redirect_allowed,
    assert_request_allowed,
    assert_size_allowed,
)
from app.core.config import settings


@dataclass
class FetchResult:
    """Outcome of one fetch. ``content`` is empty for metadata-only fetches."""

    url: str
    final_url: str
    status_code: int | None = None
    headers: dict[str, str] = field(default_factory=dict)
    content: bytes = b""
    redirect_chain: list[str] = field(default_factory=list)
    error: str | None = None
    truncated: bool = False
    elapsed_ms: int = 0

    @property
    def ok(self) -> bool:
        return self.error is None and self.status_code is not None and self.status_code < 400

    @property
    def content_type(self) -> str | None:
        value = self.headers.get("content-type")
        return value.split(";")[0].strip().lower() if value else None


class SafeHttpClient:
    """Synchronous, policy-enforcing HTTP client.

    Synchronous by design: the discovery worker is a sequential, rate-limited
    crawler, and a politeness delay makes concurrency undesirable anyway.
    """

    def __init__(
        self,
        policy: RequestPolicy,
        *,
        user_agent: str | None = None,
        timeout: float | None = None,
        delay_seconds: float | None = None,
    ) -> None:
        self.policy = policy
        self.user_agent = user_agent or settings.collector_user_agent
        self.timeout = timeout or settings.collector_request_timeout_seconds
        self.delay_seconds = (
            delay_seconds if delay_seconds is not None else settings.collector_delay_seconds
        )
        self._last_request_at: float = 0.0
        self._client = httpx.Client(
            follow_redirects=False,  # redirects are validated by hand
            timeout=self.timeout,
            headers={
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml,text/plain,*/*;q=0.5",
                "Accept-Language": "en,ta;q=0.8",
            },
        )

    def __enter__(self) -> SafeHttpClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _throttle(self) -> None:
        if self.delay_seconds <= 0:
            return
        waited = time.monotonic() - self._last_request_at
        if waited < self.delay_seconds:
            time.sleep(self.delay_seconds - waited)
        self._last_request_at = time.monotonic()

    def fetch(
        self,
        url: str,
        *,
        method: str = "GET",
        retain_content: bool = True,
        max_bytes: int | None = None,
    ) -> FetchResult:
        """Fetch a URL under policy.

        Args:
            retain_content: When False, the body is read only far enough to
                learn the metadata and is then discarded. Discovery-only
                audits always pass False so no source content is retained.
        """
        limit = max_bytes or self.policy.max_response_bytes
        chain: list[str] = []
        try:
            current = assert_request_allowed(url, self.policy)
        except (SSRFError, PermissionError) as exc:
            return FetchResult(url=url, final_url=url, error=str(exc))

        started = time.perf_counter()
        for hop in range(self.policy.max_redirects + 1):
            self._throttle()
            try:
                with self._client.stream(method, current) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            return FetchResult(
                                url=url,
                                final_url=current,
                                status_code=response.status_code,
                                redirect_chain=chain,
                                error="redirect response without a Location header",
                                elapsed_ms=int((time.perf_counter() - started) * 1000),
                            )
                        if hop >= self.policy.max_redirects:
                            return FetchResult(
                                url=url,
                                final_url=current,
                                status_code=response.status_code,
                                redirect_chain=chain,
                                error=(
                                    f"exceeded the {self.policy.max_redirects}-redirect limit"
                                ),
                                elapsed_ms=int((time.perf_counter() - started) * 1000),
                            )
                        chain.append(current)
                        current = assert_redirect_allowed(
                            location, from_url=current, policy=self.policy
                        )
                        continue

                    headers = {k.lower(): v for k, v in response.headers.items()}
                    declared = headers.get("content-length")
                    if declared and declared.isdigit():
                        try:
                            assert_size_allowed(int(declared), self.policy)
                        except SSRFError as exc:
                            return FetchResult(
                                url=url,
                                final_url=current,
                                status_code=response.status_code,
                                headers=headers,
                                redirect_chain=chain,
                                error=str(exc),
                                elapsed_ms=int((time.perf_counter() - started) * 1000),
                            )

                    body = bytearray()
                    truncated = False
                    if method.upper() != "HEAD":
                        for block in response.iter_bytes(chunk_size=65_536):
                            body.extend(block)
                            if len(body) >= limit:
                                truncated = True
                                break

                    return FetchResult(
                        url=url,
                        final_url=current,
                        status_code=response.status_code,
                        headers=headers,
                        content=bytes(body) if retain_content else b"",
                        redirect_chain=chain,
                        truncated=truncated,
                        elapsed_ms=int((time.perf_counter() - started) * 1000),
                    )
            except (SSRFError, PermissionError) as exc:
                return FetchResult(
                    url=url,
                    final_url=current,
                    redirect_chain=chain,
                    error=str(exc),
                    elapsed_ms=int((time.perf_counter() - started) * 1000),
                )
            except httpx.HTTPError as exc:
                return FetchResult(
                    url=url,
                    final_url=current,
                    redirect_chain=chain,
                    error=f"{type(exc).__name__}: {exc}",
                    elapsed_ms=int((time.perf_counter() - started) * 1000),
                )

        return FetchResult(url=url, final_url=current, redirect_chain=chain, error="redirect loop")
