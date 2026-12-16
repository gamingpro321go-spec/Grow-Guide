"""Regression tests: two audits must retain separate URL histories.

Before this fix, ``source_pages`` was upserted on (source, canonical_url) and
the upsert reassigned ``job_id``. A second audit of the same site therefore
claimed every URL the first audit had found, and the first job was left with
zero URLs attributed to it.
"""
from __future__ import annotations

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collectors import safety
from app.database.models import (
    IngestionJob,
    KnowledgeSource,
    SourcePage,
    SourcePageObservation,
)
from app.services.discovery_jobs import (
    create_discovery_job,
    execute_discovery_job,
    observation_history,
    observations_for_job,
)
from app.services.sources import record_permission

BASE = "https://agritech.tnau.ac.in"

ROBOTS = "User-agent: *\nDisallow: /admin/\n"

# Audit 1 sees three pages. Audit 2 sees the same three plus one new one, and
# the shared pages answer differently the second time.
HOME_V1 = """<html lang="en"><head><title>Portal</title></head><body>
<a href="/agriculture/">Agriculture</a>
<a href="/horticulture/">Horticulture</a>
</body></html>
"""

HOME_V2 = """<html lang="en"><head><title>Portal (revised)</title></head><body>
<a href="/agriculture/">Agriculture</a>
<a href="/horticulture/">Horticulture</a>
<a href="/fishery/">Fisheries</a>
</body></html>
"""


@pytest.fixture(autouse=True)
def _pin_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(safety, "resolve_host", lambda host: ["93.184.216.34"])


def _html(body: str) -> httpx.Response:
    return httpx.Response(200, text=body, headers={"content-type": "text/html"})


def site_v1() -> respx.MockRouter:
    """A fresh router for the site as audit 1 sees it.

    Built per call rather than yielded from a fixture: a respx router cannot be
    re-entered once its context has exited, and these tests deliberately run
    several audits in sequence.
    """
    router = respx.mock(assert_all_called=False)
    router.get(f"{BASE}/robots.txt").mock(
        return_value=httpx.Response(200, text=ROBOTS, headers={"content-type": "text/plain"})
    )
    router.get(f"{BASE}/").mock(return_value=_html(HOME_V1))
    router.get(f"{BASE}/agriculture/").mock(
        return_value=_html("<html lang='en'><title>Agriculture</title></html>")
    )
    router.get(f"{BASE}/horticulture/").mock(
        return_value=_html("<html lang='en'><title>Horticulture</title></html>")
    )
    router.route(host="agritech.tnau.ac.in").mock(return_value=httpx.Response(404))
    return router


def site_v2() -> respx.MockRouter:
    """The same site after it changed: new page, new titles, Tamil content."""
    router = respx.mock(assert_all_called=False)
    router.get(f"{BASE}/robots.txt").mock(
        return_value=httpx.Response(200, text=ROBOTS, headers={"content-type": "text/plain"})
    )
    router.get(f"{BASE}/").mock(return_value=_html(HOME_V2))
    router.get(f"{BASE}/agriculture/").mock(
        return_value=_html(
            "<html lang='ta'><title>&#2970;&#3016;&#2997;&#2990;&#3021;</title></html>"
        )
    )
    router.get(f"{BASE}/horticulture/").mock(
        return_value=httpx.Response(404, text="gone", headers={"content-type": "text/html"})
    )
    router.get(f"{BASE}/fishery/").mock(
        return_value=_html("<html lang='en'><title>Fisheries</title></html>")
    )
    router.route(host="agritech.tnau.ac.in").mock(return_value=httpx.Response(404))
    return router


@pytest.fixture
def discoverable_source(db: Session, tnau_source: KnowledgeSource) -> KnowledgeSource:
    record_permission(
        db,
        source=tnau_source,
        status="discovery_allowed",
        basis="Metadata-only audit; records URL metadata and retains no content.",
    )
    db.commit()
    return tnau_source


