"""API integration: the full TNAU discovery-audit flow.

This is the acceptance test for the Milestone 2 demonstration: register the
TNAU portal, see extraction blocked, record a discovery grant, run a
discovery-only audit and read the inventory report.
"""
from __future__ import annotations

import os

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.collectors import safety
from app.database.models import AuditLog, KnowledgeSource, SourceDocument, SourcePage

BASE = "https://agritech.tnau.ac.in"

ROBOTS = f"""User-agent: *
Disallow: /admin/

Sitemap: {BASE}/sitemap.xml
"""

SITEMAP = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>{BASE}/agriculture/</loc><lastmod>2024-05-02</lastmod></url>
  <url><loc>{BASE}/horticulture/</loc></url>
</urlset>
"""

HOME = """<html lang="en"><head><title>TNAU Agritech Portal</title></head><body>
<a href="/agriculture/">Agriculture</a>
<a href="/fishery/">Fisheries</a>
<a href="/disclaimer.html">Disclaimer</a>
<a href="/docs/paddy.pdf">Paddy PDF</a>
<a href="https://icar.gov.in/x">ICAR</a>
<a href="/admin/secret.html">Admin</a>
</body></html>
"""


@pytest.fixture(autouse=True)
def _pin_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(safety, "resolve_host", lambda host: ["93.184.216.34"])


@pytest.fixture
def mocked_site():
    with respx.mock(assert_all_called=False) as router:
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
        for path in ("/agriculture/", "/horticulture/", "/fishery/", "/disclaimer.html"):
            router.get(f"{BASE}{path}").mock(
                return_value=httpx.Response(
                    200,
                    text=f"<html><title>{path}</title></html>",
                    headers={"content-type": "text/html"},
                )
            )
        router.get(f"{BASE}/docs/paddy.pdf").mock(
            return_value=httpx.Response(
                200, content=b"%PDF-1.4", headers={"content-type": "application/pdf"}
            )
        )
        router.route(host="agritech.tnau.ac.in").mock(return_value=httpx.Response(404))
        yield router


def _grant_discovery(client: TestClient, headers: dict, source_id: str) -> None:
    response = client.post(
        f"/api/v1/sources/{source_id}/permissions",
        json={
            "status": "discovery_allowed",
            "basis": "robots.txt permits crawling; audit records URL metadata only.",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text


class TestPermissionGateOnDiscovery:
    def test_discovery_is_blocked_while_permission_is_pending(
        self, client: TestClient, admin_headers: dict, tnau_source: KnowledgeSource, mocked_site
    ) -> None:
        response = client.post(
            f"/api/v1/sources/{tnau_source.id}/discovery",
            json={"max_depth": 1, "max_urls": 20},
            headers=admin_headers,
        )
        assert response.status_code == 201
        body = response.json()
        assert body["status"] == "blocked_by_permission"
        assert "does not grant" in body["failure_reason"]
        # Critically: no outbound request was made at all.
        assert len(mocked_site.calls) == 0

    def test_blocked_attempt_is_audited(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        db: Session,
        mocked_site,
    ) -> None:
        client.post(
            f"/api/v1/sources/{tnau_source.id}/discovery",
            json={"max_urls": 5},
            headers=admin_headers,
        )
        actions = {a.action for a in db.query(AuditLog).all()}
        assert "discovery.requested" in actions


class TestDiscoveryAudit:
    def test_full_tnau_discovery_flow(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        mocked_site,
    ) -> None:
        source_id = str(tnau_source.id)
        _grant_discovery(client, admin_headers, source_id)

        created = client.post(
            f"/api/v1/sources/{source_id}/discovery",
            json={"max_depth": 1, "max_urls": 50, "run_inline": False},
            headers=admin_headers,
        )
        assert created.status_code == 201
        job_id = created.json()["id"]
        assert created.json()["reference"].startswith("GG-INGEST-TNAU")

        run = client.post(f"/api/v1/jobs/{job_id}/run", headers=admin_headers)
        assert run.status_code == 200, run.text
        job = run.json()

        assert job["status"] == "completed"
        assert job["urls_discovered"] > 0
        assert job["report"]["content_retained"] is False
        assert job["report"]["robots"]["exists"] is True
        assert job["report"]["summary"]["external_domains"] >= 1

    def test_inventory_report_reflects_the_database(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        db: Session,
        mocked_site,
    ) -> None:
        source_id = str(tnau_source.id)
        _grant_discovery(client, admin_headers, source_id)
        created = client.post(
            f"/api/v1/sources/{source_id}/discovery",
            json={"max_depth": 1, "max_urls": 50, "run_inline": False},
            headers=admin_headers,
        )
        client.post(f"/api/v1/jobs/{created.json()['id']}/run", headers=admin_headers)

        report = client.get(
            f"/api/v1/sources/{source_id}/inventory", headers=admin_headers
        ).json()

        stored_pages = db.query(SourcePage).filter(SourcePage.source_id == tnau_source.id).count()
        assert report["totals"]["urls_total"] == stored_pages
        assert report["source"]["name"] == "TNAU Agritech Portal"
        assert report["latest_job"]["status"] == "completed"

        sections = {s["section"] for s in report["sections"]}
        assert "agriculture" in sections
        assert any(d["domain"] == "icar.gov.in" for d in report["external_domains"])
        assert report["robots"]["exists"] is True
        assert any("disclaimer" in d["url"] for d in report["policy_documents"])
        assert any("extraction" in g.lower() for g in report["permission_gaps"])

    def test_discovery_retains_no_documents(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        db: Session,
        mocked_site,
    ) -> None:
        source_id = str(tnau_source.id)
        _grant_discovery(client, admin_headers, source_id)
        created = client.post(
            f"/api/v1/sources/{source_id}/discovery",
            json={"max_depth": 1, "max_urls": 50, "run_inline": False},
            headers=admin_headers,
        )
        client.post(f"/api/v1/jobs/{created.json()['id']}/run", headers=admin_headers)

        # The core guarantee: a discovery audit creates URL metadata only.
        assert db.query(SourcePage).count() > 0
        assert db.query(SourceDocument).count() == 0

    def test_page_inventory_is_filterable(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        mocked_site,
    ) -> None:
        source_id = str(tnau_source.id)
        _grant_discovery(client, admin_headers, source_id)
        created = client.post(
            f"/api/v1/sources/{source_id}/discovery",
            json={"max_depth": 1, "max_urls": 50, "run_inline": False},
            headers=admin_headers,
        )
        client.post(f"/api/v1/jobs/{created.json()['id']}/run", headers=admin_headers)

        everything = client.get(
            f"/api/v1/sources/{source_id}/pages", headers=admin_headers
        ).json()
        assert everything["total"] > 0

        external = client.get(
            f"/api/v1/sources/{source_id}/pages?is_external=true", headers=admin_headers
        ).json()
        assert external["total"] >= 1
        assert all(p["is_external"] for p in external["items"])

        disallowed = client.get(
            f"/api/v1/sources/{source_id}/pages?status=robots_disallowed",
            headers=admin_headers,
        ).json()
        assert disallowed["total"] >= 1
        assert all(p["http_status"] is None for p in disallowed["items"])

        searched = client.get(
            f"/api/v1/sources/{source_id}/pages?search=agriculture", headers=admin_headers
        ).json()
        assert searched["total"] >= 1

    def test_rerunning_discovery_updates_rather_than_duplicates(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        db: Session,
        mocked_site,
    ) -> None:
        source_id = str(tnau_source.id)
        _grant_discovery(client, admin_headers, source_id)
        counts = []
        for _ in range(2):
            created = client.post(
                f"/api/v1/sources/{source_id}/discovery",
                json={"max_depth": 1, "max_urls": 50, "run_inline": False},
                headers=admin_headers,
            )
            client.post(f"/api/v1/jobs/{created.json()['id']}/run", headers=admin_headers)
            db.expire_all()
            counts.append(db.query(SourcePage).count())
        assert counts[0] == counts[1]


class TestJobsAndOverview:
    def test_jobs_are_listed_and_filterable(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        mocked_site,
    ) -> None:
        client.post(
            f"/api/v1/sources/{tnau_source.id}/discovery",
            json={"max_urls": 5},
            headers=admin_headers,
        )
        jobs = client.get("/api/v1/jobs", headers=admin_headers).json()
        assert len(jobs) == 1
        assert jobs[0]["job_type"] == "discovery_audit"

        blocked = client.get(
            "/api/v1/jobs?status=blocked_by_permission", headers=admin_headers
        ).json()
        assert len(blocked) == 1

    def test_overview_counts_come_from_the_database(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
        mocked_site,
    ) -> None:
        source_id = str(tnau_source.id)
        _grant_discovery(client, admin_headers, source_id)
        created = client.post(
            f"/api/v1/sources/{source_id}/discovery",
            json={"max_depth": 1, "max_urls": 50, "run_inline": False},
            headers=admin_headers,
        )
        client.post(f"/api/v1/jobs/{created.json()['id']}/run", headers=admin_headers)

        overview = client.get("/api/v1/overview", headers=admin_headers).json()
        counts = overview["counts"]

        assert counts["sources"] == 1
        assert counts["sources_by_permission"]["discovery_allowed"] == 1
        assert counts["discovered_urls"] > 0
        assert counts["external_urls"] >= 1
        # Nothing has been extracted, so these are genuinely zero.
        assert counts["documents"] == 0
        assert counts["knowledge_records"] == 0
        assert counts["species"] == 0
        assert overview["content_extraction_enabled"] is False
        assert overview["publishing_enabled"] is False

    def test_overview_declares_module_implementation_state(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        overview = client.get("/api/v1/overview", headers=admin_headers).json()
        modules = {m["key"]: m for m in overview["modules"]}
        assert modules["website-collector"]["state"] == "available"
        # Packages list from real rows and the Android client reads them, but
        # generating one is part of publishing, which is not built.
        assert modules["packages"]["state"] == "in_progress"
        assert modules["packages"]["milestone"] == 5
        # Publishing itself must stay honestly unbuilt. This is the assertion
        # that stops the inventory being inflated to look finished.
        assert modules["publishing"]["state"] == "planned"
        # Every module must declare a state so no screen invents data. Asserted
        # as a property rather than a count: the inventory grows as modules are
        # built, and a magic number would just need bumping each time.
        assert len(modules) >= 24
        assert all(
            m["state"] in {"available", "in_progress", "planned"} for m in modules.values()
        )
        assert all(m["detail"] and m["milestone"] for m in modules.values())

    def test_audit_log_endpoint(
        self,
        client: TestClient,
        admin_headers: dict,
        tnau_source: KnowledgeSource,
    ) -> None:
        logs = client.get("/api/v1/audit-logs", headers=admin_headers).json()
        assert logs["total"] >= 1
        assert {"action", "actor_email", "summary"} <= set(logs["items"][0])

        filtered = client.get(
            "/api/v1/audit-logs?action=auth.login", headers=admin_headers
        ).json()
        assert all(i["action"] == "auth.login" for i in filtered["items"])

    def test_runtime_settings_exclude_secrets(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        """No credential VALUE may be returned, only whether one is set.

        Checked structurally rather than by substring: a field that mentions a
        credential is acceptable precisely when it is a boolean
        ``*_configured`` flag, which is the pattern the API uses to report
        "this is set" without disclosing what it is set to.
        """
        body = client.get("/api/v1/settings", headers=admin_headers).json()
        serialised = str(body)

        # The actual secrets in this environment must be absent.
        assert "test-secret-key" not in serialised
        assert os.environ.get("SECRET_KEY", "\0") not in serialised

        def _assert_no_bare_credentials(node, path: str = "") -> None:
            if isinstance(node, dict):
                for key, value in node.items():
                    here = f"{path}.{key}" if path else key
                    mentions_credential = any(
                        token in key.lower() for token in ("secret", "key", "password", "token")
                    )
                    if mentions_credential and not key.endswith("_configured"):
                        # A credential-ish field is only allowed when its value
                        # is plainly not the credential itself.
                        assert isinstance(value, dict | list | bool | int | float), (
                            f"{here} may expose a credential value"
                        )
                    if mentions_credential and key.endswith("_configured"):
                        assert isinstance(value, bool), f"{here} must be a boolean flag"
                    _assert_no_bare_credentials(value, here)
            elif isinstance(node, list):
                for index, item in enumerate(node):
                    _assert_no_bare_credentials(item, f"{path}[{index}]")

        _assert_no_bare_credentials(body)
        # The flags report presence as a boolean. Whether a credential happens
        # to be configured in this environment is not what is under test.
        assert isinstance(body["ai_providers"]["claude_key_configured"], bool)
        assert isinstance(body["storage"]["supabase_secret_key_configured"], bool)


class TestPackageDistributionApi:
    def test_package_list_is_empty_but_well_formed(self, client: TestClient) -> None:
        body = client.get("/api/v1/packages").json()
        assert body["packages"] == []
        assert body["count"] == 0
        # The note must explain WHY it is empty rather than implying the
        # feature is unbuilt: building is implemented, nothing is published.
        assert "redistribution permission" in body["note"]

    def test_unknown_package_manifest_is_404(self, client: TestClient) -> None:
        assert client.get("/api/v1/packages/core/manifest").status_code == 404

    def test_download_of_unknown_package_is_404(self, client: TestClient) -> None:
        assert client.get("/api/v1/packages/core/download").status_code == 404
