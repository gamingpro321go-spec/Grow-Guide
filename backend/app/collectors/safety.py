"""Network safety: SSRF protection, domain allowlisting, redirect validation.

Every outbound request made by the collector passes through
:func:`assert_request_allowed`. There is no code path that fetches a URL
without this check.
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass, field

from app.collectors.urls import InvalidUrlError, is_same_site, normalise_url

# Hostnames that must never be resolved or fetched.
BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata",
        "metadata.google.internal",
        "instance-data",
        "169.254.169.254",
    }
)

# Cloud instance-metadata endpoints, blocked explicitly in addition to the
# link-local range check below.
BLOCKED_IPS = frozenset({"169.254.169.254", "100.100.100.200", "fd00:ec2::254"})

MAX_CONTENT_TYPES = {
    "text/html",
    "application/xhtml+xml",
    "text/xml",
    "application/xml",
    "application/pdf",
    "text/plain",
}


class SSRFError(PermissionError):
    """Raised when a URL resolves somewhere the collector must not reach."""


class DomainNotAllowedError(PermissionError):
    """Raised when a host is not covered by the registered-source allowlist."""


@dataclass
class RequestPolicy:
    """Per-job network policy derived from the registered source."""

    allowed_domains: set[str] = field(default_factory=set)
    allow_private_networks: bool = False
    max_redirects: int = 3
    max_response_bytes: int = 10 * 1024 * 1024
    allowed_content_types: set[str] = field(default_factory=lambda: set(MAX_CONTENT_TYPES))

    def allows_host(self, host: str) -> bool:
        return any(is_same_site(host, domain) for domain in self.allowed_domains)


def _is_forbidden_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str | None:
    """Return a reason string when the address must not be contacted."""
    if str(ip) in BLOCKED_IPS:
        return "cloud instance metadata address"
    if ip.is_loopback:
        return "loopback address"
    if ip.is_private:
        return "private address"
    if ip.is_link_local:
        return "link-local address"
    if ip.is_multicast:
        return "multicast address"
    if ip.is_reserved:
        return "reserved address"
    if ip.is_unspecified:
        return "unspecified address"
    if getattr(ip, "is_site_local", False):
        return "site-local address"
    # IPv4-mapped / 6to4 / Teredo addresses can smuggle a private IPv4.
    if isinstance(ip, ipaddress.IPv6Address):
        mapped = ip.ipv4_mapped or ip.sixtofour
        if mapped is not None:
            inner = _is_forbidden_ip(mapped)
            if inner:
                return f"IPv6-embedded {inner}"
    return None


def forbidden_ip_reason(host: str) -> str | None:
    """Public helper: why ``host`` must not be contacted, if it is a literal IP.

    Returns ``None`` when ``host`` is not an IP literal or is a public address.
    Used by the API layer to refuse registering an internal address as a source.
    """
    try:
        return _is_forbidden_ip(ipaddress.ip_address(host))
    except ValueError:
        return None


def resolve_host(host: str) -> list[str]:
    """Resolve a hostname to its IP addresses. Isolated for test seams."""
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return sorted({info[4][0] for info in infos})


def assert_host_allowed(host: str, policy: RequestPolicy) -> list[str]:
    """Validate a hostname against the allowlist and SSRF rules.

    Returns the resolved addresses so the caller can log them.
    """
    host = host.lower().rstrip(".")
    if host in BLOCKED_HOSTNAMES:
        raise SSRFError(f"Host {host!r} is blocked")
    if not policy.allows_host(host):
        raise DomainNotAllowedError(
            f"Host {host!r} is not covered by the registered source allowlist"
        )

    # A literal IP in the URL is checked before any DNS work.
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        reason = _is_forbidden_ip(literal)
        if reason and not policy.allow_private_networks:
            raise SSRFError(f"Host {host!r} is a {reason}")
        return [str(literal)]

    try:
        addresses = resolve_host(host)
    except socket.gaierror as exc:
        raise SSRFError(f"Host {host!r} could not be resolved: {exc}") from exc
    if not addresses:
        raise SSRFError(f"Host {host!r} resolved to no addresses")

    if not policy.allow_private_networks:
        for address in addresses:
            reason = _is_forbidden_ip(ipaddress.ip_address(address))
            if reason:
                # DNS rebinding / internal split-horizon names land here.
                raise SSRFError(f"Host {host!r} resolves to a {reason} ({address})")
    return addresses


def assert_request_allowed(url: str, policy: RequestPolicy) -> str:
    """Full pre-flight check. Returns the canonical URL that may be fetched."""
    try:
        parsed = normalise_url(url)
    except InvalidUrlError as exc:
        raise SSRFError(str(exc)) from exc
    assert_host_allowed(parsed.host, policy)
    return parsed.canonical


def assert_redirect_allowed(location: str, *, from_url: str, policy: RequestPolicy) -> str:
    """Re-validate a redirect target.

    Redirects are a standard allowlist bypass: the target is normalised and
    re-checked from scratch rather than trusted because the origin was.
    """
    try:
        parsed = normalise_url(location, base=from_url)
    except InvalidUrlError as exc:
        raise SSRFError(f"Invalid redirect target: {exc}") from exc
    assert_host_allowed(parsed.host, policy)
    return parsed.canonical


def assert_content_type_allowed(content_type: str | None, policy: RequestPolicy) -> str | None:
    """Validate a declared MIME type. ``None`` is permitted (HEAD responses)."""
    if not content_type:
        return None
    mime = content_type.split(";")[0].strip().lower()
    if mime not in policy.allowed_content_types:
        raise SSRFError(f"Content type {mime!r} is not permitted")
    return mime


def assert_size_allowed(byte_size: int | None, policy: RequestPolicy) -> None:
    if byte_size is not None and byte_size > policy.max_response_bytes:
        raise SSRFError(
            f"Response of {byte_size} bytes exceeds the "
            f"{policy.max_response_bytes} byte limit"
        )
