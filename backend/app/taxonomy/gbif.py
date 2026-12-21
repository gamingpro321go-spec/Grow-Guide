"""GBIF Backbone Taxonomy client.

GBIF publishes the Backbone Taxonomy under **CC0 1.0** (public domain
dedication), which is why it is the authority used here: it can be imported,
stored and redistributed in an offline knowledge package without a licence
negotiation. Individual *occurrence* datasets on GBIF carry varied licences
and are deliberately not touched.

Attribution is recorded anyway, on every import run and on every species row.
CC0 does not require it; a knowledge platform that cannot say where a name came
from is not much use regardless.

Why not SafeHttpClient
----------------------
:class:`~app.collectors.http_client.SafeHttpClient` exists to guard
*user-supplied* source URLs: its SSRF checks and domain allowlist stop a
registered source from pulling the collector onto an internal host. GBIF is not
a crawled source -- the host is a constant in this module, never user input --
so that machinery has nothing to protect against here. The protections that do
matter (timeouts, retry limits, response size, polite rate limiting) are
implemented below.
"""
from __future__ import annotations

import time
import unicodedata
from dataclasses import dataclass, field

import httpx

API_ROOT = "https://api.gbif.org/v1"

#: The GBIF Backbone Taxonomy. CC0 1.0.
BACKBONE_DATASET_KEY = "d7dddbf4-2cf0-4f39-9b2a-bb099caae36c"
BACKBONE_TITLE = "GBIF Backbone Taxonomy"
BACKBONE_LICENCE = "CC0 1.0"
BACKBONE_LICENCE_URL = "http://creativecommons.org/publicdomain/zero/1.0/legalcode"
BACKBONE_ATTRIBUTION = (
    "GBIF Secretariat. GBIF Backbone Taxonomy. Checklist dataset "
    "https://doi.org/10.15468/39omei accessed via GBIF.org."
)
BACKBONE_DOI = "https://doi.org/10.15468/39omei"

#: GBIF caps a page at 1000 records.
MAX_PAGE_SIZE = 1000
#: The API refuses offsets beyond this on search endpoints.
MAX_OFFSET = 100_000

#: Backbone family keys for the taxa this platform cares about.
#:
#: EVERY key below was resolved from the GBIF API and verified to be a FAMILY
#: in the backbone dataset with the expected canonical name. That verification
#: is not optional: of nineteen keys first written from memory, five pointed at
#: a different family entirely -- 7652 is Chthoniidae, a pseudoscorpion family,
#: not Zingiberaceae. A wrong key imports real species under a trusted but
#: false heading, which is worse than importing nothing.
#:
#: Re-verify with ``python -m app.cli verify-taxa`` after any edit.
#: Species counts are accepted species in the backbone at the time of writing.
AGRICULTURAL_TAXA: dict[str, int] = {
    # --- plants: cereals, pulses, oilseeds -------------------------------
    "Poaceae": 3073,          # grasses: rice, wheat, maize, sorghum, millets, cane
    "Fabaceae": 5386,         # legumes: pulses, groundnut, soybean, gram
    "Linaceae": 2493,         # linseed / flax
    "Pedaliaceae": 6650,      # sesame
    # --- plants: vegetables and tubers ------------------------------------
    "Solanaceae": 7717,       # tomato, potato, brinjal, chilli
    "Cucurbitaceae": 6634,    # gourds, melons, pumpkin
    "Brassicaceae": 3112,     # mustard, cabbage, cauliflower, radish
    "Amaranthaceae": 3064,    # amaranth, spinach, beet
    "Convolvulaceae": 2389,   # sweet potato
    "Dioscoreaceae": 7694,    # yams
    "Apiaceae": 6720,         # coriander, cumin, carrot, fennel
    "Amaryllidaceae": 7682,   # onion, garlic, shallot
    # --- plants: fruit and plantation --------------------------------------
    "Arecaceae": 7681,        # palms: coconut, oil palm, areca, date
    "Musaceae": 4686,         # banana and plantain
    "Rutaceae": 2396,         # citrus
    "Anacardiaceae": 2398,    # mango, cashew
    "Myrtaceae": 5014,        # guava, clove, eucalyptus
    "Rosaceae": 5015,         # apple, pear, peach, plum, strawberry
    "Vitaceae": 6672,         # grape
    "Moraceae": 6640,         # fig, jackfruit, mulberry
    "Caricaceae": 6636,       # papaya
    "Bromeliaceae": 3740,     # pineapple
    "Oxalidaceae": 6697,      # carambola
    "Sapindaceae": 6657,      # litchi, longan
    "Lythraceae": 6684,       # pomegranate
    # --- plants: spices, fibre, medicinal ----------------------------------
    "Zingiberaceae": 4687,    # ginger, turmeric, cardamom
    "Piperaceae": 6678,       # black pepper
    "Malvaceae": 6685,        # cotton, okra, cacao
    "Euphorbiaceae": 4691,    # cassava, rubber, castor
    "Lamiaceae": 2497,        # mint, tulsi, many medicinals
    "Asteraceae": 3065,       # sunflower, safflower, lettuce
    "Theaceae": 3189597,      # tea
    "Rubiaceae": 8798,        # coffee
    # --- livestock, poultry and aquaculture ---------------------------------
    "Bovidae": 9614,          # cattle, buffalo, goat, sheep
    "Suidae": 5302,           # pigs
    "Phasianidae": 9331,      # chicken, quail, turkey
    "Anatidae": 2986,         # duck, goose
    "Cichlidae": 8522,        # tilapia
    "Apidae": 4334,           # honey bees
    "Bombycidae": 8832,       # silkworms
    # --- major crop pests ----------------------------------------------------
    "Noctuidae": 7015,        # armyworms, bollworms, cutworms
    "Pyralidae": 5336,        # stem borers, meal moths
    "Aphididae": 3042,        # aphids
    "Tephritidae": 3520,      # fruit flies
}

