"""Discovery-only audit.

This module answers "what is on this site, and what are we allowed to do with
it?" It NEVER retains page content. For every URL it records only metadata:
canonical URL, HTTP status, content type, size, last-modified, title and a
section classification. Bodies are parsed in memory for links and then
discarded.

The audit requires the DISCOVER_METADATA capability. It cannot be used to
obtain content: :func:`run_discovery` has no code path that stores a body.
"""
from __future__ import annotations

import re
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

from bs4 import BeautifulSoup

from app.collectors.http_client import FetchResult, SafeHttpClient
from app.collectors.permissions import PermissionDecision, permission_gaps
from app.collectors.robots import RobotsFile, default_sitemap_candidates, parse_robots
from app.collectors.safety import RequestPolicy
from app.collectors.sections import SECTION_RULE_VERSION, rule_table
from app.collectors.sitemap import parse_sitemap
from app.collectors.urls import (
    InvalidUrlError,
    NormalisedUrl,
    classify_section,
    in_scope,
    is_same_site,
    normalise_url,
    registrable_domain,
)

# Paths worth surfacing to a human: the licence/terms position of a source
# cannot be inferred automatically, so the audit locates the documents and
# asks a person to read them.
POLICY_PATH_HINTS = (
    "disclaimer",
    "terms",
    "terms-of-use",
    "termsofuse",
    "copyright",
    "privacy",
    "policy",
    "legal",
    "about",
    "contact",
)

_TAMIL_RANGE = re.compile(r"[஀-௿]")


@dataclass
class DiscoveredUrl:
    """Metadata-only record of one discovered URL."""

    url: str
    canonical_url: str
    url_sha256: str
    domain: str
    path_depth: int
    discovery_depth: int
    status: str
    is_external: bool
    robots_allowed: bool | None = None
    discovered_via: str | None = None
    referrer_url: str | None = None
    section: str | None = None
    section_label: str | None = None
    inferred_category: str | None = None
    # Version of the rule table that produced the section above, so an old
    # classification can always be explained by the rules that made it.
    section_rule_version: str = SECTION_RULE_VERSION
    http_status: int | None = None
    content_type: str | None = None
    content_length: int | None = None
    last_modified: str | None = None
    etag: str | None = None
    sitemap_lastmod: str | None = None
    title: str | None = None
    detected_language: str | None = None
    redirect_chain: list[str] = field(default_factory=list)
    error_message: str | None = None
    extra: dict = field(default_factory=dict)


@dataclass
class DiscoveryError:
    url: str
    stage: str
    message: str


@dataclass
class DiscoveryResult:
    source_id: str | None
    base_url: str
    domain: str
    scope: str
    started_at: str
    finished_at: str | None = None
    robots: dict = field(default_factory=dict)
    sitemaps: list[dict] = field(default_factory=list)
    urls: list[DiscoveredUrl] = field(default_factory=list)
    external_domains: dict[str, int] = field(default_factory=dict)
    sections: dict[str, dict] = field(default_factory=dict)
    policy_documents: list[dict] = field(default_factory=list)
    errors: list[DiscoveryError] = field(default_factory=list)
    permission_gaps: list[str] = field(default_factory=list)
    content_retained: bool = False
    notes: list[str] = field(default_factory=list)

    def to_report(self) -> dict:
        """Serialise to the structured report stored on the ingestion job."""
        internal = [u for u in self.urls if not u.is_external]
        fetched = [u for u in internal if u.http_status is not None]
        disallowed = [u for u in self.urls if u.status == "robots_disallowed"]
        documents = [
            u for u in internal if (u.content_type or "").endswith("pdf") or u.extra.get("is_pdf")
        ]
        return {
            "base_url": self.base_url,
            "domain": self.domain,
            "scope": self.scope,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "content_retained": self.content_retained,
            # Classification provenance. Sections in this report are only
            # comparable with another report built by the same rule version.
            "section_rule_version": SECTION_RULE_VERSION,
            "robots": self.robots,
            "sitemaps": self.sitemaps,
            "summary": {
                "urls_discovered": len(self.urls),
                "internal_urls": len(internal),
                "external_urls": len(self.urls) - len(internal),
                "urls_with_metadata": len(fetched),
                "robots_disallowed": len(disallowed),
                "documents_detected": len(documents),
                "sections": len(self.sections),
                "external_domains": len(self.external_domains),
                "errors": len(self.errors),
            },
            "sections": self.sections,
            "section_rules": rule_table(),
            "external_domains": self.external_domains,
            "policy_documents": self.policy_documents,
            "permission_gaps": self.permission_gaps,
            "errors": [asdict(e) for e in self.errors],
            "notes": self.notes,
        }


