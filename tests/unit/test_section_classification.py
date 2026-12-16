"""Regression tests for deterministic URL section classification.

Two discovery audits of the same site previously disagreed about where
``/contact.html`` belonged. These tests pin the determinism contract described
in app.collectors.sections.
"""
from __future__ import annotations

import itertools
import random

import pytest

from app.collectors.sections import (
    FALLBACK_CATEGORY,
    SECTION_RULE_VERSION,
    SECTION_RULES,
    classify_path,
    rule_table,
    segment_tokens,
)
from app.collectors.urls import classify_section, normalise_url

BASE = "https://agritech.tnau.ac.in"


def _classify(path: str) -> tuple[str | None, str | None, str | None]:
    return classify_section(normalise_url(f"{BASE}{path}"))


class TestRequiredSections:
    """The sections the specification calls out by name."""

    @pytest.mark.parametrize(
        ("path", "section", "category"),
        [
            # contact.html -- the original misclassification. "contact"
            # contains "ta", which must never select the Tamil section.
            ("/contact.html", "contact", FALLBACK_CATEGORY),
            ("/contact_us/index.html", "contact", FALLBACK_CATEGORY),
            ("/ta/contact.html", "ta", "agriculture"),
            # Tamil sections
            ("/ta/paddy.html", "ta", "agriculture"),
            ("/tamil/nel.html", "ta", "agriculture"),
            ("/ta/", "ta", "agriculture"),
            # agriculture
            ("/agriculture/agri_index.html", "agriculture", "agriculture"),
            ("/agriculture/soil_science.html", "agriculture", "agriculture"),
            ("/agri/crops.html", "agriculture", "agriculture"),
            # horticulture
            ("/horticulture/horti_index.html", "horticulture", "horticulture"),
            ("/horticulture/banana.html", "horticulture", "horticulture"),
            ("/horti/mango.html", "horticulture", "horticulture"),
            # fisheries
            ("/fishery/fish_index.html", "fishery", "fisheries"),
            ("/fisheries/carp.html", "fishery", "fisheries"),
            ("/aquaculture/ponds.html", "fishery", "fisheries"),
            # livestock
            ("/livestock/breeds.html", "livestock", "livestock"),
            ("/animal_husbandry/animhus_index.html", "animal_husbandry", "livestock"),
            ("/cattle/feeding.html", "livestock", "livestock"),
            ("/poultry/layers.html", "poultry", "livestock"),
        ],
    )
    def test_section_and_category(
        self, path: str, section: str, category: str
    ) -> None:
        got_section, label, got_category = _classify(path)
        assert got_section == section, f"{path} -> {got_section!r}"
        assert got_category == category, f"{path} -> {got_category!r}"
        assert label, "every classification carries a human label"


class TestDeterminism:
    def test_identical_paths_always_classify_identically(self) -> None:
        """The same URL gives the same answer every time it is asked."""
        paths = [
            "/contact.html",
            "/ta/paddy.html",
            "/agriculture/agri_index.html",
            "/horticulture/horti_index.html",
            "/fishery/fish_index.html",
            "/animal_husbandry/animhus_index.html",
            "/spl_tech_forestry/spl_technology_tree.html",
            "/about_us/abt_us.html",
            "/tnau_publish.html",
            "/pdf/AGRICULTURE.pdf",
        ]
        first = {path: _classify(path) for path in paths}
        for _ in range(25):
            for path in random.sample(paths, len(paths)):
                assert _classify(path) == first[path]

    def test_result_does_not_depend_on_discovery_order(self) -> None:
        """Classification is a pure function of the path.

        Permuting the order URLs are handed to the classifier -- the thing that
        differed between the two real audits -- cannot change any answer.
        """
        paths = ["/contact.html", "/ta/index.html", "/agriculture/", "/fishery/"]
        reference = {path: classify_path(path) for path in paths}
        for order in itertools.permutations(paths):
            assert {path: classify_path(path) for path in order} == reference

    def test_classification_is_stateless_across_calls(self) -> None:
        """No call leaves state that could bias the next one."""
        assert classify_path("/ta/x.html")[0] == "ta"
        assert classify_path("/contact.html")[0] == "contact"
        assert classify_path("/ta/x.html")[0] == "ta"


class TestNoAccidentalSubstringMatches:
    @pytest.mark.parametrize(
        "path",
        [
            "/contact.html",
            "/contacts/list.html",
            "/metadata/index.html",
            "/statistics.html",
            "/tamilnadu_data/table.html",
        ],
    )
    def test_short_keys_never_match_inside_a_word(self, path: str) -> None:
        """"ta" must only match a whole segment or a whole token."""
        section, _, _ = classify_path(path)
        assert section != "ta", f"{path} wrongly classified as Tamil content"

    def test_agriculture_does_not_swallow_agricultural_engineering(self) -> None:
        section, _, category = _classify(
            "/agricultural_engineering/agriengg_index.html"
        )
        assert section == "agricultural_engineering"
        assert category == "machinery"

    def test_agriculture_does_not_swallow_agricultural_marketing(self) -> None:
        section, _, _ = _classify("/agricultural_marketing/agrimark_index.html")
        assert section == "agricultural_marketing"

    def test_token_match_requires_a_whole_token(self) -> None:
        assert segment_tokens("spl_tech_forestry") == ["spl", "tech", "forestry"]
        assert segment_tokens("contact") == ["contact"]
        # "ta" is not a token of "contact", so no rule can select it.
        assert "ta" not in segment_tokens("contact")


class TestRulePriority:
    def test_the_top_level_segment_decides_the_section(self) -> None:
        """A nested match does not outrank the directory the URL lives in."""
        section, _, _ = classify_path("/agriculture/crop_protection/rice.html")
        assert section == "agriculture"

    def test_more_specific_rule_wins_within_one_segment(self) -> None:
        # "seed_certification" (priority 10) beats nothing else here, but the
        # compound rule must be reachable even though "seeds" is shorter.
        section, _, category = classify_path("/seed_certification/standards.html")
        assert section == "seed_certification"
        assert category == "agriculture"

    def test_every_alias_is_unique(self) -> None:
        """A duplicated alias would make the winner depend on table order."""
        aliases = [alias for rule in SECTION_RULES for alias in rule.aliases]
        duplicates = {a for a in aliases if aliases.count(a) > 1}
        assert duplicates == set(), f"duplicate aliases: {sorted(duplicates)}"


class TestFallback:
    def test_unmatched_path_uses_the_documented_fallback(self) -> None:
        section, label, category = classify_path("/tnau_publish/list.html")
        assert section == "tnau_publish"
        assert label == "Tnau_Publish"
        assert category == FALLBACK_CATEGORY

    def test_site_root_is_labelled(self) -> None:
        section, label, category = classify_path("/")
        assert section is None
        assert label == "Site Root"
        assert category == FALLBACK_CATEGORY

    def test_fallback_category_is_a_real_category(self) -> None:
        from app.database.models.enums import KnowledgeCategory

        assert KnowledgeCategory(FALLBACK_CATEGORY) is KnowledgeCategory.OTHER


class TestRuleVersion:
    def test_version_is_reported(self) -> None:
        assert SECTION_RULE_VERSION
        assert all(
            set(entry) == {"priority", "section", "label", "inferred_category", "aliases"}
            for entry in rule_table()
        )

    def test_every_rule_category_is_a_known_category(self) -> None:
        from app.database.models.enums import KnowledgeCategory

        for rule in SECTION_RULES:
            KnowledgeCategory(rule.category)  # raises if unknown