#: Subsets for building themed packages and for smaller imports.
TAXA_GROUPS: dict[str, tuple[str, ...]] = {
    "cereals_and_pulses": ("Poaceae", "Fabaceae"),
    "vegetables": (
        "Solanaceae", "Cucurbitaceae", "Brassicaceae", "Amaranthaceae",
        "Convolvulaceae", "Dioscoreaceae", "Apiaceae", "Amaryllidaceae",
    ),
    "fruit": (
        "Arecaceae", "Musaceae", "Rutaceae", "Anacardiaceae", "Myrtaceae",
        "Rosaceae", "Vitaceae", "Moraceae", "Caricaceae", "Bromeliaceae",
        "Oxalidaceae", "Sapindaceae", "Lythraceae",
    ),
    "spices_fibre_medicinal": (
        "Zingiberaceae", "Piperaceae", "Malvaceae", "Euphorbiaceae",
        "Lamiaceae", "Asteraceae", "Theaceae", "Rubiaceae",
    ),
    "oilseeds": ("Linaceae", "Pedaliaceae"),
    "livestock": ("Bovidae", "Suidae"),
    "poultry": ("Phasianidae", "Anatidae"),
    "fisheries": ("Cichlidae",),
    "apiculture_sericulture": ("Apidae", "Bombycidae"),
    "pests": ("Noctuidae", "Pyralidae", "Aphididae", "Tephritidae"),
}


class GbifError(RuntimeError):
    """A GBIF request failed in a way the caller must handle."""


@dataclass
class GbifTaxon:
    """One backbone taxon, normalised to what the importer stores."""

    key: int
    scientific_name: str
    canonical_name: str | None = None
    authorship: str | None = None
    rank: str | None = None
    taxonomic_status: str | None = None
    kingdom: str | None = None
    phylum: str | None = None
    class_name: str | None = None
    order_name: str | None = None
    family: str | None = None
    genus: str | None = None
    species: str | None = None
    accepted_key: int | None = None
    accepted_name: str | None = None
    num_descendants: int | None = None

    @property
    def is_accepted(self) -> bool:
        return (self.taxonomic_status or "").upper() == "ACCEPTED"

    @property
    def normalised_name(self) -> str:
        return normalise_scientific_name(self.canonical_name or self.scientific_name)


@dataclass
class GbifVernacularName:
    name: str
    language: str | None = None
    country: str | None = None
    source: str | None = None
    preferred: bool = False


@dataclass
class GbifPage:
    taxa: list[GbifTaxon] = field(default_factory=list)
    offset: int = 0
    limit: int = 0
    end_of_records: bool = True
    total: int | None = None


def normalise_scientific_name(name: str | None) -> str:
    """Lower-cased, de-authored, whitespace-collapsed binomial.

    Used as the deduplication key. Two records naming the same organism must
    collapse to the same string regardless of how the authority spaced,
    capitalised or composed it, which is why NFKD runs first.
    """
    if not name:
        return ""
    text = unicodedata.normalize("NFKD", name)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))

    # Strip the authorship that follows the name proper: "L.", "(Burm.f.) Merr.",
    # "Wall. ex Nees". Authorship starts at the first bracketed token, or at the
    # first capitalised token once the genus and epithet are already collected.
    # Infraspecific markers ("var.", "subsp.") are lower case and so survive.
    kept: list[str] = []
    for token in text.split():
        starts_bracket = token.startswith("(")
        is_author = token[:1].isupper() and len(kept) >= 2
        if starts_bracket or is_author:
            break
        kept.append(token)

    return " ".join(kept or text.split()).strip().lower()