def detect_language(html: str, soup: BeautifulSoup | None = None) -> str | None:
    """Coarse language detection: lang attribute first, then Tamil script.

    Script detection runs over the PARSED text rather than the raw markup, so
    Tamil served as HTML numeric entities -- common on older institutional
    portals -- is detected as well as UTF-8 Tamil.
    """
    if soup is not None:
        html_tag = soup.find("html")
        if html_tag is not None:
            lang = html_tag.get("lang") or html_tag.get("xml:lang")
            if lang:
                return str(lang).strip().lower()[:16]
        if _TAMIL_RANGE.search(soup.get_text(" ", strip=True)):
            return "ta"
    if _TAMIL_RANGE.search(html):
        return "ta"
    return None


def _extract_links(html: str, base_url: str) -> tuple[str | None, list[str], str | None]:
    """Return (title, absolute links, detected language). Content is dropped."""
    soup = BeautifulSoup(html, "lxml")
    title = soup.title.string.strip()[:500] if soup.title and soup.title.string else None
    links: list[str] = []
    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:", "data:")):
            continue
        links.append(href)
    for frame in soup.find_all(["frame", "iframe"], src=True):
        links.append(str(frame["src"]).strip())
    language = detect_language(html, soup)
    return title, links, language


def fetch_robots(client: SafeHttpClient, base_url: str) -> RobotsFile:
    parts = normalise_url(base_url)
    robots_url = f"{parts.scheme}://{parts.host}/robots.txt"
    result = client.fetch(robots_url, retain_content=True, max_bytes=512 * 1024)
    if result.error:
        robots = RobotsFile(url=robots_url, fetched=False)
        robots.parse_errors.append(result.error)
        return robots
    if result.status_code != 200:
        return RobotsFile(url=robots_url, fetched=True, http_status=result.status_code)
    text = result.content.decode("utf-8", errors="replace")
    return parse_robots(text, url=robots_url, http_status=result.status_code)