def _run_audit(db: Session, source: KnowledgeSource, reference: str) -> IngestionJob:
    job = create_discovery_job(
        db, source=source, reference=reference, max_depth=1, max_urls=20
    )
    execute_discovery_job(db, job)
    db.commit()
    return job


class TestTwoAuditsKeepSeparateHistories:
    def test_each_job_keeps_its_own_observations(
        self,
        db: Session,
        discoverable_source: KnowledgeSource,
    ) -> None:
        with site_v1():
            first = _run_audit(db, discoverable_source, "GG-TEST-HIST-001")
        first_id = first.id
        first_urls = {o.canonical_url for o in observations_for_job(db, job_id=first_id)}
        assert first_urls, "the first audit recorded observations"

        with site_v2():
            second = _run_audit(db, discoverable_source, "GG-TEST-HIST-002")

        # THE REGRESSION: the first job must still own its own rows.
        still_first = observations_for_job(db, job_id=first_id)
        assert {o.canonical_url for o in still_first} == first_urls
        assert len(still_first) > 0

        second_urls = {
            o.canonical_url for o in observations_for_job(db, job_id=second.id)
        }
        assert second_urls != first_urls, "audit 2 saw a different set of URLs"
        assert first_urls < second_urls or first_urls & second_urls

    def test_an_earlier_jobs_url_attribution_is_never_overwritten(
        self,
        db: Session,
        discoverable_source: KnowledgeSource,
    ) -> None:
        with site_v1():
            first = _run_audit(db, discoverable_source, "GG-TEST-HIST-001")
        pages_found_first = {
            page.canonical_url
            for page in db.scalars(
                select(SourcePage).where(SourcePage.job_id == first.id)
            )
        }
        assert pages_found_first

        with site_v2():
            second = _run_audit(db, discoverable_source, "GG-TEST-HIST-002")

        # job_id still names the job that FIRST discovered each URL.
        pages_still_first = {
            page.canonical_url
            for page in db.scalars(
                select(SourcePage).where(SourcePage.job_id == first.id)
            )
        }
        assert pages_still_first == pages_found_first

        # The newly-found URL is attributed to the second job, not the first.
        new_pages = {
            page.canonical_url
            for page in db.scalars(
                select(SourcePage).where(SourcePage.job_id == second.id)
            )
        }
        assert f"{BASE}/fishery/" in new_pages
        assert f"{BASE}/fishery/" not in pages_found_first

    def test_the_same_url_is_observed_once_per_job(
        self,
        db: Session,
        discoverable_source: KnowledgeSource,
    ) -> None:
        with site_v1():
            first = _run_audit(db, discoverable_source, "GG-TEST-HIST-001")
        with site_v2():
            second = _run_audit(db, discoverable_source, "GG-TEST-HIST-002")

        page = db.scalar(
            select(SourcePage).where(SourcePage.canonical_url == f"{BASE}/agriculture/")
        )
        history = observation_history(db, page_id=page.id)
        assert len(history) == 2
        assert [o.job_id for o in history] == [first.id, second.id]
        assert page.observation_count == 2
        assert page.job_id == first.id, "first discoverer is permanent"
        assert page.last_job_id == second.id, "latest observer is tracked separately"

    def test_job_specific_metadata_is_preserved_per_observation(
        self,
        db: Session,
        discoverable_source: KnowledgeSource,
    ) -> None:
        """Each observation keeps the metadata that job actually recorded."""
        with site_v1():
            _run_audit(db, discoverable_source, "GG-TEST-HIST-001")
        with site_v2():
            _run_audit(db, discoverable_source, "GG-TEST-HIST-002")

        page = db.scalar(
            select(SourcePage).where(SourcePage.canonical_url == f"{BASE}/agriculture/")
        )
        before, after = observation_history(db, page_id=page.id)

        # Audit 1 saw English; audit 2 saw the Tamil revision.
        assert before.detected_language == "en"
        assert after.detected_language == "ta"
        assert before.title != after.title
        assert before.http_status == 200
        assert after.http_status == 200
        # Every observation stamps when it was made and which rules classified it.
        assert before.observed_at is not None
        assert before.section_rule_version
        assert before.section == after.section == "agriculture"
        assert before.discovery_depth == after.discovery_depth
        assert before.content_type == "text/html"

    def test_a_url_that_breaks_keeps_its_healthy_observation(
        self,
        db: Session,
        discoverable_source: KnowledgeSource,
    ) -> None:
        """/horticulture/ returns 200 then 404. Both facts survive."""
        with site_v1():
            _run_audit(db, discoverable_source, "GG-TEST-HIST-001")
        with site_v2():
            _run_audit(db, discoverable_source, "GG-TEST-HIST-002")

        page = db.scalar(
            select(SourcePage).where(
                SourcePage.canonical_url == f"{BASE}/horticulture/"
            )
        )
        statuses = [o.http_status for o in observation_history(db, page_id=page.id)]
        assert statuses == [200, 404]

    def test_rerunning_one_job_replaces_only_its_own_observations(
        self,
        db: Session,
        discoverable_source: KnowledgeSource,
    ) -> None:
        with site_v1():
            first = _run_audit(db, discoverable_source, "GG-TEST-HIST-001")
        with site_v2():
            second = _run_audit(db, discoverable_source, "GG-TEST-HIST-002")
        first_before = {
            (o.canonical_url, o.http_status)
            for o in observations_for_job(db, job_id=first.id)
        }

        # Re-run the SECOND job against the same site.
        with site_v2():
            execute_discovery_job(db, second)
            db.commit()

        assert {
            (o.canonical_url, o.http_status)
            for o in observations_for_job(db, job_id=first.id)
        } == first_before, "re-running job 2 must not touch job 1's rows"

        # And job 2 still has exactly one row per URL, not duplicates.
        second_rows = observations_for_job(db, job_id=second.id)
        assert len(second_rows) == len({o.canonical_url for o in second_rows})

    def test_observation_counts_stay_consistent_after_a_rerun(
        self,
        db: Session,
        discoverable_source: KnowledgeSource,
    ) -> None:
        with site_v1():
            _run_audit(db, discoverable_source, "GG-TEST-HIST-001")
        with site_v2():
            second = _run_audit(db, discoverable_source, "GG-TEST-HIST-002")
        with site_v2():
            execute_discovery_job(db, second)
            db.commit()

        pages = list(
            db.scalars(
                select(SourcePage).where(
                    SourcePage.source_id == discoverable_source.id
                )
            )
        )
        assert pages
        for page in pages:
            history = observation_history(db, page_id=page.id)
            # Every canonical URL has at least one observation, and the cached
            # counter matches the rows rather than drifting on each re-run.
            assert history, f"{page.canonical_url} has no observations"
            assert page.observation_count == len(history)
            # A re-run must not duplicate a job's row for the same URL.
            job_ids = [o.job_id for o in history]
            assert len(job_ids) == len(set(job_ids))

        # Total rows equal the sum of the per-page counters.
        total = db.scalar(
            select(func.count())
            .select_from(SourcePageObservation)
            .where(SourcePageObservation.source_id == discoverable_source.id)
        )
        assert total == sum(p.observation_count for p in pages)


