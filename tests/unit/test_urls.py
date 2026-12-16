"""URL normalisation, domain reasoning, scope and section classification."""
from __future__ import annotations

import pytest

from app.collectors.urls import (
    InvalidUrlError,
    classify_section,
    in_scope,
    is_same_site,
    normalise_url,
    registrable_domain,
)


class TestNormalisation:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("https://AgriTech.TNAU.ac.in/", "https://agritech.tnau.ac.in/"),
            ("https://agritech.tnau.ac.in:443/crop", "https://agritech.tnau.ac.in/crop"),
            ("http://agritech.tnau.ac.in:80/crop", "http://agritech.tnau.ac.in/crop"),
            ("https://agritech.tnau.ac.in/a#section", "https://agritech.tnau.ac.in/a"),
            ("https://agritech.tnau.ac.in//a///b", "https://agritech.tnau.ac.in/a/b"),
            (
                "https://agritech.tnau.ac.in/crops/index.html",
                "https://agritech.tnau.ac.in/crops/",
            ),
            ("https://agritech.tnau.ac.in/x?b=2&a=1", "https://agritech.tnau.ac.in/x?a=1&b=2"),
            (
                "https://agritech.tnau.ac.in/x?utm_source=mail&id=7",
                "https://agritech.tnau.ac.in/x?id=7",
            ),
            ("https://agritech.tnau.ac.in", "https://agritech.tnau.ac.in/"),
            ("  https://agritech.tnau.ac.in/a  ", "https://agritech.tnau.ac.in/a"),
            ("https://agritech.tnau.ac.in./a", "https://agritech.tnau.ac.in/a"),
        ],
    )
    def test_canonical_forms(self, raw: str, expected: str) -> None:
        assert normalise_url(raw).canonical == expected

    def test_equivalent_urls_share_a_hash(self) -> None:
        # Content-hash deduplication depends on this property.
        a = normalise_url("https://agritech.tnau.ac.in/crops/index.html?utm_medium=x")
        b = normalise_url("https://AGRITECH.tnau.ac.in:443//crops/")
        assert a.canonical == b.canonical
        assert a.sha256 == b.sha256

    def test_relative_resolution(self) -> None:
        result = normalise_url(
            "../soils/ph.html", base="https://agritech.tnau.ac.in/agriculture/crops/"
        )
        assert result.canonical == "https://agritech.tnau.ac.in/agriculture/soils/ph.html"

    @pytest.mark.parametrize(
        "raw",
        [
            "ftp://agritech.tnau.ac.in/x",
            "javascript:alert(1)",
            "file:///etc/passwd",
            "mailto:a@b.com",
            "https:///nohost",
            "",
            "   ",
            "https://user:pass@agritech.tnau.ac.in/",
            "https://agritech.tnau.ac.in/\r\nX-Injected: 1",
        ],
    )
    def test_rejected_urls(self, raw: str) -> None:
        with pytest.raises(InvalidUrlError):
            normalise_url(raw)

    def test_path_depth_and_extension(self) -> None:
        result = normalise_url("https://agritech.tnau.ac.in/agriculture/crops/paddy.pdf")
        assert result.path_depth == 3
        assert result.extension == "pdf"


class TestDomains:
    @pytest.mark.parametrize(
        ("host", "expected"),
        [
            ("agritech.tnau.ac.in", "tnau.ac.in"),
            ("tnau.ac.in", "tnau.ac.in"),
            ("www.icar.gov.in", "icar.gov.in"),
            ("example.com", "example.com"),
            ("a.b.example.com", "example.com"),
            ("sub.deep.tnau.ac.in", "tnau.ac.in"),
        ],
    )
    def test_registrable_domain(self, host: str, expected: str) -> None:
        assert registrable_domain(host) == expected

    def test_same_site(self) -> None:
        assert is_same_site("agritech.tnau.ac.in", "tnau.ac.in")
        assert is_same_site("tnau.ac.in", "tnau.ac.in")
        assert not is_same_site("tnau.ac.in.evil.com", "tnau.ac.in")
        assert not is_same_site("nottnau.ac.in", "tnau.ac.in")


class TestScope:
    def test_single_page_scope(self) -> None:
        seed = "/agriculture/crops/paddy.html"
        assert in_scope(
            normalise_url(f"https://agritech.tnau.ac.in{seed}"),
            registered_domain="tnau.ac.in",
            scope="single_page",
            seed_path=seed,
        )
        assert not in_scope(
            normalise_url("https://agritech.tnau.ac.in/agriculture/crops/wheat.html"),
            registered_domain="tnau.ac.in",
            scope="single_page",
            seed_path=seed,
        )

    def test_selected_section_scope(self) -> None:
        assert in_scope(
            normalise_url("https://agritech.tnau.ac.in/horticulture/banana.html"),
            registered_domain="tnau.ac.in",
            scope="selected_section",
            seed_path="/",
            scope_paths=["/horticulture"],
        )
        assert not in_scope(
            normalise_url("https://agritech.tnau.ac.in/fishery/carp.html"),
            registered_domain="tnau.ac.in",
            scope="selected_section",
            seed_path="/",
            scope_paths=["/horticulture"],
        )

    def test_domain_discovery_excludes_other_domains(self) -> None:
        assert in_scope(
            normalise_url("https://agritech.tnau.ac.in/anything"),
            registered_domain="tnau.ac.in",
            scope="domain_discovery",
            seed_path="/",
        )
        assert not in_scope(
            normalise_url("https://icar.gov.in/anything"),
            registered_domain="tnau.ac.in",
            scope="domain_discovery",
            seed_path="/",
        )


class TestSectionClassification:
    @pytest.mark.parametrize(
        ("path", "expected_section", "expected_category"),
        [
            ("/horticulture/banana.html", "horticulture", "horticulture"),
            ("/agriculture/soil_science.html", "agriculture", "agriculture"),
            ("/fishery/culture.html", "fishery", "fisheries"),
            ("/forestry/teak.html", "forestry", "forestry"),
            ("/animal_husbandry/cattle.html", "animal_husbandry", "livestock"),
            ("/org_farm/compost.html", "org_farm", "organic_farming"),
        ],
    )
    def test_classification(
        self, path: str, expected_section: str, expected_category: str
    ) -> None:
        section, label, category = classify_section(
            normalise_url(f"https://agritech.tnau.ac.in{path}")
        )
        assert section == expected_section
        assert category == expected_category
        assert label

    @pytest.mark.parametrize(
        "path",
        [
            "/contact.html",          # contains "ta" -- must not be Tamil
            "/about_us/abt_us.html",  # contains "us"
            "/tnau_publish/list.html",
        ],
    )
    def test_short_keys_do_not_match_as_substrings(self, path: str) -> None:
        # Regression: a real TNAU audit classified /contact.html under the
        # Tamil section because "contact" contains "ta".
        section, _, category = classify_section(
            normalise_url(f"https://agritech.tnau.ac.in{path}")
        )
        assert section != "ta"
        assert category != "agriculture" or section != "ta"

    def test_tamil_section_still_matches_its_own_path(self) -> None:
        section, label, _ = classify_section(
            normalise_url("https://agritech.tnau.ac.in/ta/paddy.html")
        )
        assert section == "ta"
        assert label == "Tamil Content"

    def test_root_is_labelled(self) -> None:
        section, label, _ = classify_section(normalise_url("https://agritech.tnau.ac.in/"))
        assert section is None
        assert label == "Site Root"