# ISO 639-3 (GBIF's form) to the two-letter codes this platform stores.
_LANGUAGE_MAP = {
    "tam": "ta",
    "hin": "hi",
    "tel": "te",
    "kan": "kn",
    "mal": "ml",
    "mar": "mr",
    "ben": "bn",
    "guj": "gu",
    "pan": "pa",
    "ori": "or",
    "eng": "en",
    "san": "sa",
    "urd": "ur",
    "nep": "ne",
    "sin": "si",
}

#: Languages worth storing. GBIF carries hundreds; a Tamil Nadu farmer has no
#: use for the Finnish vernacular name, and storing all of them would multiply
#: the package size for no benefit.
WANTED_LANGUAGES = frozenset(_LANGUAGE_MAP.values())


def map_language(code: str | None) -> str | None:
    """Map a GBIF language code to a stored code, or None to skip it."""
    if not code:
        return None
    lowered = code.strip().lower()
    if lowered in _LANGUAGE_MAP:
        return _LANGUAGE_MAP[lowered]
    if len(lowered) == 2 and lowered in WANTED_LANGUAGES:
        return lowered
    return None


class GbifClient:
    """Polite, bounded client for the GBIF species API."""

    def __init__(
        self,
        *,
        timeout: float = 45.0,
        delay_seconds: float = 0.2,
        max_retries: int = 3,
        client: httpx.Client | None = None,
        user_agent: str | None = None,
    ) -> None:
        self.delay_seconds = delay_seconds
        self.max_retries = max_retries
        self._owns_client = client is None
        self._last_request_at = 0.0
        self._client = client or httpx.Client(
            base_url=API_ROOT,
            timeout=timeout,
            follow_redirects=True,
            headers={
                # GBIF asks API users to identify themselves so they can contact
                # a client that is misbehaving.
                "User-Agent": user_agent
                or (
                    "GrowGuideFoundry/0.3 (+https://github.com/growguide/foundry; "
                    "agricultural knowledge research)"
                ),
                "Accept": "application/json",
            },
        )

    def __enter__(self) -> GbifClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _throttle(self) -> None:
        if self.delay_seconds <= 0:
            return
        waited = time.monotonic() - self._last_request_at
        if waited < self.delay_seconds:
            time.sleep(self.delay_seconds - waited)
        self._last_request_at = time.monotonic()

    def _get(self, path: str, params: dict) -> dict:
        last: Exception | None = None
        for attempt in range(self.max_retries):
            if attempt:
                # GBIF returns the occasional 5xx under load; backing off and
                # retrying is kinder than failing a 40-page import.
                time.sleep(min(2**attempt, 8))
            self._throttle()
            try:
                response = self._client.get(path, params=params)
            except httpx.HTTPError as exc:
                last = GbifError(f"GBIF request failed: {type(exc).__name__}")
                continue
            if response.status_code == 200:
                try:
                    return response.json()
                except ValueError as exc:
                    raise GbifError("GBIF returned a non-JSON body") from exc
            if response.status_code == 404:
                raise GbifError(f"GBIF has no record at {path}")
            if response.status_code < 500:
                raise GbifError(
                    f"GBIF rejected the request (HTTP {response.status_code})"
                )
            last = GbifError(f"GBIF returned HTTP {response.status_code}")
        raise last or GbifError("GBIF request failed")

    # --- dataset ---------------------------------------------------------

    def backbone_dataset(self) -> dict:
        """Dataset metadata, so licence and version are recorded from source."""
        data = self._get(f"/dataset/{BACKBONE_DATASET_KEY}", {})
        return {
            "key": data.get("key", BACKBONE_DATASET_KEY),
            "title": data.get("title", BACKBONE_TITLE),
            "licence": data.get("license", BACKBONE_LICENCE_URL),
            "version": (data.get("pubDate") or "")[:10] or None,
            "doi": data.get("doi") or BACKBONE_DOI,
            "citation": (data.get("citation") or {}).get("text")
            or BACKBONE_ATTRIBUTION,
        }

    # --- taxa ------------------------------------------------------------

    def search_species(
        self,
        *,
        higher_taxon_key: int | None = None,
        query: str | None = None,
        rank: str = "SPECIES",
        status: str = "ACCEPTED",
        limit: int = MAX_PAGE_SIZE,
        offset: int = 0,
    ) -> GbifPage:
        """One page of backbone species."""
        params: dict = {
            "datasetKey": BACKBONE_DATASET_KEY,
            "rank": rank,
            "limit": min(limit, MAX_PAGE_SIZE),
            "offset": offset,
        }
        if status:
            params["status"] = status
        if higher_taxon_key is not None:
            params["highertaxonKey"] = higher_taxon_key
        if query:
            params["q"] = query

        data = self._get("/species/search", params)
        return GbifPage(
            taxa=[_taxon(record) for record in data.get("results", [])],
            offset=data.get("offset", offset),
            limit=data.get("limit", limit),
            end_of_records=bool(data.get("endOfRecords", True)),
            total=data.get("count"),
        )

    def count_species(self, *, higher_taxon_key: int, status: str = "ACCEPTED") -> int:
        """How many species the backbone holds under a taxon."""
        page = self.search_species(
            higher_taxon_key=higher_taxon_key, status=status, limit=0
        )
        return page.total or 0

    def match_name(self, name: str) -> GbifTaxon | None:
        """Resolve a scientific name to a backbone taxon, or None."""
        data = self._get("/species/match", {"name": name, "strict": "false"})
        if not data or data.get("matchType") == "NONE" or not data.get("usageKey"):
            return None
        return GbifTaxon(
            key=int(data["usageKey"]),
            scientific_name=data.get("scientificName") or name,
            canonical_name=data.get("canonicalName"),
            rank=data.get("rank"),
            taxonomic_status=data.get("status"),
            kingdom=data.get("kingdom"),
            phylum=data.get("phylum"),
            class_name=data.get("class"),
            order_name=data.get("order"),
            family=data.get("family"),
            genus=data.get("genus"),
            species=data.get("species"),
            accepted_key=data.get("acceptedUsageKey"),
        )

    def vernacular_names(
        self, key: int, *, limit: int = 200
    ) -> list[GbifVernacularName]:
        """Vernacular names for a taxon, filtered to the languages we store."""
        data = self._get(f"/species/{key}/vernacularNames", {"limit": limit})
        names: list[GbifVernacularName] = []
        seen: set[tuple[str, str]] = set()
        for record in data.get("results", []):
            language = map_language(record.get("language"))
            raw = (record.get("vernacularName") or "").strip()
            if not language or not raw:
                continue
            fingerprint = (language, raw.casefold())
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            names.append(
                GbifVernacularName(
                    name=raw[:300],
                    language=language,
                    country=record.get("country"),
                    source=(record.get("source") or None),
                    preferred=bool(record.get("preferred")),
                )
            )
        return names

    def synonyms(self, key: int, *, limit: int = 100) -> list[GbifTaxon]:
        """Synonyms of an accepted taxon."""
        data = self._get(f"/species/{key}/synonyms", {"limit": limit})
        return [_taxon(record) for record in data.get("results", [])]


