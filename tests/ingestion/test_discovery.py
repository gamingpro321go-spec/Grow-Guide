"""End-to-end discovery audit against a mocked agricultural portal.

The whole site is served by respx, so the test is deterministic and makes no
real network requests, while still exercising the real client, robots parser,
sitemap parser, scope rules, section classifier and report builder.
"""
from __future__ import annotations

import httpx
import pytest
import respx

from app.collectors import safety
from app.collectors.discovery import run_discovery
from app.collectors.http_client import SafeHttpClient
from app.collectors.permissions import Capability, evaluate
from app.collectors.safety import RequestPolicy
from app.database.models.enums import PermissionStatus

BASE = "https://agritech.tnau.ac.in"

ROBOTS = f"""User-agent: *
Disallow: /admin/
Crawl-delay: 0

Sitemap: {BASE}/sitemap.xml
"""

SITEMAP = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>{BASE}/agriculture/</loc><lastmod>2024-05-02</lastmod></url>
  <url><loc>{BASE}/horticulture/</loc></url>
  <url><loc>{BASE}/admin/secret.html</loc></url>
</urlset>
"""

HOME = """<html lang="en"><head><title>TNAU Agritech Portal</title></head>
<body>
  <a href="/agriculture/">Agriculture</a>
  <a href="/horticulture/">Horticulture</a>
  <a href="/fishery/index.html">Fisheries</a>
  <a href="/disclaimer.html">Disclaimer</a>
  <a href="/docs/paddy-guide.pdf">Paddy guide (PDF)</a>
  <a href="https://icar.gov.in/research">ICAR</a>
  <a href="mailto:info@tnau.ac.in">Mail</a>
  <a href="/admin/secret.html">Admin</a>
