"""API integration: species catalogue, licence reference and import provenance.

The GBIF importer itself is covered by tests/taxonomy/test_species_import.py.
These tests cover the administrative surface: that the catalogue can be
searched and filtered, that licence terms are surfaced BEFORE an import is
run, that an unverified family is refused rather than guessed, and that an
upstream outage is reported rather than silently producing a partial import.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import Species, SpeciesName, TaxonomicSynonym, VerificationStatus


@pytest.fixture
def catalogue(db: Session) -> list[Species]:
    """A small, realistic catalogue: two cereals and one pest."""
    rows = [
        Species(
            scientific_name="Oryza sativa L.",
            accepted_name="Oryza sativa",
            accepted_name_normalised="oryza sativa",
            authorship="L.",
            rank="species",
            kingdom="Plantae",
            family="Poaceae",
            genus="Oryza",
            specific_epithet="sativa",
            domains=["crop", "cereal"],
            external_ids={"gbif": "2703465"},
            verification_status=VerificationStatus.MACHINE_EXTRACTED,
        ),
        Species(
            scientific_name="Eleusine coracana (L.) Gaertn.",
            accepted_name="Eleusine coracana",
            accepted_name_normalised="eleusine coracana",
            rank="species",
            kingdom="Plantae",
            family="Poaceae",
            genus="Eleusine",
            domains=["crop", "millet"],
            verification_status=VerificationStatus.EXPERT_VERIFIED,
        ),
        Species(
            scientific_name="Spodoptera frugiperda (J.E. Smith)",
            accepted_name="Spodoptera frugiperda",
            accepted_name_normalised="spodoptera frugiperda",
            rank="species",
            kingdom="Animalia",
            family="Noctuidae",
            genus="Spodoptera",
            domains=["pest"],
            verification_status=VerificationStatus.MACHINE_EXTRACTED,
        ),
    ]
    db.add_all(rows)
    db.flush()
    db.add_all(
        [
            SpeciesName(
                species_id=rows[0].id,
                language_code="ta",
                name="நெல்",
                transliteration="nel",
                name_type="common",
                is_preferred=True,
            ),
            SpeciesName(
                species_id=rows[0].id,
                language_code="en",
                name="Rice",
                name_type="common",
            ),
            SpeciesName(
                species_id=rows[1].id,
                language_code="en",
                name="Finger millet",
                name_type="common",
            ),
        ]
    )
    db.add(
        TaxonomicSynonym(
            species_id=rows[0].id,
            synonym_name="Oryza communissima Lour.",
            synonym_name_normalised="oryza communissima",
            synonym_type="heterotypic",
            authority="gbif",
        )
    )
    db.commit()
    return rows


class TestCatalogueListing:
    def test_lists_species_with_real_counts(
        self, client: TestClient, admin_headers: dict, catalogue: list[Species]
    ) -> None:
        body = client.get("/api/v1/taxonomy/species", headers=admin_headers).json()
        assert body["total"] == 3
        rice = next(i for i in body["items"] if i["genus"] == "Oryza")
        assert rice["name_count"] == 2
        assert rice["synonym_count"] == 1
        assert rice["external_ids"]["gbif"] == "2703465"

    def test_empty_catalogue_reports_zero(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        body = client.get("/api/v1/taxonomy/species", headers=admin_headers).json()
        assert body["total"] == 0
        assert body["items"] == []

    @pytest.mark.parametrize(
        ("query", "expected_genus"),
        [
            ("Oryza", "Oryza"),
            ("oryza sativa", "Oryza"),
            ("Rice", "Oryza"),              # English vernacular
            ("நெல்", "Oryza"),               # Tamil vernacular
            ("Oryza communissima", "Oryza"),  # synonym
            ("Finger millet", "Eleusine"),
        ],
    )
    def test_search_matches_scientific_vernacular_and_synonym(
        self,
        client: TestClient,
        admin_headers: dict,
        catalogue: list[Species],
        query: str,
        expected_genus: str,
    ) -> None:
        body = client.get(
            "/api/v1/taxonomy/species", params={"search": query}, headers=admin_headers
        ).json()
        assert body["items"], f"no match for {query!r}"
        assert any(i["genus"] == expected_genus for i in body["items"])

    def test_search_miss_returns_empty_not_everything(
        self, client: TestClient, admin_headers: dict, catalogue: list[Species]
    ) -> None:
        body = client.get(
            "/api/v1/taxonomy/species",
            params={"search": "zzzz-no-such-taxon"},
            headers=admin_headers,
        ).json()
        assert body["items"] == []

    @pytest.mark.parametrize(
        ("param", "value", "expected"),
        [
            ("family", "Poaceae", 2),
            ("genus", "Oryza", 1),
            ("kingdom", "Animalia", 1),
            ("rank", "species", 3),
        ],
    )
    def test_filters(
        self,
        client: TestClient,
        admin_headers: dict,
        catalogue: list[Species],
        param: str,
        value: str,
        expected: int,
    ) -> None:
        body = client.get(
            "/api/v1/taxonomy/species", params={param: value}, headers=admin_headers
        ).json()
        assert body["total"] == expected

    def test_domain_filter(
        self, client: TestClient, admin_headers: dict, catalogue: list[Species]
    ) -> None:
        pests = client.get(
            "/api/v1/taxonomy/species", params={"domain": "pest"}, headers=admin_headers
        ).json()
        assert [i["genus"] for i in pests["items"]] == ["Spodoptera"]

    def test_verification_status_filter_separates_verified_from_imported(
        self, client: TestClient, admin_headers: dict, catalogue: list[Species]
    ) -> None:
        verified = client.get(
            "/api/v1/taxonomy/species",
            params={"verification_status": "expert_verified"},
            headers=admin_headers,
        ).json()
        assert verified["total"] == 1
        assert verified["items"][0]["genus"] == "Eleusine"


class TestSpeciesDetail:
    def test_detail_includes_names_and_synonyms(
        self, client: TestClient, admin_headers: dict, catalogue: list[Species]
    ) -> None:
        body = client.get(
            f"/api/v1/taxonomy/species/{catalogue[0].id}", headers=admin_headers
        ).json()
        languages = {n["language_code"] for n in body["names"]}
        assert {"ta", "en"} <= languages
        tamil = next(n for n in body["names"] if n["language_code"] == "ta")
        assert tamil["transliteration"] == "nel"
        assert tamil["is_preferred"] is True
        assert body["synonyms"][0]["synonym_name"] == "Oryza communissima Lour."

    def test_unknown_species_is_404(self, client: TestClient, admin_headers: dict) -> None:
        response = client.get(
            f"/api/v1/taxonomy/species/{uuid.uuid4()}", headers=admin_headers
        )
        assert response.status_code == 404


class TestStatistics:
    def test_statistics_are_counted_not_estimated(
        self, client: TestClient, admin_headers: dict, catalogue: list[Species]
    ) -> None:
        body = client.get("/api/v1/taxonomy/statistics", headers=admin_headers).json()
        assert body["species_total"] == 3
        assert body["by_kingdom"]["Plantae"] == 2
        assert body["by_kingdom"]["Animalia"] == 1
        assert body["by_family"]["Poaceae"] == 2
        assert body["vernacular_names_total"] == 3
        assert body["vernacular_names_by_language"]["ta"] == 1
        assert body["synonyms_total"] == 1

    def test_statistics_on_empty_catalogue(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        body = client.get("/api/v1/taxonomy/statistics", headers=admin_headers).json()
        assert body["species_total"] == 0
        assert body["imports"] == []


class TestLicenceReference:
    def test_dataset_licence_is_surfaced_before_import(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        body = client.get("/api/v1/taxonomy/sources", headers=admin_headers).json()
        assert body["authority"] == "gbif"
        assert "CC0" in body["licence"]
        assert body["licence_url"].startswith("http")
        assert body["attribution"]
        assert body["doi"]

    def test_only_verified_families_are_offered(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        body = client.get("/api/v1/taxonomy/sources", headers=admin_headers).json()
        assert body["verified_families"], "the verified family table must be listed"
        assert all(isinstance(v, int) for v in body["verified_families"].values())
        assert body["groups"]
        assert "guessed key" in body["note"]


class TestImportGuards:
    def test_unverified_family_is_refused_without_calling_gbif(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        response = client.post(
            "/api/v1/taxonomy/imports",
            json={"families": ["Notarealfamilyaceae"], "max_species": 5},
            headers=admin_headers,
        )
        assert response.status_code == 422
        assert "verified GBIF key" in response.json()["detail"]

    def test_unknown_group_is_refused(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        response = client.post(
            "/api/v1/taxonomy/imports",
            json={"groups": ["not-a-group"], "max_species": 5},
            headers=admin_headers,
        )
        assert response.status_code == 422
        assert "Unknown taxa group" in response.json()["detail"]

    def test_max_species_is_bounded(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        response = client.post(
            "/api/v1/taxonomy/imports",
            json={"max_species": 10_000_000},
            headers=admin_headers,
        )
        assert response.status_code == 422

    def test_upstream_failure_is_reported_as_502(
        self, client: TestClient, admin_headers: dict, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A GBIF outage must not look like a successful empty import."""
        from app.api.v1 import taxonomy as taxonomy_router
        from app.taxonomy.gbif import GbifError

        def _boom(*args, **kwargs):
            raise GbifError("backbone dataset unavailable")

        monkeypatch.setattr(taxonomy_router, "import_species", _boom)
        response = client.post(
            "/api/v1/taxonomy/imports",
            json={"families": ["Poaceae"], "max_species": 1},
            headers=admin_headers,
        )
        assert response.status_code == 502
        assert "GBIF request failed" in response.json()["detail"]

    def test_import_history_is_listed(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        body = client.get("/api/v1/taxonomy/imports", headers=admin_headers).json()
        assert isinstance(body, list)


class TestAccessControl:
    def test_viewer_may_read_the_catalogue(
        self, client: TestClient, viewer_headers: dict, catalogue: list[Species]
    ) -> None:
        assert (
            client.get("/api/v1/taxonomy/species", headers=viewer_headers).status_code == 200
        )
        assert (
            client.get("/api/v1/taxonomy/statistics", headers=viewer_headers).status_code
            == 200
        )

    def test_viewer_cannot_start_an_import(
        self, client: TestClient, viewer_headers: dict
    ) -> None:
        response = client.post(
            "/api/v1/taxonomy/imports",
            json={"families": ["Poaceae"], "max_species": 1},
            headers=viewer_headers,
        )
        assert response.status_code == 403

    def test_unauthenticated_access_is_refused(self, client: TestClient) -> None:
        assert client.get("/api/v1/taxonomy/species").status_code == 401
        assert client.get("/api/v1/taxonomy/statistics").status_code == 401
        assert client.post("/api/v1/taxonomy/imports", json={}).status_code == 401
