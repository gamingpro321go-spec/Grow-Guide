"""SSRF, allowlist and redirect-attack protections."""
from __future__ import annotations

import pytest

from app.collectors import safety
from app.collectors.safety import (
    DomainNotAllowedError,
    RequestPolicy,
    SSRFError,
    assert_content_type_allowed,
    assert_host_allowed,
    assert_redirect_allowed,
    assert_request_allowed,
    assert_size_allowed,
)


@pytest.fixture
def policy() -> RequestPolicy:
    return RequestPolicy(allowed_domains={"tnau.ac.in"})


@pytest.fixture
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin DNS to a public address so tests do not depend on the network."""
    monkeypatch.setattr(safety, "resolve_host", lambda host: ["93.184.216.34"])


class TestDomainAllowlist:
    def test_registered_domain_is_allowed(self, policy, public_dns) -> None:
        assert assert_request_allowed("https://agritech.tnau.ac.in/x", policy)

    def test_unregistered_domain_is_refused(self, policy, public_dns) -> None:
        with pytest.raises(DomainNotAllowedError):
            assert_request_allowed("https://icar.gov.in/x", policy)

    def test_suffix_confusion_is_refused(self, policy, public_dns) -> None:
        # "tnau.ac.in.attacker.com" must not satisfy an allowlist of tnau.ac.in.
        with pytest.raises(DomainNotAllowedError):
            assert_request_allowed("https://tnau.ac.in.attacker.com/x", policy)

    def test_prefix_confusion_is_refused(self, policy, public_dns) -> None:
        with pytest.raises(DomainNotAllowedError):
            assert_request_allowed("https://nottnau.ac.in/x", policy)


class TestPrivateNetworkBlocking:
    @pytest.mark.parametrize(
        "host",
        [
            "127.0.0.1",
            "0.0.0.0",
            "10.0.0.5",
            "172.16.3.4",
            "192.168.1.1",
            "169.254.169.254",
            "[::1]",
            "100.100.100.200",
        ],
    )
    def test_literal_private_addresses_are_blocked(self, host: str) -> None:
        wide = RequestPolicy(allowed_domains={host.strip("[]")})
        with pytest.raises(SSRFError):
            assert_request_allowed(f"https://{host}/x", wide)

    def test_localhost_hostname_is_blocked(self) -> None:
        with pytest.raises(SSRFError):
            assert_host_allowed("localhost", RequestPolicy(allowed_domains={"localhost"}))

    def test_cloud_metadata_hostname_is_blocked(self) -> None:
        with pytest.raises(SSRFError):
            assert_host_allowed(
                "metadata.google.internal",
                RequestPolicy(allowed_domains={"metadata.google.internal"}),
            )

    def test_dns_rebinding_to_a_private_address_is_blocked(
        self, policy: RequestPolicy, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # An allowlisted name that resolves inward must still be refused.
        monkeypatch.setattr(safety, "resolve_host", lambda host: ["10.1.2.3"])
        with pytest.raises(SSRFError, match="private"):
            assert_request_allowed("https://agritech.tnau.ac.in/x", policy)

    def test_ipv4_mapped_ipv6_is_blocked(
        self, policy: RequestPolicy, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(safety, "resolve_host", lambda host: ["::ffff:127.0.0.1"])
        with pytest.raises(SSRFError):
            assert_request_allowed("https://agritech.tnau.ac.in/x", policy)

    def test_unresolvable_host_is_refused(
        self, policy: RequestPolicy, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import socket

        def _boom(host: str) -> list[str]:
            raise socket.gaierror("no such host")

        monkeypatch.setattr(safety, "resolve_host", _boom)
        with pytest.raises(SSRFError):
            assert_request_allowed("https://agritech.tnau.ac.in/x", policy)

    def test_private_networks_can_be_enabled_for_local_testing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(safety, "resolve_host", lambda host: ["127.0.0.1"])
        permissive = RequestPolicy(
            allowed_domains={"localtest.me"}, allow_private_networks=True
        )
        assert assert_request_allowed("https://localtest.me/x", permissive)


class TestRedirectValidation:
    def test_redirect_off_the_allowlist_is_refused(self, policy, public_dns) -> None:
        with pytest.raises(DomainNotAllowedError):
            assert_redirect_allowed(
                "https://evil.example.com/x",
                from_url="https://agritech.tnau.ac.in/a",
                policy=policy,
            )

    def test_redirect_to_a_private_address_is_refused(
        self, policy: RequestPolicy, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(safety, "resolve_host", lambda host: ["127.0.0.1"])
        with pytest.raises(SSRFError):
            assert_redirect_allowed(
                "https://agritech.tnau.ac.in/internal",
                from_url="https://agritech.tnau.ac.in/a",
                policy=policy,
            )

    def test_relative_redirect_is_resolved_against_the_origin(
        self, policy, public_dns
    ) -> None:
        target = assert_redirect_allowed(
            "/agriculture/", from_url="https://agritech.tnau.ac.in/a", policy=policy
        )
        assert target == "https://agritech.tnau.ac.in/agriculture/"

    def test_redirect_to_a_non_http_scheme_is_refused(self, policy, public_dns) -> None:
        with pytest.raises(SSRFError):
            assert_redirect_allowed(
                "file:///etc/passwd",
                from_url="https://agritech.tnau.ac.in/a",
                policy=policy,
            )


class TestResponseValidation:
    def test_disallowed_content_type(self, policy: RequestPolicy) -> None:
        with pytest.raises(SSRFError):
            assert_content_type_allowed("application/x-msdownload", policy)

    def test_allowed_content_type_with_charset(self, policy: RequestPolicy) -> None:
        assert assert_content_type_allowed("text/html; charset=utf-8", policy) == "text/html"

    def test_missing_content_type_is_tolerated(self, policy: RequestPolicy) -> None:
        assert assert_content_type_allowed(None, policy) is None

    def test_oversized_response_is_refused(self) -> None:
        small = RequestPolicy(allowed_domains={"tnau.ac.in"}, max_response_bytes=1024)
        with pytest.raises(SSRFError):
            assert_size_allowed(2048, small)

    def test_size_within_limit_passes(self) -> None:
        small = RequestPolicy(allowed_domains={"tnau.ac.in"}, max_response_bytes=1024)
        assert_size_allowed(1000, small)
