"""URL canonicalisation, classification and domain reasoning.

Pure functions only -- no network, no database. Everything here is directly
unit-tested because deduplication and the domain allowlist both depend on it.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

# Query parameters that never change the identity of a document.
TRACKING_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "utm_id",
        "gclid",
        "fbclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "ref",
        "referrer",
        "_ga",
        "igshid",
    }
)

DEFAULT_PORTS = {"http": 80, "https": 443}

# Index filenames that are equivalent to the containing directory.
INDEX_FILENAMES = frozenset(
    {"index.html", "index.htm", "index.php", "default.html", "default.htm"}
)

ALLOWED_SCHEMES = frozenset({"http", "https"})

_MULTI_SLASH = re.compile(r"/{2,}")


@dataclass(frozen=True)
class NormalisedUrl:
    canonical: str
    scheme: str
    host: str
    path: str
    query: str
    path_depth: int
    extension: str | None

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.canonical.encode("utf-8")).hexdigest()


class InvalidUrlError(ValueError):
    """Raised for URLs that must never enter the pipeline."""


def normalise_url(raw: str, *, base: str | None = None) -> NormalisedUrl:
    """Canonicalise a URL for stable identity comparison.

    Applies: scheme/host lowercasing, default-port removal, fragment removal,
    tracking-parameter stripping, query-parameter sorting, duplicate-slash
    collapsing and index-filename folding.

    Raises:
        InvalidUrlError: on a non-HTTP(S) scheme, a missing host, or a URL
            containing control characters or embedded credentials.
    """
    if raw is None:
        raise InvalidUrlError("URL is required")
    candidate = raw.strip()
    if not candidate:
        raise InvalidUrlError("URL is empty")
    if any(ch in candidate for ch in "\r\n\t") or any(ord(c) < 0x20 for c in candidate):
        raise InvalidUrlError("URL contains control characters")

    if base:
        candidate = urljoin(base, candidate)

    parts = urlsplit(candidate)
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise InvalidUrlError(f"Unsupported URL scheme: {parts.scheme!r}")

    if parts.username or parts.password:
        # Credentials in a URL are a classic SSRF/phishing vector.
        raise InvalidUrlError("URL must not contain embedded credentials")

    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise InvalidUrlError("URL has no host")

    netloc = host
    if parts.port and parts.port != DEFAULT_PORTS.get(scheme):
        netloc = f"{host}:{parts.port}"

    path = _MULTI_SLASH.sub("/", parts.path or "/")
    if not path.startswith("/"):
        path = "/" + path

    segments = path.split("/")
    if segments and segments[-1].lower() in INDEX_FILENAMES:
        segments[-1] = ""
        path = "/".join(segments)
    if path == "":
        path = "/"

    kept = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in TRACKING_PARAMS
    ]
    query = urlencode(sorted(kept), doseq=True)

    canonical = urlunsplit((scheme, netloc, path, query, ""))

    trimmed = path.rstrip("/")
    depth = len([s for s in trimmed.split("/") if s])
    last = trimmed.rsplit("/", 1)[-1] if trimmed else ""
    extension = last.rsplit(".", 1)[-1].lower() if "." in last else None

    return NormalisedUrl(
        canonical=canonical,
        scheme=scheme,
        host=host,
        path=path,
        query=query,
        path_depth=depth,
        extension=extension,
    )


def registrable_domain(host: str) -> str:
    """Best-effort registrable domain.

    Deliberately conservative and dependency-free: it understands the common
    two-label public suffixes used by Indian institutional sites (ac.in,
    gov.in, res.in, nic.in, co.in, org.in, edu.in, net.in, com).
    """
    host = host.lower().rstrip(".")
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    two_label_suffixes = {
        "ac.in",
        "co.in",
        "edu.in",
        "gov.in",
        "net.in",
        "nic.in",
        "org.in",
        "res.in",
        "co.uk",
        "ac.uk",
        "gov.uk",
        "com.au",
        "co.jp",
    }
    last_two = ".".join(labels[-2:])
    if last_two in two_label_suffixes:
        return ".".join(labels[-3:])
    return last_two


def is_same_site(host: str, registered_domain: str) -> bool:
    """True when ``host`` belongs to the registered source's domain."""
    host = host.lower().rstrip(".")
    registered_domain = registered_domain.lower().rstrip(".")
    return host == registered_domain or host.endswith("." + registered_domain)