class TestHistoryApi:
    def test_job_pages_endpoint_returns_that_jobs_observations(
        self,
        client: TestClient,
        admin_headers: dict,
        db: Session,
        discoverable_source: KnowledgeSource,
    ) -> None:
        with site_v1():
            first = _run_audit(db, discoverable_source, "GG-TEST-HIST-001")
        with site_v2():
            second = _run_audit(db, discoverable_source, "GG-TEST-HIST-002")

        first_body = client.get(
            f"/api/v1/jobs/{first.id}/pages?limit=500", headers=admin_headers
        ).json()
        second_body = client.get(
            f"/api/v1/jobs/{second.id}/pages?limit=500", headers=admin_headers
        ).json()

        assert first_body["total"] >= 1
        assert second_body["total"] > first_body["total"]
        assert all(
            item["job_reference"] == "GG-TEST-HIST-001" for item in first_body["items"]
        )
        first_urls = {i["canonical_url"] for i in first_body["items"]}
        assert f"{BASE}/fishery/" not in first_urls
        assert f"{BASE}/fishery/" in {i["canonical_url"] for i in second_body["items"]}

    def test_page_history_endpoint_lists_every_observation(
        self,
        client: TestClient,
        admin_headers: dict,
        db: Session,
        discoverable_source: KnowledgeSource,
    ) -> None:
        with site_v1():
            _run_audit(db, discoverable_source, "GG-TEST-HIST-001")
        with site_v2():
            _run_audit(db, discoverable_source, "GG-TEST-HIST-002")

        page = db.scalar(
            select(SourcePage).where(SourcePage.canonical_url == f"{BASE}/agriculture/")
        )
        body = client.get(
            f"/api/v1/pages/{page.id}/observations", headers=admin_headers
        ).json()
        assert body["total"] == 2
        assert [o["job_reference"] for o in body["observations"]] == [
            "GG-TEST-HIST-001",
            "GG-TEST-HIST-002",
        ]
        assert body["page"]["observation_count"] == 2

    def test_pages_can_be_filtered_by_observing_job(
        self,
        client: TestClient,
        admin_headers: dict,
        db: Session,
        discoverable_source: KnowledgeSource,
    ) -> None:
        with site_v1():
            first = _run_audit(db, discoverable_source, "GG-TEST-HIST-001")
        with site_v2():
            second = _run_audit(db, discoverable_source, "GG-TEST-HIST-002")

        observed = client.get(
            f"/api/v1/sources/{discoverable_source.id}/pages"
            f"?observed_by_job={first.id}&limit=500",
            headers=admin_headers,
        ).json()
        first_found = client.get(
            f"/api/v1/sources/{discoverable_source.id}/pages"
            f"?first_found_by_job={second.id}&limit=500",
            headers=admin_headers,
        ).json()

        assert f"{BASE}/fishery/" not in {i["canonical_url"] for i in observed["items"]}
        assert {i["canonical_url"] for i in first_found["items"]} == {
            f"{BASE}/fishery/"
        }

    def test_job_pages_endpoint_requires_authentication(
        self, client: TestClient, db: Session, discoverable_source: KnowledgeSource
    ) -> None:
        job = create_discovery_job(db, source=discoverable_source, max_urls=1)
        db.commit()
        assert client.get(f"/api/v1/jobs/{job.id}/pages").status_code == 401

    def test_unknown_job_is_a_404(self, client: TestClient, admin_headers: dict) -> None:
        missing = "00000000-0000-0000-0000-000000000000"
        response = client.get(f"/api/v1/jobs/{missing}/pages", headers=admin_headers)
        assert response.status_code == 404