</body></html>
"""

AGRICULTURE = f"""<html lang="en"><head><title>Agriculture</title></head>
<body><a href="{BASE}/agriculture/soils.html">Soils</a></body></html>
"""

TAMIL = """<html><head><title>&#2970;&#3016;&#2997;&#2990;&#3021;</title></head>
<body><p>&#2984;&#3014;&#2994;&#3021; &#2970;&#3006;&#2965;&#3009;&#2986;&#2975;&#3007;</p></body></html>
"""


@pytest.fixture(autouse=True)
def _pin_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(safety, "resolve_host", lambda host: ["93.184.216.34"])


def _mock_site(router: respx.Router) -> None:
    router.get(f"{BASE}/robots.txt").mock(
        return_value=httpx.Response(200, text=ROBOTS, headers={"content-type": "text/plain"})
    )
    router.get(f"{BASE}/sitemap.xml").mock(
        return_value=httpx.Response(
            200, content=SITEMAP.encode(), headers={"content-type": "application/xml"}
        )
    )
    router.get(f"{BASE}/").mock(
        return_value=httpx.Response(200, text=HOME, headers={"content-type": "text/html"})
    )
    router.get(f"{BASE}/agriculture/").mock(
        return_value=httpx.Response(
            200, text=AGRICULTURE, headers={"content-type": "text/html"}
        )
    )
    router.get(f"{BASE}/horticulture/").mock(
        return_value=httpx.Response(200, text=TAMIL, headers={"content-type": "text/html"})
    )
    router.get(f"{BASE}/fishery/").mock(
        return_value=httpx.Response(200, text="<html><title>Fish</title></html>",
                                    headers={"content-type": "text/html"})
    )
    router.get(f"{BASE}/disclaimer.html").mock(
        return_value=httpx.Response(
            200, text="<html><title>Disclaimer</title></html>",
            headers={"content-type": "text/html"},
        )
    )
    router.get(f"{BASE}/docs/paddy-guide.pdf").mock(
        return_value=httpx.Response(
            200,
            content=b"%PDF-1.4 fake",
            headers={"content-type": "application/pdf", "content-length": "13"},
        )
    )
    router.get(f"{BASE}/agriculture/soils.html").mock(
        return_value=httpx.Response(
            200, text="<html><title>Soils</title></html>",
            headers={"content-type": "text/html"},
        )
    )
    router.get(f"{BASE}/sitemap_index.xml").mock(return_value=httpx.Response(404))
    router.get(f"{BASE}/sitemap-index.xml").mock(return_value=httpx.Response(404))
    router.get(f"{BASE}/sitemap.xml.gz").mock(return_value=httpx.Response(404))


def _client() -> SafeHttpClient:
    return SafeHttpClient(
        RequestPolicy(allowed_domains={"tnau.ac.in"}),
        delay_seconds=0,
    )


def _run(scope: str = "domain_discovery", max_depth: int = 2, max_urls: int = 100):
    decision = evaluate(PermissionStatus.DISCOVERY_ALLOWED, Capability.DISCOVER_METADATA)
    with _client() as client:
        return run_discovery(
            base_url=f"{BASE}/",
            scope=scope,
            max_depth=max_depth,
            max_urls=max_urls,
            permission=decision,
            permission_status=PermissionStatus.DISCOVERY_ALLOWED,
            client=client,
        )


@respx.mock
def test_discovery_inspects_robots_and_sitemaps() -> None:
    _mock_site(respx.mock)
    result = _run()

    assert result.robots["exists"] is True
    assert f"{BASE}/sitemap.xml" in result.robots["sitemaps_declared"]
    assert "not a copyright licence" in result.robots["interpretation"]

    sitemap = next(s for s in result.sitemaps if s["url"] == f"{BASE}/sitemap.xml")
    assert sitemap["entry_count"] == 3
    assert sitemap["declared_in_robots"] is True


@respx.mock
def test_discovery_builds_a_url_inventory() -> None:
    _mock_site(respx.mock)
    result = _run()
    urls = {u.canonical_url: u for u in result.urls}

    assert f"{BASE}/" in urls
    assert f"{BASE}/agriculture/" in urls
    assert urls[f"{BASE}/"].title == "TNAU Agritech Portal"
    assert urls[f"{BASE}/agriculture/"].sitemap_lastmod == "2024-05-02"
    # Links found two hops deep are reached with max_depth=2.
    assert f"{BASE}/agriculture/soils.html" in urls


@respx.mock
def test_robots_disallowed_urls_are_recorded_but_never_fetched() -> None:
    _mock_site(respx.mock)
    result = _run()
    admin = next(u for u in result.urls if u.canonical_url.endswith("/admin/secret.html"))

    assert admin.status == "robots_disallowed"
    assert admin.robots_allowed is False
    assert admin.http_status is None  # proves no request was made
    assert all(
        call.request.url.path != "/admin/secret.html" for call in respx.calls
    )


@respx.mock
def test_external_domains_are_catalogued_as_candidates_not_fetched() -> None:
    _mock_site(respx.mock)
    result = _run()

    assert "icar.gov.in" in result.external_domains
    external = next(u for u in result.urls if u.domain == "icar.gov.in")
    assert external.is_external is True
    assert external.status == "external"
    assert external.http_status is None
    assert "own source registration" in external.extra["note"]
    assert all("icar.gov.in" not in str(call.request.url) for call in respx.calls)


@respx.mock
def test_sections_are_classified() -> None:
    _mock_site(respx.mock)
    result = _run()

    assert "agriculture" in result.sections
    assert "horticulture" in result.sections
    assert result.sections["horticulture"]["inferred_category"] == "horticulture"


@respx.mock
def test_tamil_content_is_detected() -> None:
    _mock_site(respx.mock)
    result = _run()
    tamil_page = next(u for u in result.urls if u.canonical_url == f"{BASE}/horticulture/")
    assert tamil_page.detected_language == "ta"


@respx.mock
def test_pdfs_are_located_but_not_downloaded() -> None:
    _mock_site(respx.mock)
    result = _run()
    pdf = next(u for u in result.urls if u.canonical_url.endswith(".pdf"))

    assert pdf.extra.get("is_pdf") is True
    assert "NOT downloaded or retained" in pdf.extra["note"]


@respx.mock
def test_policy_documents_are_flagged_for_human_reading() -> None:
    _mock_site(respx.mock)
    result = _run()
    assert any("disclaimer" in d["url"] for d in result.policy_documents)
    assert all(d["requires_human_reading"] for d in result.policy_documents)


@respx.mock
def test_report_declares_that_no_content_was_retained() -> None:
    _mock_site(respx.mock)
    report = _run().to_report()

    assert report["content_retained"] is False
    assert report["summary"]["urls_discovered"] > 0
    assert any("metadata only" in note for note in report["notes"])
    assert any("Content extraction is BLOCKED" in gap for gap in report["permission_gaps"])


@respx.mock
def test_single_page_scope_visits_only_the_seed() -> None:
    _mock_site(respx.mock)
    result = _run(scope="single_page", max_depth=2)

    internal_fetched = [u for u in result.urls if not u.is_external and u.http_status]
    assert [u.canonical_url for u in internal_fetched] == [f"{BASE}/"]
    out_of_scope = [u for u in result.urls if u.status == "out_of_scope"]
    assert out_of_scope


@respx.mock
def test_url_limit_is_respected_and_reported() -> None:
    _mock_site(respx.mock)
    result = _run(max_urls=3)
    assert len(result.urls) <= 3
    assert any("URL limit" in note for note in result.notes)


def test_discovery_without_permission_makes_no_requests() -> None:
    decision = evaluate(PermissionStatus.PENDING, Capability.DISCOVER_METADATA)
    with respx.mock(assert_all_called=False) as router:
        _mock_site(router)
        result = run_discovery(
            base_url=f"{BASE}/",
            scope="domain_discovery",
            max_depth=1,
            max_urls=10,
            permission=decision,
            permission_status=PermissionStatus.PENDING,
            client=_client(),
        )
        assert len(router.calls) == 0

    assert result.urls == []
    assert result.errors[0].stage == "permission_gate"
    assert "not authorised" in result.notes[-1]


@respx.mock
def test_fetch_errors_are_recorded_without_aborting_the_audit() -> None:
    _mock_site(respx.mock)
    respx.mock.get(f"{BASE}/fishery/").mock(return_value=httpx.Response(500))
    result = _run()

    fishery = next(u for u in result.urls if u.canonical_url == f"{BASE}/fishery/")
    assert fishery.http_status == 500
    # A 500 is still a successful metadata observation; other pages continue.
    assert len(result.urls) > 5