def _taxon(record: dict) -> GbifTaxon:
    return GbifTaxon(
        key=int(record.get("key") or record.get("nubKey") or 0),
        scientific_name=(record.get("scientificName") or "").strip(),
        canonical_name=(record.get("canonicalName") or None),
        authorship=(record.get("authorship") or None),
        rank=record.get("rank"),
        taxonomic_status=record.get("taxonomicStatus") or record.get("status"),
        kingdom=record.get("kingdom"),
        phylum=record.get("phylum"),
        class_name=record.get("class"),
        order_name=record.get("order"),
        family=record.get("family"),
        genus=record.get("genus"),
        species=record.get("species"),
        accepted_key=record.get("acceptedKey"),
        accepted_name=record.get("accepted"),
        num_descendants=record.get("numDescendants"),
    )


__all__ = [
    "AGRICULTURAL_TAXA",
    "TAXA_GROUPS",
    "BACKBONE_ATTRIBUTION",
    "BACKBONE_DATASET_KEY",
    "BACKBONE_DOI",
    "BACKBONE_LICENCE",
    "BACKBONE_LICENCE_URL",
    "BACKBONE_TITLE",
    "MAX_PAGE_SIZE",
    "WANTED_LANGUAGES",
    "GbifClient",
    "GbifError",
    "GbifPage",
    "GbifTaxon",
    "GbifVernacularName",
    "map_language",
    "normalise_scientific_name",
]
