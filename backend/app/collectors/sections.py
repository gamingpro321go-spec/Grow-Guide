"""Deterministic URL section classification.

A section is a navigational label for a discovered URL on an institutional
agricultural portal. It is a *reviewer aid derived from the URL path only*,
never a factual assertion about page content.

Determinism contract
--------------------
``classify_section`` is a pure function of the URL path. Two audits of the
same URL under the same ``SECTION_RULE_VERSION`` always return the same
triple, regardless of the order in which links were discovered, the order of
the rule table, or anything else about the surrounding crawl.

How a path is matched
---------------------
1. The path is split into segments. Each segment is lower-cased and its file
   extension dropped, giving a *stem*.
2. The stem is split on ``_``, ``-`` and ``.`` into *tokens*.
3. A rule matches a segment when one of its aliases equals the whole stem or
   equals one of its tokens. Matching is always on a WHOLE stem or a WHOLE
   token -- never on a bare substring. A bare substring match is what made an
   earlier version classify ``/contact.html`` as the Tamil section, because
   "contact" contains "ta".
4. Every (segment, rule) match in the path is collected, then the winner is
   the minimum of the ordering key ``(segment_index, rule.priority,
   rule_index)``:

   * ``segment_index`` first -- on these portals the section is the top-level
     directory, so ``/agriculture/crop_protection/x.html`` is Agriculture
     content filed under the Agriculture section.
   * ``rule.priority`` next -- when one segment matches several rules, the
     more specific rule wins (lower number = more specific).
   * ``rule_index`` last -- a total order, so the result can never depend on
     dictionary or set iteration order.

Documented fallback
-------------------
A path whose segments match no rule falls back to:

* ``section``  -- the first segment's stem, used verbatim as the slug;
* ``label``    -- that stem in title case;
* ``category`` -- :data:`FALLBACK_CATEGORY` (``"other"``).

A path with no segments at all (the site root) is reported as
``(None, "Site Root", FALLBACK_CATEGORY)``.

``FALLBACK_CATEGORY`` is deliberately a real value rather than ``None``: an
unclassified URL is "some other kind of agricultural content", which a
reviewer can filter on, not an absence of information.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Bump when the rule table or the matching algorithm changes. Stored on every
# URL observation and in every discovery report so an older classification can
# always be explained by the rules that produced it.
SECTION_RULE_VERSION = "1.0.0"

# The category assigned when no rule matches. A member of KnowledgeCategory.
FALLBACK_CATEGORY = "other"

ROOT_LABEL = "Site Root"

_TOKEN_SPLIT = re.compile(r"[_\-.]+")


@dataclass(frozen=True)
class SectionRule:
    """One classification rule.

    Attributes:
        priority: Lower is more specific and wins ties within a segment.
        section: Canonical section slug. Several aliases may map to one slug,
            which is how ``/org_farm/`` and ``/organic_farming/`` are reported
            as the same section.
        label: Human-facing label shown in the dashboard.
        category: Inferred :class:`KnowledgeCategory` value.
        aliases: Stems or tokens that select this rule. Matched whole, never
            as substrings.
    """

    priority: int
    section: str
    label: str
    category: str
    aliases: tuple[str, ...]


# Priority bands:
#   10  compound, unambiguous sections ("crop_protection", "seed_certification")
#   20  single-topic domain sections ("horticulture", "fishery")
#   30  language sections
#   40  institutional / informational pages
#
# Slugs match the sections already present in the discovery inventory so that
# this rewrite does not silently rename a reviewer's existing section filters.
SECTION_RULES: tuple[SectionRule, ...] = (
    # --- 10: compound sections -------------------------------------------
    SectionRule(
        10,
        "crop_protection",
        "Crop Protection",
        "plant_health",
        ("crop_protection", "cropprotection", "crop_prot", "cropprot"),
    ),
    SectionRule(
        10,
        "crop_improvement",
        "Crop Improvement",
        "agriculture",
        ("crop_improvement", "cropimprovement", "crop_imprv", "cropimprv"),
    ),
    SectionRule(
        10,
        "seed_certification",
        "Seed Certification",
        "agriculture",
        ("seed_certification", "seedcertification", "seedtech", "seed_tech"),
    ),
    SectionRule(
        10,
        "agricultural_engineering",
        "Agricultural Engineering",
        "machinery",
        (
            "agricultural_engineering",
            "agriculturalengineering",
            "agri_engineering",
            "agriengineering",
            "agriengg",
        ),
    ),
    SectionRule(
        10,
        "agricultural_marketing",
        "Agricultural Marketing",
        "agriculture",
        ("agricultural_marketing", "agriculturalmarketing", "agrimark", "agri_marketing"),
    ),
    SectionRule(
        10,
        "animal_husbandry",
        "Animal Husbandry",
        "livestock",
        ("animal_husbandry", "animalhusbandry", "animhus", "anim_hus"),
    ),
    SectionRule(
        10,
        "org_farm",
        "Organic Farming",
        "organic_farming",
        ("org_farm", "orgfarm", "organic_farming", "organicfarming", "organic"),
    ),
    SectionRule(
        10,
        "expert_system",
        "Expert Systems",
        "agriculture",
        ("expert_system", "expertsystem", "expert_systems"),
    ),
    SectionRule(
        10,
        "postharvest",
        "Post-Harvest",
        "agriculture",
        ("postharvest", "post_harvest", "postharvesting"),
    ),
    # --- 20: domain sections ---------------------------------------------
    SectionRule(
        20, "horticulture", "Horticulture", "horticulture", ("horticulture", "horti")
    ),
    SectionRule(20, "agriculture", "Agriculture", "agriculture", ("agriculture", "agri")),
    SectionRule(
        20, "fishery", "Fisheries", "fisheries", ("fishery", "fisheries", "fish", "aquaculture")
    ),
    SectionRule(
        20, "forestry", "Forestry", "forestry", ("forestry", "forest", "agroforestry")
    ),
    SectionRule(20, "livestock", "Livestock", "livestock", ("livestock", "cattle", "dairy")),
    SectionRule(20, "poultry", "Poultry", "livestock", ("poultry",)),
    SectionRule(20, "veterinary", "Veterinary", "veterinary", ("veterinary", "vet")),
    SectionRule(20, "sericulture", "Sericulture", "agriculture", ("sericulture", "seri")),
    SectionRule(
        20, "soil", "Soil Science", "soil_science", ("soil", "soils", "soil_science")
    ),
    SectionRule(
        20,
        "nutrient",
        "Plant Nutrition",
        "plant_nutrition",
        ("nutrient", "nutrients", "manures", "manure", "fertilizer", "fertiliser"),
    ),
    SectionRule(20, "pests", "Pests", "plant_health", ("pest", "pests")),
    SectionRule(20, "diseases", "Diseases", "plant_health", ("disease", "diseases")),
    SectionRule(
        20,
        "medicinal",
        "Medicinal Plants",
        "medicinal_plants",
        ("medicinal", "medplants", "medicinal_plants"),
    ),
    SectionRule(
        20, "irrigation", "Irrigation", "agriculture", ("irrigation", "irrigated")
    ),
    SectionRule(20, "research", "Research", "research", ("research",)),
    # --- 30: language sections -------------------------------------------
    SectionRule(30, "ta", "Tamil Content", "agriculture", ("ta", "tamil")),
    # --- 40: institutional pages -----------------------------------------
    SectionRule(
        40, "about_us", "About Us", FALLBACK_CATEGORY, ("about_us", "aboutus", "about", "abt_us")
    ),
    SectionRule(
        40, "contact", "Contact", FALLBACK_CATEGORY, ("contact", "contact_us", "contactus")
    ),
)

# alias -> (rule_index, rule). Built once; a duplicate alias is a programming
# error because it would make the winner depend on table order.
_ALIAS_INDEX: dict[str, tuple[int, SectionRule]] = {}
for _index, _rule in enumerate(SECTION_RULES):
    for _alias in _rule.aliases:
        if _alias in _ALIAS_INDEX:  # pragma: no cover - guarded by a unit test
            raise RuntimeError(
                f"Duplicate section alias {_alias!r} in SECTION_RULES: "
                f"{_ALIAS_INDEX[_alias][1].section} and {_rule.section}"
            )
        _ALIAS_INDEX[_alias] = (_index, _rule)


def path_segments(path: str) -> list[str]:
    """Lower-cased, non-empty path segments."""
    return [segment.lower() for segment in path.split("/") if segment]


def segment_stem(segment: str) -> str:
    """A segment with any file extension removed."""
    return segment.rsplit(".", 1)[0] if "." in segment else segment


def segment_tokens(stem: str) -> list[str]:
    """Whole tokens of a stem, split on ``_``, ``-`` and ``.``."""
    return [token for token in _TOKEN_SPLIT.split(stem) if token]


def classify_path(path: str) -> tuple[str | None, str, str]:
    """Classify a URL path into ``(section slug, label, category)``.

    Pure and order-independent; see the module docstring for the full
    determinism contract.
    """
    segments = path_segments(path)
    if not segments:
        return None, ROOT_LABEL, FALLBACK_CATEGORY

    best_key: tuple[int, int, int] | None = None
    best_rule: SectionRule | None = None

    for segment_index, segment in enumerate(segments):
        stem = segment_stem(segment)
        # The stem itself is considered first, then each whole token. Both are
        # exact lookups, so no short alias can match inside a longer word.
        for candidate in (stem, *segment_tokens(stem)):
            found = _ALIAS_INDEX.get(candidate)
            if found is None:
                continue
            rule_index, rule = found
            key = (segment_index, rule.priority, rule_index)
            if best_key is None or key < best_key:
                best_key = key
                best_rule = rule

    if best_rule is not None:
        return best_rule.section, best_rule.label, best_rule.category

    fallback = segment_stem(segments[0])
    return fallback, fallback.title(), FALLBACK_CATEGORY


def classify_section(url) -> tuple[str | None, str | None, str | None]:
    """Classify a :class:`~app.collectors.urls.NormalisedUrl`.

    Thin adapter kept for the collector's call sites; the real logic is
    :func:`classify_path`.
    """
    return classify_path(url.path)


def rule_table() -> list[dict]:
    """The active rule table, for the API reference endpoint and for tests."""
    return [
        {
            "priority": rule.priority,
            "section": rule.section,
            "label": rule.label,
            "inferred_category": rule.category,
            "aliases": list(rule.aliases),
        }
        for rule in SECTION_RULES
    ]
