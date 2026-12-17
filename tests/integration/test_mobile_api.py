"""The mobile API contract the Android application depends on.

These tests exist because the app ships separately from the server. A renamed
field is not a refactor here -- it is a broken installed copy on a phone that
cannot be fixed by redeploying the backend. So the field *names* are asserted,
not just the status codes.

They also pin the two behaviours a field device depends on most: a response
must never require a credential, and an empty table must explain itself rather
than looking like a failure.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.mobile import MOBILE_API_VERSION, SUPPORTED_LANGUAGES
from app.database.models import (
    KnowledgeSource,
    Species,
    SpeciesName,
    User,
    VerificationStatus,
)
from app.packages.builder import PackageSpec
from app.packages.publisher import build_and_publish
from app.packages.schema import PACKAGE_SCHEMA_VERSION
from app.processing.documents import (
    extract_document_record,
    register_document,
    review_document,
)
from app.services.sources import record_permission, register_source

MOBILE = "/api/v1/mobile"

HTML = b"""<html lang="en"><head><title>Coconut Nutrient Schedule</title></head>
<body><main><h1>Coconut Nutrient Schedule</h1>
<p>Coconut palms need potassium through the nut development stage.</p>
<h2>Application</h2>
<p>Split the potassium dose across four applications per year.</p>
</main></body></html>"""


def _publishable_source(db: Session) -> KnowledgeSource:
    source = register_source(
        db,
        name="Open Agri Source (synthetic fixture)",
        base_url="https://open.example.test/",
        category="agriculture",
        organisation="Example Institute",
        licence="CC BY 4.0 (synthetic test fixture)",
        attribution_text="Example Institute",
        request_delay_seconds=0,
    )
    record_permission(
        db,
        source=source,
        status="redistribution_allowed",
        basis="Synthetic fixture authored by this project and released for reuse.",
        evidence_url="https://open.example.test/licence",
    )
    db.commit()
    return source


@pytest.fixture
def approved_content(db: Session, reviewer_user: User) -> KnowledgeSource:
    source = _publishable_source(db)
    document = register_document(
        db, source=source, url="https://open.example.test/coconut.html"
    )
    db.commit()
    extract_document_record(db, document=document, payload=HTML)
    db.commit()
    review_document(db, document=document, approve=True, reviewer=reviewer_user)
    db.commit()
    return source


@pytest.fixture
def published(db: Session, approved_content: KnowledgeSource, tmp_path: Path):
    result = build_and_publish(
        db,
        PackageSpec(
            key="coconut",
            display_name="Coconut cultivation",
            version="1.0.0",
            language="en",
            region="Tamil Nadu, India",
        ),
        output_dir=tmp_path / "out",
    )
    db.commit()
    return result


@pytest.fixture
def coconut(db: Session) -> Species:
    """One species, recorded exactly as the GBIF importer would record it.

    Imported nomenclature is authoritative for the *name* and nothing more, so
    it is stored as machine-extracted -- the tests below rely on that
    distinction holding.
    """
    species = Species(
        scientific_name="Cocos nucifera",
        accepted_name="Cocos nucifera",
        accepted_name_normalised="cocos nucifera",
        authorship="L.",
        rank="species",
        kingdom="Plantae",
        family="Arecaceae",
        genus="Cocos",
        specific_epithet="nucifera",
        domains=["agriculture"],
        external_ids={"gbif": "2731492"},
        verification_status=VerificationStatus.MACHINE_EXTRACTED,
        extra={
            "import": {
                "authority": "GBIF",
                "dataset_title": "GBIF Backbone Taxonomy",
                "licence": "CC0 1.0",
                "attribution": "GBIF Secretariat",
                "imported_at": "2026-12-16T00:00:00+00:00",
            }
        },
    )
    db.add(species)
    db.flush()
    db.add_all(
        [
            SpeciesName(
                species_id=species.id,
                language_code="en",
                name="Coconut",
                is_preferred=True,
            ),
            SpeciesName(
                species_id=species.id,
                language_code="ta",
                name="தென்னை",
                transliteration="thennai",
            ),
        ]
    )
    db.commit()
    return species


class TestAvailability:
    """No mobile read may require a credential."""

    @pytest.mark.parametrize(
        "path",
        [
            "/health",
            "/version",
            "/languages",
            "/sync/status",
            "/search?q=coconut",
            "/search/status",
            "/species",
            "/crops",
            "/soil-types",
            "/nutrients",
            "/pests",
            "/diseases",
            "/sources",
        ],
    )
    def test_reads_need_no_authentication(self, client: TestClient, path: str) -> None:
        """An APK must never ship an administrative credential."""
        response = client.get(f"{MOBILE}{path}")
        assert response.status_code == 200, response.text

    def test_health_reveals_no_infrastructure(self, client: TestClient) -> None:
        body = client.get(f"{MOBILE}/health").json()
        assert body["status"] == "ok"
        serialised = repr(body).lower()
        for leak in ("supabase", "postgres", "password", "pooler", "bucket", "key"):
            assert leak not in serialised


class TestVersion:
    def test_reports_both_versions_the_app_checks(self, client: TestClient) -> None:
        body = client.get(f"{MOBILE}/version").json()
        assert body["mobile_api_version"] == MOBILE_API_VERSION
        assert body["package_schema_version"] == PACKAGE_SCHEMA_VERSION
        assert body["minimum_app_schema"]

    def test_capabilities_are_reported_honestly(self, client: TestClient) -> None:
        """A capability the server does not have must read as False.

        The app greys out features from this map. Claiming a capability here
        produces a button that fails when a farmer taps it.
        """
        caps = client.get(f"{MOBILE}/version").json()["capabilities"]
        assert caps["image_identification"] is False
        assert caps["cloud_ai_assistance"] is False  # no API key configured
        assert caps["offline_packages"] is True

    def test_published_version_count_is_real(
        self, client: TestClient, published
    ) -> None:
        assert client.get(f"{MOBILE}/version").json()["published_package_versions"] == 1


class TestLanguages:
    def test_tamil_is_offered_with_its_native_name(self, client: TestClient) -> None:
        languages = {
            lang["code"]: lang
            for lang in client.get(f"{MOBILE}/languages").json()["languages"]
        }
        assert languages["ta"]["native_name"] == "தமிழ்"
        assert len(languages) == len(SUPPORTED_LANGUAGES)

    def test_name_counts_are_real(self, client: TestClient, coconut: Species) -> None:
        languages = {
            lang["code"]: lang
            for lang in client.get(f"{MOBILE}/languages").json()["languages"]
        }
        assert languages["ta"]["vernacular_name_count"] == 1
        assert languages["en"]["vernacular_name_count"] == 1
        # Offered for the interface, but with nothing translated behind it.
        assert languages["bn"]["vernacular_name_count"] == 0


class TestSyncStatus:
    def test_a_fresh_install_is_offered_the_package(
        self, client: TestClient, published
    ) -> None:
        body = client.get(f"{MOBILE}/sync/status").json()
        assert [entry["package_key"] for entry in body["available"]] == ["coconut"]
        entry = body["available"][0]
        assert entry["version"] == "1.0.0"
        assert entry["checksum_sha256"]
        assert entry["byte_size"] > 0
        assert entry["download_url"] == "/api/v1/packages/coconut/download"

    def test_a_current_install_is_told_to_do_nothing(
        self, client: TestClient, published
    ) -> None:
        body = client.get(
            f"{MOBILE}/sync/status", params={"installed": "coconut:1.0.0"}
        ).json()
        assert body["up_to_date"] == ["coconut"]
        assert body["updates"] == []
        assert body["available"] == []

    def test_a_stale_install_is_offered_the_update(
        self, client: TestClient, published
    ) -> None:
        body = client.get(
            f"{MOBILE}/sync/status", params={"installed": "coconut:0.9.0"}
        ).json()
        assert len(body["updates"]) == 1
        assert body["updates"][0]["installed_version"] == "0.9.0"
        assert body["updates"][0]["version"] == "1.0.0"

    def test_a_package_the_server_forgot_is_reported(
        self, client: TestClient, published
    ) -> None:
        """So the app can offer to reclaim the storage instead of orphaning it."""
        body = client.get(
            f"{MOBILE}/sync/status", params={"installed": "coconut:1.0.0,ghost:3.0.0"}
        ).json()
        assert body["unknown_to_server"] == ["ghost"]

    def test_malformed_installed_values_are_ignored(
        self, client: TestClient, published
    ) -> None:
        """A corrupted preferences file must not take the sync endpoint down."""
        response = client.get(
            f"{MOBILE}/sync/status", params={"installed": ",,:,coconut,:1.0.0,"}
        )
        assert response.status_code == 200
        assert [e["package_key"] for e in response.json()["available"]] == ["coconut"]


class TestSearch:
    def test_approved_content_is_findable(
        self, client: TestClient, approved_content
    ) -> None:
        body = client.get(f"{MOBILE}/search", params={"q": "potassium"}).json()
        assert body["total"] >= 1

    def test_every_hit_carries_its_provenance(
        self, client: TestClient, approved_content
    ) -> None:
        """A recommendation without a source is not usable on a farm."""
        results = client.get(f"{MOBILE}/search", params={"q": "potassium"}).json()[
            "results"
        ]
        assert results
        for hit in results:
            assert "verification_status" in hit
            assert hit["provenance"]["source_name"]
            assert hit["provenance"]["source_url"]

    def test_a_species_is_findable_by_its_tamil_name(
        self, client: TestClient, coconut: Species
    ) -> None:
        body = client.get(
            f"{MOBILE}/search", params={"q": "தென்னை"}
        ).json()
        assert body["total"] >= 1

    def test_an_unknown_kind_is_rejected(self, client: TestClient) -> None:
        response = client.get(f"{MOBILE}/search", params={"q": "rice", "kind": "wheat"})
        assert response.status_code == 400

    def test_a_one_character_query_is_rejected(self, client: TestClient) -> None:
        """Guards the database from a scan triggered by a single keystroke."""
        assert client.get(f"{MOBILE}/search", params={"q": "r"}).status_code == 422

    def test_no_results_is_not_an_error(self, client: TestClient) -> None:
        response = client.get(f"{MOBILE}/search", params={"q": "zzzznotathing"})
        assert response.status_code == 200
        assert response.json()["total"] == 0


class TestSpecies:
    def test_the_catalogue_explains_itself_when_empty(self, client: TestClient) -> None:
        body = client.get(f"{MOBILE}/species").json()
        assert body["total"] == 0
        assert body["note"]

    def test_a_species_is_returned_with_its_names(
        self, client: TestClient, coconut: Species
    ) -> None:
        body = client.get(f"{MOBILE}/species").json()
        assert body["total"] == 1
        names = {n["language"]: n["name"] for n in body["items"][0]["names"]}
        assert names["en"] == "Coconut"

    def test_search_matches_a_vernacular_name(
        self, client: TestClient, coconut: Species
    ) -> None:
        body = client.get(f"{MOBILE}/species", params={"q": "coconut"}).json()
        assert body["total"] == 1

    def test_filtering_by_family(self, client: TestClient, coconut: Species) -> None:
        found = client.get(f"{MOBILE}/species", params={"family": "arecaceae"}).json()
        assert found["total"] == 1
        other = client.get(f"{MOBILE}/species", params={"family": "Poaceae"}).json()
        assert other["total"] == 0

    def test_detail_carries_classification_and_provenance(
        self, client: TestClient, coconut: Species
    ) -> None:
        body = client.get(f"{MOBILE}/species/{coconut.id}").json()
        assert body["classification"]["family"] == "Arecaceae"
        assert body["provenance"]["authority"] == "GBIF"
        assert body["provenance"]["licence"] == "CC0 1.0"
        assert body["external_ids"]["gbif"] == "2731492"

    def test_an_imported_species_is_not_reported_as_verified(
        self, client: TestClient, coconut: Species
    ) -> None:
        """Authoritative nomenclature is not the same as a reviewed record.

        GBIF settles what the organism is called. It says nothing about whether
        anyone has checked the agricultural content attached to it, and the app
        must not badge it as though it had.
        """
        body = client.get(f"{MOBILE}/species/{coconut.id}").json()
        assert body["verification_status"] == "machine_extracted"
        assert body["is_verified"] is False

    def test_an_unknown_species_is_a_404(self, client: TestClient) -> None:
        response = client.get(f"{MOBILE}/species/00000000-0000-0000-0000-000000000000")
        assert response.status_code == 404

    def test_a_malformed_id_is_a_422(self, client: TestClient) -> None:
        assert client.get(f"{MOBILE}/species/not-a-uuid").status_code == 422


class TestReferenceData:
    @pytest.mark.parametrize(
        "path", ["/crops", "/soil-types", "/nutrients", "/pests", "/diseases"]
    )
    def test_an_empty_table_states_why(self, client: TestClient, path: str) -> None:
        """An unexplained blank screen reads as a broken app."""
        body = client.get(f"{MOBILE}{path}").json()
        assert body["total"] == 0
        assert body["items"] == []
        assert "approved" in body["note"]

    def test_pagination_is_bounded(self, client: TestClient) -> None:
        """A phone must not be able to ask for the whole table at once."""
        assert client.get(f"{MOBILE}/crops", params={"limit": 500}).status_code == 422

    def test_an_unknown_crop_is_a_404(self, client: TestClient) -> None:
        response = client.get(f"{MOBILE}/crops/00000000-0000-0000-0000-000000000000")
        assert response.status_code == 404


class TestSources:
    def test_only_contributing_sources_are_credited(
        self, client: TestClient, tnau_source: KnowledgeSource
    ) -> None:
        """A merely-audited source must not appear as a content contributor.

        TNAU holds discovery-only permission and has supplied no content.
        Listing it on an attribution screen would imply a relationship that does
        not exist.
        """
        body = client.get(f"{MOBILE}/sources").json()
        assert body["count"] == 0
        assert body["sources"] == []

    def test_a_contributing_source_is_listed_with_its_attribution(
        self, client: TestClient, approved_content: KnowledgeSource
    ) -> None:
        body = client.get(f"{MOBILE}/sources").json()
        assert body["count"] == 1
        entry = body["sources"][0]
        assert entry["licence"] == "CC BY 4.0 (synthetic test fixture)"
        assert entry["attribution"] == "Example Institute"
