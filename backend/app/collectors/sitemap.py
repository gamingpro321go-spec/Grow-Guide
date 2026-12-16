"""Sitemap and sitemap-index parsing (XML and plain-text variants)."""
from __future__ import annotations

import gzip
from dataclasses import dataclass, field

from lxml import etree

SITEMAP_NS = {
    "sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
}


@dataclass
class SitemapEntry:
    loc: str
    lastmod: str | None = None
    changefreq: str | None = None
    priority: str | None = None


@dataclass
class ParsedSitemap:
    url: str
    is_index: bool = False
    entries: list[SitemapEntry] = field(default_factory=list)
    child_sitemaps: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _text(element, tag: str) -> str | None:
    found = element.find(f"sm:{tag}", namespaces=SITEMAP_NS)
    if found is None:
        # Some portals emit sitemaps without the namespace declaration.
        found = element.find(tag)
    if found is None or found.text is None:
        return None
    return found.text.strip() or None


def parse_sitemap(content: bytes, *, url: str = "") -> ParsedSitemap:
    """Parse sitemap bytes. Accepts gzip, XML and newline-delimited text."""
    result = ParsedSitemap(url=url)

    if content[:2] == b"\x1f\x8b":
        try:
            content = gzip.decompress(content)
        except OSError as exc:
            result.errors.append(f"gzip decompression failed: {exc}")
            return result

    stripped = content.lstrip()
    if not stripped:
        result.errors.append("sitemap is empty")
        return result

    if not stripped.startswith(b"<"):
        # Plain-text sitemap: one URL per line.
        for line in content.decode("utf-8", errors="replace").splitlines():
            candidate = line.strip()
            if candidate.startswith(("http://", "https://")):
                result.entries.append(SitemapEntry(loc=candidate))
        if not result.entries:
            result.errors.append("not XML and contained no URLs")
        return result

    # resolve_entities=False and no_network=True block XXE / entity expansion:
    # sitemaps are untrusted input.
    parser = etree.XMLParser(
        resolve_entities=False, no_network=True, recover=True, huge_tree=False
    )
    try:
        root = etree.fromstring(content, parser=parser)
    except etree.XMLSyntaxError as exc:
        result.errors.append(f"XML syntax error: {exc}")
        return result
    if root is None:
        result.errors.append("sitemap could not be parsed")
        return result

    tag = etree.QName(root).localname if root.tag is not etree.Comment else ""
    if tag == "sitemapindex":
        result.is_index = True
        nodes = root.findall("sm:sitemap", namespaces=SITEMAP_NS) or root.findall("sitemap")
        for node in nodes:
            loc = _text(node, "loc")
            if loc:
                result.child_sitemaps.append(loc)
        if not result.child_sitemaps:
            result.errors.append("sitemap index contained no <loc> entries")
        return result

    nodes = root.findall("sm:url", namespaces=SITEMAP_NS) or root.findall("url")
    for node in nodes:
        loc = _text(node, "loc")
        if not loc:
            continue
        result.entries.append(
            SitemapEntry(
                loc=loc,
                lastmod=_text(node, "lastmod"),
                changefreq=_text(node, "changefreq"),
                priority=_text(node, "priority"),
            )
        )
    if not result.entries and tag not in ("urlset", "sitemapindex"):
        result.errors.append(f"unexpected sitemap root element <{tag}>")
    return result