def run_discovery(
    *,
    base_url: str,
    scope: str,
    max_depth: int,
    max_urls: int,
    permission: PermissionDecision,
    permission_status,
    client: SafeHttpClient | None = None,
    policy: RequestPolicy | None = None,
    scope_paths: list[str] | None = None,
    source_id: str | None = None,
    delay_seconds: float | None = None,
) -> DiscoveryResult:
    """Run a discovery-only audit.

    Args:
        permission: Decision for ``Capability.DISCOVER_METADATA``. A denied
            decision short-circuits the audit before any network request.
    """
    seed = normalise_url(base_url)
    domain = registrable_domain(seed.host)
    started = datetime.now(UTC).isoformat()

    result = DiscoveryResult(
        source_id=source_id,
        base_url=seed.canonical,
        domain=domain,
        scope=scope,
        started_at=started,
        permission_gaps=permission_gaps(permission_status),
    )
    result.notes.append(
        "Discovery records URL metadata only. No page content, tables, PDFs or "
        "images are retained by this operation."
    )

    if not permission.allowed:
        result.finished_at = datetime.now(UTC).isoformat()
        result.errors.append(
            DiscoveryError(url=seed.canonical, stage="permission_gate", message=permission.reason)
        )
        result.notes.append("Audit aborted: metadata discovery is not authorised.")
        return result

    owned_client = client is None
    if client is None:
        request_policy = policy or RequestPolicy(allowed_domains={domain})
        client = SafeHttpClient(request_policy, delay_seconds=delay_seconds)

    try:
        # --- 1. robots.txt -------------------------------------------------
        robots = fetch_robots(client, seed.canonical)
        result.robots = {
            "url": robots.url,
            "fetched": robots.fetched,
            "http_status": robots.http_status,
            "exists": robots.exists,
            "sitemaps_declared": list(robots.sitemaps),
            "groups": [
                {
                    "user_agents": g.user_agents,
                    "allow": g.allow,
                    "disallow": g.disallow,
                    "crawl_delay": g.crawl_delay,
                }
                for g in robots.groups
            ],
            "crawl_delay_for_us": robots.crawl_delay_for(client.user_agent),
            "parse_errors": robots.parse_errors,
            "interpretation": (
                "robots.txt governs crawling only. It is not a copyright licence "
                "and does not authorise extraction or redistribution."
            ),
        }
        if not robots.exists:
            result.notes.append(
                "No usable robots.txt was found. Absence of robots.txt is not "
                "permission; treat crawl scope conservatively."
            )
        crawl_delay = robots.crawl_delay_for(client.user_agent)
        if crawl_delay and crawl_delay > client.delay_seconds:
            client.delay_seconds = crawl_delay
            result.notes.append(
                f"Honouring the robots.txt crawl-delay of {crawl_delay}s."
            )

        # --- 2. sitemaps ---------------------------------------------------
        seeds_from_sitemap: list[tuple[NormalisedUrl, str | None]] = []
        candidates = list(robots.sitemaps) or default_sitemap_candidates(seed.canonical)
        probed: set[str] = set()
        queue_sitemaps = deque(candidates)
        while queue_sitemaps and len(probed) < 25:
            sitemap_url = queue_sitemaps.popleft()
            if sitemap_url in probed:
                continue
            probed.add(sitemap_url)
            fetched = client.fetch(sitemap_url, retain_content=True, max_bytes=8 * 1024 * 1024)
            record = {
                "url": sitemap_url,
                "declared_in_robots": sitemap_url in robots.sitemaps,
                "http_status": fetched.status_code,
                "error": fetched.error,
                "entry_count": 0,
                "is_index": False,
            }
            if fetched.error or fetched.status_code != 200:
                if fetched.error:
                    result.errors.append(
                        DiscoveryError(url=sitemap_url, stage="sitemap", message=fetched.error)
                    )
                result.sitemaps.append(record)
                continue
            parsed = parse_sitemap(fetched.content, url=sitemap_url)
            record["is_index"] = parsed.is_index
            record["entry_count"] = len(parsed.entries)
            record["child_sitemaps"] = list(parsed.child_sitemaps)
            record["errors"] = parsed.errors
            result.sitemaps.append(record)
            for child in parsed.child_sitemaps:
                queue_sitemaps.append(child)
            for entry in parsed.entries:
                try:
                    normalised = normalise_url(entry.loc)
                except InvalidUrlError as exc:
                    result.errors.append(
                        DiscoveryError(url=entry.loc, stage="sitemap_url", message=str(exc))
                    )
                    continue
                seeds_from_sitemap.append((normalised, entry.lastmod))

        # --- 3. breadth-first metadata walk --------------------------------
        seen: set[str] = set()
        records: dict[str, DiscoveredUrl] = {}
        queue: deque[tuple[NormalisedUrl, int, str | None, str, str | None]] = deque()
        queue.append((seed, 0, None, "seed", None))
        for normalised, lastmod in seeds_from_sitemap:
            queue.append((normalised, 0, None, "sitemap", lastmod))

        while queue and len(records) < max_urls:
            normalised, depth, referrer, via, lastmod = queue.popleft()
            key = normalised.canonical
            if key in seen:
                continue
            seen.add(key)

            external = not is_same_site(normalised.host, domain)
            section, label, category = classify_section(normalised)
            record = DiscoveredUrl(
                url=normalised.canonical,
                canonical_url=normalised.canonical,
                url_sha256=normalised.sha256,
                domain=normalised.host,
                path_depth=normalised.path_depth,
                discovery_depth=depth,
                status="discovered",
                is_external=external,
                discovered_via=via,
                referrer_url=referrer,
                section=section,
                section_label=label,
                inferred_category=category,
                section_rule_version=SECTION_RULE_VERSION,
                sitemap_lastmod=lastmod,
            )

            if external:
                # External domains are catalogued as CANDIDATES for separate
                # source registration. They are never fetched by this job.
                record.status = "external"
                record.extra["note"] = (
                    "External domain. Requires its own source registration and "
                    "its own permission record before any collection."
                )
                host_domain = registrable_domain(normalised.host)
                result.external_domains[host_domain] = (
                    result.external_domains.get(host_domain, 0) + 1
                )
                records[key] = record
                continue

            if not in_scope(
                normalised,
                registered_domain=domain,
                scope=scope,
                seed_path=seed.path,
                scope_paths=scope_paths,
            ):
                record.status = "out_of_scope"
                records[key] = record
                continue

            allowed = robots.is_allowed(normalised.path, client.user_agent)
            record.robots_allowed = allowed
            if not allowed:
                record.status = "robots_disallowed"
                record.extra["note"] = "Excluded by robots.txt; not fetched."
                records[key] = record
                continue

            if any(hint in normalised.path.lower() for hint in POLICY_PATH_HINTS):
                result.policy_documents.append(
                    {
                        "url": normalised.canonical,
                        "section": section,
                        "requires_human_reading": True,
                        "note": (
                            "Disclaimer/terms/copyright page located. A person must "
                            "read this and record the licence position before any "
                            "extraction permission is granted."
                        ),
                    }
                )

            # Metadata-only fetch. retain_content=True is required to parse
            # links, but nothing is written to storage or the database.
            fetched = client.fetch(normalised.canonical, retain_content=True)
            _apply_http_metadata(record, fetched)

            if fetched.error:
                record.status = "error"
                record.error_message = fetched.error
                result.errors.append(
                    DiscoveryError(url=normalised.canonical, stage="fetch", message=fetched.error)
                )
                records[key] = record
                continue

            content_type = fetched.content_type or ""
            if "xml" in content_type and "html" not in content_type:
                # An XML feed or sitemap. Metadata is recorded; it is not run
                # through the HTML parser, and its entries are discovered via
                # the sitemap stage rather than by link extraction.
                record.extra["is_xml"] = True
            elif "pdf" in content_type:
                record.extra["is_pdf"] = True
                record.extra["note"] = (
                    "PDF located. The document is NOT downloaded or retained "
                    "during a discovery audit."
                )
            elif "html" in content_type:
                html = fetched.content.decode("utf-8", errors="replace")
                try:
                    title, links, language = _extract_links(html, normalised.canonical)
                except Exception as exc:
                    result.errors.append(
                        DiscoveryError(
                            url=normalised.canonical,
                            stage="parse",
                            message=f"{type(exc).__name__}: {exc}",
                        )
                    )
                    title, links, language = None, [], None
                record.title = title
                record.detected_language = language
                del html  # the body is explicitly discarded

                if depth < max_depth:
                    for href in links:
                        try:
                            child = normalise_url(href, base=normalised.canonical)
                        except InvalidUrlError:
                            continue  # non-HTTP schemes and malformed links
                        if child.canonical not in seen:
                            queue.append(
                                (child, depth + 1, normalised.canonical, "link", None)
                            )

            records[key] = record

        if queue:
            result.notes.append(
                f"Stopped at the {max_urls}-URL limit for this audit; "
                f"{len(queue)} queued URLs were not visited."
            )

        result.urls = list(records.values())
        result.sections = _summarise_sections(result.urls)
    finally:
        if owned_client:
            client.close()

    result.finished_at = datetime.now(UTC).isoformat()
    return result


