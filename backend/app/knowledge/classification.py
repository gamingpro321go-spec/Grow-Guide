"""Hierarchical, multi-label agricultural document classification.

Twenty categories, assigned by a **versioned rule table** rather than a model.
That choice is deliberate at this stage:

* a rule match is explainable -- every assignment records the exact terms that
  triggered it, so a reviewer can see why and correct the rule;
* it is reproducible -- the same document under the same ``RULE_VERSION``
  always yields the same labels, which a probabilistic model does not
  guarantee;
* it needs no training data, and this platform has no labelled agricultural
  corpus yet.

``method`` on every assignment records ``"rules"``, so when a trained
classifier is introduced its output is distinguishable from this one rather
than silently replacing it.

Multi-label by necessity
------------------------
A document about groundnut leaf miner is crop cultivation **and** plant pests
**and** crop protection. Forcing a single label discards two true facts, so
every category scoring above the threshold is recorded, with the highest
marked primary.

Hierarchy
---------
Categories imply broader ones: ``nutrient_deficiency`` implies
``soil_nutrients``; ``poultry`` implies ``livestock``. Implied parents are
added at a reduced confidence and flagged, so a search for "livestock" finds
poultry documents without the classifier claiming the document was *about*
livestock generally.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.database.models.enums import AgriculturalCategory as Cat

#: Bump when the term table, weights or algorithm change. Stored on every
#: assignment so an old classification can be explained by the rules that
#: produced it, and so a re-classification is detectable.
RULE_VERSION = "1.0.0"

#: A category is assigned when its normalised score reaches this.
ASSIGNMENT_THRESHOLD = 0.12

#: Implied parent categories are recorded at this fraction of the child's score.
PARENT_CONFIDENCE_FACTOR = 0.6

#: Broader category implied by a narrower one.
PARENTS: dict[Cat, Cat] = {
    Cat.CROP_CULTIVATION: Cat.AGRICULTURE,
    Cat.SEEDS_AND_VARIETIES: Cat.CROP_CULTIVATION,
    Cat.CROP_IMPROVEMENT: Cat.CROP_CULTIVATION,
    Cat.SOIL_NUTRIENTS: Cat.SOIL_SCIENCE,
    Cat.NUTRIENT_DEFICIENCY: Cat.SOIL_NUTRIENTS,
    Cat.PLANT_DISEASES: Cat.CROP_PROTECTION,
    Cat.PLANT_PESTS: Cat.CROP_PROTECTION,
    Cat.POULTRY: Cat.LIVESTOCK,
    Cat.IRRIGATION: Cat.AGRICULTURE,
    Cat.HORTICULTURE: Cat.AGRICULTURE,
}


@dataclass(frozen=True)
class CategoryRule:
    """Terms that evidence one category.

    Attributes:
        strong: Terms that alone are good evidence (weight 3). Specific enough
            that a single occurrence is meaningful -- "integrated pest
            management", "electrical conductivity".
        weak: Supporting terms (weight 1). Common words that only mean
            something in aggregate -- "soil", "yield".
        phrases: Multi-word expressions matched verbatim (weight 4). The
            strongest signal, because they are unambiguous.
    """

    category: Cat
    label: str
    strong: tuple[str, ...] = ()
    weak: tuple[str, ...] = ()
    phrases: tuple[str, ...] = ()


# Term tables. Written for Indian agricultural extension literature: the
# vocabulary is what TNAU-style portals, ICAR bulletins and state agricultural
# university publications actually use.
RULES: tuple[CategoryRule, ...] = (
    CategoryRule(
        Cat.AGRICULTURE,
        "Agriculture",
        strong=("agronomy", "agriculture", "farming", "cropping system", "agricultural"),
        weak=("farm", "farmer", "cultivation", "field", "agro"),
        phrases=("agricultural extension", "cropping pattern"),
    ),
    CategoryRule(
        Cat.HORTICULTURE,
        "Horticulture",
        strong=("horticulture", "orchard", "floriculture", "olericulture", "pomology"),
        weak=("fruit", "vegetable", "flower", "nursery", "grafting", "budding"),
        phrases=("fruit crops", "vegetable crops", "ornamental plants", "cut flowers"),
    ),
    CategoryRule(
        Cat.CROP_CULTIVATION,
        "Crop cultivation",
        strong=(
            "sowing",
            "transplanting",
            "land preparation",
            "intercultural",
            "harvesting",
            "spacing",
        ),
        weak=("plough", "ploughing", "season", "kharif", "rabi", "yield", "crop", "planting"),
        phrases=(
            "seed rate",
            "planting density",
            "crop duration",
            "field preparation",
            "time of sowing",
        ),
    ),
    CategoryRule(
        Cat.SOIL_SCIENCE,
        "Soil science",
        strong=("soil texture", "soil structure", "pedology", "soil profile", "loam"),
        weak=("soil", "clay", "sandy", "alluvial", "laterite", "tilth"),
        phrases=("soil type", "soil testing", "soil health", "soil classification"),
    ),
    CategoryRule(
        Cat.SOIL_NUTRIENTS,
        "Soil nutrients and minerals",
        strong=(
            "nitrogen",
            "phosphorus",
            "potassium",
            "micronutrient",
            "macronutrient",
            "fertiliser",
            "fertilizer",
            "manure",
        ),
        weak=("npk", "urea", "compost", "zinc", "boron", "sulphur", "calcium", "magnesium"),
        phrases=(
            "organic carbon",
            "electrical conductivity",
            "nutrient management",
            "farmyard manure",
            "soil fertility",
            "cation exchange",
        ),
    ),
    CategoryRule(
        Cat.NUTRIENT_DEFICIENCY,
        "Nutrient deficiencies",
        strong=("deficiency", "chlorosis", "necrosis", "toxicity"),
        weak=("yellowing", "stunted", "interveinal"),
        phrases=(
            "deficiency symptoms",
            "nutrient deficiency",
            "iron chlorosis",
            "zinc deficiency",
            "boron deficiency",
        ),
    ),
    CategoryRule(
        Cat.PLANT_DISEASES,
        "Plant diseases",
        strong=("blight", "wilt", "mildew", "rust", "pathogen", "fungicide", "mosaic virus"),
        weak=("rot", "spot", "canker", "smut", "fungus", "bacterial", "viral", "lesion"),
        phrases=(
            "leaf spot",
            "powdery mildew",
            "downy mildew",
            "root rot",
            "disease management",
            "bacterial blight",
        ),
    ),
    CategoryRule(
        Cat.PLANT_PESTS,
        "Plant pests",
        strong=("infestation", "larvae", "insecticide", "borer", "aphid", "thrips", "weevil"),
        weak=("pest", "insect", "mite", "caterpillar", "grub", "nematode", "whitefly"),
        phrases=("leaf miner", "stem borer", "fruit fly", "pest incidence", "shoot borer"),
    ),
    CategoryRule(
        Cat.CROP_PROTECTION,
        "Crop protection",
        strong=("pesticide", "spray schedule", "biocontrol", "trichoderma", "pseudomonas"),
        weak=("control", "management", "prophylactic", "dosage", "threshold"),
        phrases=(
            "integrated pest management",
            "plant protection",
            "economic threshold",
            "biological control",
            "need based",
        ),
    ),
    CategoryRule(
        Cat.CROP_IMPROVEMENT,
        "Crop improvement",
        strong=("breeding", "hybridisation", "hybridization", "germplasm", "heterosis"),
        weak=("hybrid", "mutant", "selection", "genotype", "phenotype"),
        phrases=("plant breeding", "varietal improvement", "crop improvement"),
    ),
    CategoryRule(
        Cat.SEEDS_AND_VARIETIES,
        "Seeds and varieties",
        strong=("seed treatment", "seed certification", "cultivar", "variety released"),
        weak=("seed", "variety", "varieties", "germination", "viability"),
        phrases=("seed production", "seed quality", "improved varieties", "seed rate"),
    ),
    CategoryRule(
        Cat.LIVESTOCK,
        "Livestock",
        strong=("livestock", "cattle", "buffalo", "goat", "sheep", "dairy", "veterinary"),
        weak=("animal", "herd", "milk", "calf", "breed", "fodder", "grazing"),
        phrases=(
            "animal husbandry",
            "milk yield",
            "goat farming",
            "dairy farming",
            "animal nutrition",
        ),
    ),
    CategoryRule(
        Cat.POULTRY,
        "Poultry",
        strong=("poultry", "broiler", "layer bird", "hatchery", "chick"),
        weak=("hen", "egg", "brooding", "coop", "flock"),
        phrases=("poultry farming", "egg production", "backyard poultry", "layer farming"),
    ),
    CategoryRule(
        Cat.FISHERIES,
        "Fisheries and aquaculture",
        strong=("aquaculture", "fisheries", "fingerling", "mariculture", "prawn"),
        weak=("fish", "pond", "carp", "shrimp", "hatchery", "stocking"),
        phrases=("fish culture", "water quality", "pond preparation", "fish feed"),
    ),
    CategoryRule(
        Cat.FORESTRY,
        "Forestry",
        strong=("forestry", "agroforestry", "silviculture", "plantation", "timber"),
        weak=("tree", "forest", "coppice", "woodlot", "sapling"),
        phrases=("tree species", "farm forestry", "social forestry"),
    ),
    CategoryRule(
        Cat.MEDICINAL_PLANTS,
        "Medicinal plants",
        strong=("medicinal", "ayurvedic", "phytochemical", "ethnobotany", "siddha"),
        weak=("herbal", "aromatic", "decoction", "extract"),
        phrases=("medicinal plants", "traditional medicine", "active principle"),
    ),
    CategoryRule(
        Cat.ORGANIC_FARMING,
        "Organic farming",
        strong=("organic farming", "vermicompost", "biofertiliser", "biofertilizer", "panchagavya"),
        weak=("organic", "composting", "mulching", "jeevamrutham"),
        phrases=(
            "organic manure",
            "green manure",
            "natural farming",
            "organic certification",
        ),
    ),
    CategoryRule(
        Cat.IRRIGATION,
        "Irrigation and water management",
        strong=("irrigation", "drip", "sprinkler", "evapotranspiration", "fertigation"),
        weak=("water", "moisture", "drainage", "waterlogging", "basin"),
        phrases=(
            "water management",
            "irrigation schedule",
            "water requirement",
            "critical stages",
        ),
    ),
    CategoryRule(
        Cat.AGRICULTURAL_ENGINEERING,
        "Agricultural engineering",
        strong=("implement", "tractor", "thresher", "harvester", "machinery", "power tiller"),
        weak=("machine", "equipment", "mechanisation", "mechanization", "engine"),
        phrases=("farm machinery", "post harvest technology", "farm implements"),
    ),
    CategoryRule(
        Cat.AGRICULTURAL_RESEARCH,
        "Agricultural research",
        strong=("randomised block", "randomized block", "replications", "significant at"),
        weak=("experiment", "trial", "treatment", "statistical", "abstract", "methodology"),
        phrases=(
            "field experiment",
            "research station",
            "experimental design",
            "data were analysed",
            "critical difference",
        ),
    ),
)

_RULES_BY_CATEGORY = {rule.category: rule for rule in RULES}

_WEIGHTS = {"phrase": 4.0, "strong": 3.0, "weak": 1.0}


def _compile(terms: tuple[str, ...]) -> list[tuple[str, re.Pattern[str]]]:
    """Compile terms to whole-word patterns.

    Whole-word matching matters: "rot" must not fire on "rotation", and "pest"
    must not fire on "pesticide" counted twice. The same lesson the URL section
    classifier learned.
    """
    compiled = []
    for term in terms:
        escaped = re.escape(term)
        compiled.append((term, re.compile(rf"(?<!\w){escaped}(?!\w)", re.IGNORECASE)))
    return compiled


_COMPILED: dict[Cat, dict[str, list[tuple[str, re.Pattern[str]]]]] = {
    rule.category: {
        "phrase": _compile(rule.phrases),
        "strong": _compile(rule.strong),
        "weak": _compile(rule.weak),
    }
    for rule in RULES
}


@dataclass
class CategoryAssignment:
    """One category assigned to a document."""

    category: Cat
    confidence: float
    matched_terms: list[str] = field(default_factory=list)
    is_primary: bool = False
    # True when added because a narrower category implies it.
    is_implied: bool = False
    rule_version: str = RULE_VERSION
    method: str = "rules"

    def as_dict(self) -> dict:
        return {
            "category": self.category.value,
            "confidence": round(self.confidence, 4),
            "matched_terms": self.matched_terms[:25],
            "is_primary": self.is_primary,
            "is_implied": self.is_implied,
            "rule_version": self.rule_version,
            "method": self.method,
        }


@dataclass
class ClassificationResult:
    """Everything the classifier concluded about one document."""

    assignments: list[CategoryAssignment] = field(default_factory=list)
    rule_version: str = RULE_VERSION
    scores: dict[str, float] = field(default_factory=dict)

    @property
    def primary(self) -> CategoryAssignment | None:
        return next((a for a in self.assignments if a.is_primary), None)

    @property
    def categories(self) -> list[Cat]:
        return [a.category for a in self.assignments]

    def as_dict(self) -> dict:
        return {
            "rule_version": self.rule_version,
            "primary": self.primary.category.value if self.primary else None,
            "assignments": [a.as_dict() for a in self.assignments],
            "scores": {k: round(v, 4) for k, v in self.scores.items()},
        }


def classify_text(
    text: str,
    *,
    title: str | None = None,
    threshold: float = ASSIGNMENT_THRESHOLD,
    max_categories: int = 8,
) -> ClassificationResult:
    """Classify agricultural text into categories.

    The title is weighted more heavily than the body: a document titled
    "Goat farming in Tamil Nadu" is about goat farming even if the body spends
    most of its words on generic cultivation advice.

    Args:
        threshold: Minimum normalised score for assignment.
        max_categories: Cap on assigned categories, to stop a long document
            matching nearly everything weakly.
    """
    result = ClassificationResult()
    if not text and not title:
        return result

    # The title is counted three times, which is the cheapest defensible way to
    # weight it without a second scoring pass.
    haystack = f"{(title + ' ') * 3 if title else ''}{text}"
    if not haystack.strip():
        return result

    raw: dict[Cat, float] = {}
    matched: dict[Cat, list[str]] = {}

    for category, groups in _COMPILED.items():
        score = 0.0
        hits: list[str] = []
        for group, patterns in groups.items():
            weight = _WEIGHTS[group]
            for term, pattern in patterns:
                count = len(pattern.findall(haystack))
                if count:
                    # Diminishing returns: the tenth mention of "soil" is not
                    # ten times the evidence of the first.
                    score += weight * (1 + (count - 1) ** 0.5)
                    hits.append(term)
        if score > 0:
            raw[category] = score
            matched[category] = hits

    if not raw:
        return result

    # Normalise against the strongest category so the threshold means the same
    # thing for a one-page leaflet and a forty-page bulletin.
    best = max(raw.values())
    normalised = {category: value / best for category, value in raw.items()}
    result.scores = {c.value: v for c, v in normalised.items()}

    ranked = sorted(normalised.items(), key=lambda kv: (-kv[1], kv[0].value))
    assignments: dict[Cat, CategoryAssignment] = {}

    for category, confidence in ranked[:max_categories]:
        if confidence < threshold:
            continue
        assignments[category] = CategoryAssignment(
            category=category,
            confidence=confidence,
            matched_terms=sorted(set(matched[category])),
        )

    # Add implied parents so a broad search still finds narrow documents,
    # flagged so nothing claims the document was *about* the parent.
    for category in list(assignments):
        parent = PARENTS.get(category)
        while parent is not None:
            if parent not in assignments:
                assignments[parent] = CategoryAssignment(
                    category=parent,
                    confidence=assignments[category].confidence * PARENT_CONFIDENCE_FACTOR,
                    matched_terms=[],
                    is_implied=True,
                )
            parent = PARENTS.get(parent)

    ordered = sorted(
        assignments.values(), key=lambda a: (-a.confidence, a.category.value)
    )
    if ordered:
        ordered[0].is_primary = True
    result.assignments = ordered
    return result


def classify_document(document) -> ClassificationResult:
    """Classify an :class:`~app.extractors.base.ExtractedDocument`.

    Headings are folded into the title signal: on extension literature the
    section headings ("Pest Management", "Irrigation") are often a better
    summary of the subject than the document title.
    """
    headings = " ".join(
        block.text
        for block in getattr(document, "blocks", [])
        if getattr(block.kind, "value", "") in ("heading", "title")
    )
    title = " ".join(filter(None, [getattr(document, "title", None), headings]))
    return classify_text(getattr(document, "cleaned_text", "") or "", title=title or None)


def category_reference() -> list[dict]:
    """The rule table, for the API reference endpoint and the dashboard."""
    return [
        {
            "category": rule.category.value,
            "label": rule.label,
            "parent": PARENTS[rule.category].value if rule.category in PARENTS else None,
            "phrase_terms": list(rule.phrases),
            "strong_terms": list(rule.strong),
            "weak_terms": list(rule.weak),
        }
        for rule in RULES
    ]


__all__ = [
    "ASSIGNMENT_THRESHOLD",
    "PARENTS",
    "RULES",
    "RULE_VERSION",
    "CategoryAssignment",
    "CategoryRule",
    "ClassificationResult",
    "category_reference",
    "classify_document",
    "classify_text",
]
