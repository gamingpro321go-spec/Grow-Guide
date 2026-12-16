"""robots.txt and sitemap parsing."""
from __future__ import annotations

import gzip

import pytest

from app.collectors.robots import default_sitemap_candidates, parse_robots
from app.collectors.sitemap import parse_sitemap

AGENT = "GrowGuideFoundryBot/0.1"

ROBOTS = """
# TNAU-style robots file
User-agent: *
Disallow: /admin/
Disallow: /cgi-bin/
Allow: /admin/public/
Crawl-delay: 2

User-agent: BadBot
Disallow: /

Sitemap: https://agritech.tnau.ac.in/sitemap.xml
Sitemap: https://agritech.tnau.ac.in/sitemap_ta.xml
"""


class TestRobotsParsing:
    def test_groups_and_sitemaps(self) -> None:
        robots = parse_robots(ROBOTS, url="https://agritech.tnau.ac.in/robots.txt")
        assert robots.exists
        assert len(robots.groups) == 2
        assert robots.sitemaps == [
            "https://agritech.tnau.ac.in/sitemap.xml",
            "https://agritech.tnau.ac.in/sitemap_ta.xml",
        ]
        assert robots.crawl_delay_for(AGENT) == 2.0

    @pytest.mark.parametrize(
        ("path", "allowed"),
        [
            ("/", True),
            ("/agriculture/crops.html", True),
            ("/admin/", False),
            ("/admin/settings", False),
            ("/admin/public/notice.html", True),  # longer Allow wins
            ("/cgi-bin/search", False),
        ],
    )
    def test_allow_disallow_rules(self, path: str, allowed: bool) -> None:
        robots = parse_robots(ROBOTS)
        assert robots.is_allowed(path, AGENT) is allowed

    def test_specific_agent_group_takes_precedence(self) -> None:
        robots = parse_robots(ROBOTS)
        assert robots.is_allowed("/agriculture", "BadBot/1.0") is False
        assert robots.is_allowed("/agriculture", AGENT) is True

    def test_wildcard_and_anchor_patterns(self) -> None:
        robots = parse_robots(
            "User-agent: *\nDisallow: /*.pdf$\nDisallow: /private*/data\n"
        )
        assert robots.is_allowed("/docs/guide.pdf", AGENT) is False
        assert robots.is_allowed("/docs/guide.pdf?x=1", AGENT) is True  # $ anchors the end
        assert robots.is_allowed("/private1/data", AGENT) is False
        assert robots.is_allowed("/public/data", AGENT) is True

    def test_empty_disallow_means_allow_all(self) -> None:
        robots = parse_robots("User-agent: *\nDisallow:\n")
        assert robots.is_allowed("/anything", AGENT) is True

    def test_missing_robots_is_not_permission(self) -> None:
        # A 404 robots.txt yields exists=False; the caller must not read that
        # as a grant of anything.
        robots = parse_robots("", url="https://x.test/robots.txt", http_status=404)
        assert robots.exists is False

    def test_malformed_lines_are_reported_not_fatal(self) -> None:
        robots = parse_robots("User-agent: *\nthis is not a directive\nDisallow: /x\n")
        assert robots.parse_errors
        assert robots.is_allowed("/x", AGENT) is False

    def test_directive_before_any_user_agent_is_flagged(self) -> None:
        robots = parse_robots("Disallow: /x\nUser-agent: *\nDisallow: /y\n")
        assert any("outside a user-agent group" in e for e in robots.parse_errors)

    def test_default_sitemap_candidates(self) -> None:
        candidates = default_sitemap_candidates("https://agritech.tnau.ac.in/crops")
        assert "https://agritech.tnau.ac.in/sitemap.xml" in candidates


URLSET = b"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>https://agritech.tnau.ac.in/agriculture/</loc>
    <lastmod>2024-03-01</lastmod>
  </url>
  <url><loc>https://agritech.tnau.ac.in/horticulture/</loc></url>
</urlset>
"""

INDEX = b"""<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://agritech.tnau.ac.in/sitemap-1.xml</loc></sitemap>
</sitemapindex>
"""


class TestSitemapParsing:
    def test_urlset(self) -> None:
        parsed = parse_sitemap(URLSET)
        assert not parsed.is_index
        assert len(parsed.entries) == 2
        assert parsed.entries[0].lastmod == "2024-03-01"

    def test_sitemap_index(self) -> None:
        parsed = parse_sitemap(INDEX)
        assert parsed.is_index
        assert parsed.child_sitemaps == ["https://agritech.tnau.ac.in/sitemap-1.xml"]

    def test_gzipped_sitemap(self) -> None:
        parsed = parse_sitemap(gzip.compress(URLSET))
        assert len(parsed.entries) == 2

    def test_plain_text_sitemap(self) -> None:
        parsed = parse_sitemap(
            b"https://agritech.tnau.ac.in/a\nhttps://agritech.tnau.ac.in/b\n"
        )
        assert [e.loc for e in parsed.entries] == [
            "https://agritech.tnau.ac.in/a",
            "https://agritech.tnau.ac.in/b",
        ]

    def test_sitemap_without_namespace(self) -> None:
        parsed = parse_sitemap(b"<urlset><url><loc>https://x.test/a</loc></url></urlset>")
        assert [e.loc for e in parsed.entries] == ["https://x.test/a"]

    def test_empty_sitemap_reports_an_error(self) -> None:
        assert parse_sitemap(b"").errors

    def test_xxe_entity_is_not_expanded(self) -> None:
        # Sitemaps are untrusted input: an external entity must never be read.
        malicious = (
            b'<?xml version="1.0"?>'
            b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            b"<urlset><url><loc>&xxe;</loc></url></urlset>"
        )
        parsed = parse_sitemap(malicious)
        assert all("root:" not in (e.loc or "") for e in parsed.entries)
