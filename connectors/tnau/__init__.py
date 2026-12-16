"""TNAU Agritech Portal connector (discovery only).

This connector contributes site-specific KNOWLEDGE ABOUT STRUCTURE -- how the
portal organises its sections -- so the audit can classify discovered URLs
usefully. It contains no content extraction and no permission assumptions.
"""
from __future__ import annotations

from dataclasses import dataclass

BASE_URL = "https://agritech.tnau.ac.in/"
DOMAIN = "tnau.ac.in"
JOB_REFERENCE = "GG-INGEST-TNAU-001"

# Section slugs observed in the portal's URL layout, mapped to a label and the
# knowledge category a reviewer should expect. Used only for navigation and
# reporting; it never asserts what a page actually contains.
SECTION_MAP: dict[str, tuple[str, str]] = {
    "agriculture": ("Agriculture", "agriculture"),
    "horticulture": ("Horticulture", "horticulture"),
    "agricultural_engineering": ("Agricultural Engineering", "machinery"),
    "animal_husbandry": ("Animal Husbandry", "livestock"),
    "fishery": ("Fisheries", "fisheries"),
    "forestry": ("Forestry", "forestry"),
    "org_farm": ("Organic Farming", "organic_farming"),
    "seed_certification": ("Seed Certification", "agriculture"),
    "crop_protection": ("Crop Protection", "plant_health"),
    "expert_system": ("Expert Systems", "agriculture"),
    "ta": ("Tamil Content", "agriculture"),
}


@dataclass(frozen=True)
class TnauSourceTemplate:
    """Registration defaults for the TNAU source.

    ``permission_status`` is fixed at ``pending``: this connector cannot grant
    itself permission, and no code path allows it to.
    """

    name: str = "TNAU Agritech Portal"
    base_url: str = BASE_URL
    organisation: str = "Tamil Nadu Agricultural University"
    category: str = "agriculture"
    region: str = "Tamil Nadu, India"
    country: str = "India"
    collection_scope: str = "domain_discovery"
    crawl_depth: int = 2
    request_delay_seconds: float = 2.0
    permission_status: str = "pending"

    @property
    def languages(self) -> list[str]:
        return ["en", "ta"]

    @property
    def permitted_file_types(self) -> list[str]:
        return ["text/html", "application/pdf"]

    def as_registration_payload(self) -> dict:
        return {
            "name": self.name,
            "base_url": self.base_url,
            "organisation": self.organisation,
            "category": self.category,
            "region": self.region,
            "country": self.country,
            "languages": self.languages,
            "collection_scope": self.collection_scope,
            "crawl_depth": self.crawl_depth,
            "permitted_file_types": self.permitted_file_types,
            "permission_status": self.permission_status,
            "request_delay_seconds": self.request_delay_seconds,
            "notes": (
                "Registered from the TNAU connector template. Public "
                "accessibility is not permission: extraction remains blocked "
                "until a legal basis is recorded."
            ),
        }


TEMPLATE = TnauSourceTemplate()

__all__ = ["BASE_URL", "DOMAIN", "JOB_REFERENCE", "SECTION_MAP", "TEMPLATE", "TnauSourceTemplate"]