class TestSectionRuleProvenance:
    def test_the_report_records_the_classifier_version(
        self, db: Session, discoverable_source: KnowledgeSource
    ) -> None:
        from app.collectors.sections import SECTION_RULE_VERSION

        with site_v1():
            job = _run_audit(db, discoverable_source, "GG-TEST-HIST-001")
        assert job.report["section_rule_version"] == SECTION_RULE_VERSION
        assert job.report["section_rules"], "the rule table travels with the report"

    def test_stored_urls_record_the_classifier_version(
        self, db: Session, discoverable_source: KnowledgeSource
    ) -> None:
        from app.collectors.sections import SECTION_RULE_VERSION

        with site_v1():
            _run_audit(db, discoverable_source, "GG-TEST-HIST-001")
        pages = list(
            db.scalars(
                select(SourcePage).where(
                    SourcePage.source_id == discoverable_source.id
                )
            )
        )
        assert pages
        assert all(p.section_rule_version == SECTION_RULE_VERSION for p in pages)

    def test_the_rule_reference_endpoint_explains_the_rules(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        body = client.get(
            "/api/v1/sources/section-rules/reference", headers=admin_headers
        ).json()
        assert body["version"]
        assert body["fallback_category"] == "other"
        assert any(r["section"] == "ta" for r in body["rules"])
        assert any("never" in note for note in body["matching"])