def _apply_http_metadata(record: DiscoveredUrl, fetched: FetchResult) -> None:
    record.http_status = fetched.status_code
    record.redirect_chain = list(fetched.redirect_chain)
    if fetched.final_url and fetched.final_url != record.canonical_url:
        record.extra["final_url"] = fetched.final_url
    headers = fetched.headers
    record.content_type = fetched.content_type
    length = headers.get("content-length")
    if length and length.isdigit():
        record.content_length = int(length)
    elif fetched.content:
        record.content_length = len(fetched.content)
    record.last_modified = headers.get("last-modified")
    record.etag = headers.get("etag")
    if fetched.truncated:
        record.extra["truncated"] = True


def _summarise_sections(urls: list[DiscoveredUrl]) -> dict[str, dict]:
    sections: dict[str, dict] = {}
    for url in urls:
        if url.is_external:
            continue
        key = url.section or "(root)"
        bucket = sections.setdefault(
            key,
            {
                "label": url.section_label or key,
                "inferred_category": url.inferred_category,
                "url_count": 0,
                "documents": 0,
                "robots_disallowed": 0,
                "errors": 0,
                "languages": {},
            },
        )
        bucket["url_count"] += 1
        if url.extra.get("is_pdf"):
            bucket["documents"] += 1
        if url.status == "robots_disallowed":
            bucket["robots_disallowed"] += 1
        if url.status == "error":
            bucket["errors"] += 1
        if url.detected_language:
            langs = bucket["languages"]
            langs[url.detected_language] = langs.get(url.detected_language, 0) + 1
    return dict(sorted(sections.items(), key=lambda kv: -kv[1]["url_count"]))