def in_scope(
    url: NormalisedUrl,
    *,
    registered_domain: str,
    scope: str,
    seed_path: str,
    scope_paths: list[str] | None = None,
) -> bool:
    """Scope check for a discovered URL.

    ``single_page`` admits only the seed itself; ``selected_section`` admits
    the configured path prefixes; ``domain_discovery`` admits the whole site.
    """
    if not is_same_site(url.host, registered_domain):
        return False
    if scope == "single_page":
        return url.path.rstrip("/") == seed_path.rstrip("/")
    if scope == "selected_section":
        prefixes = [p for p in (scope_paths or []) if p] or [seed_path]
        return any(url.path.startswith(p.rstrip("/") or "/") for p in prefixes)
    return True


# Section slug -> human label and inferred knowledge category. Used to
# classify discovered URLs on institutional agricultural portals.
SECTION_RULES: tuple[tuple[str, str, str], ...] = (
    ("horticulture", "Horticulture", "horticulture"),
    ("agriculture", "Agriculture", "agriculture"),
    ("agricultural_engineering", "Agricultural Engineering", "machinery"),
    ("agriengineering", "Agricultural Engineering", "machinery"),
    ("seed_certification", "Seed Certification", "agriculture"),
    ("seeds", "Seeds", "agriculture"),
    ("soil", "Soil Science", "soil_science"),
    ("soils", "Soil Science", "soil_science"),
    ("manures", "Manures and Fertilisers", "plant_nutrition"),
    ("fertilizer", "Fertilisers", "plant_nutrition"),
    ("nutrient", "Plant Nutrition", "plant_nutrition"),
    ("crop_protection", "Crop Protection", "plant_health"),
    ("cropprotection", "Crop Protection", "plant_health"),
    ("pests", "Pests", "plant_health"),
    ("diseases", "Diseases", "plant_health"),
    ("animal_husbandry", "Animal Husbandry", "livestock"),
    ("animalhusbandry", "Animal Husbandry", "livestock"),
    ("livestock", "Livestock", "livestock"),
    ("veterinary", "Veterinary", "veterinary"),
    ("fishery", "Fisheries", "fisheries"),
    ("fisheries", "Fisheries", "fisheries"),
    ("forestry", "Forestry", "forestry"),
    ("agroforestry", "Agroforestry", "forestry"),
    ("medicinal", "Medicinal Plants", "medicinal_plants"),
    ("organic_farming", "Organic Farming", "organic_farming"),
    ("org_farm", "Organic Farming", "organic_farming"),
    ("expert_system", "Expert Systems", "agriculture"),
    ("research", "Research", "research"),
    ("ta", "Tamil Content", "agriculture"),
    ("tamil", "Tamil Content", "agriculture"),
)


def classify_section(url: NormalisedUrl) -> tuple[str | None, str | None, str | None]:
    """Classify a URL into (section slug, label, inferred category).

    Classification is based on the URL path only. It is a navigational aid
    for reviewers, never a factual assertion about the page content.
    """
    segments = [s.lower() for s in url.path.split("/") if s]
    for segment in segments:
        stem = segment.rsplit(".", 1)[0] if "." in segment else segment
        for key, label, category in SECTION_RULES:
            if stem == key or stem.startswith((key + "_", key + "-")):
                return key, label, category
            # A bare substring match is only safe for long keys. Short ones
            # produce false positives -- "contact" contains "ta", which would
            # otherwise be classified as the Tamil section.
            if len(key) >= 6 and key in stem:
                return key, label, category
    if segments:
        return segments[0].rsplit(".", 1)[0], segments[0].rsplit(".", 1)[0].title(), None
    return None, "Site Root", None
