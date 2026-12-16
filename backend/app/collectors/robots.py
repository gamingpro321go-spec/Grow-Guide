"""robots.txt parsing.

Note on scope: robots.txt governs CRAWLING only. A permissive robots.txt is
not a copyright licence and never unlocks extraction or redistribution --
that is decided solely by app.collectors.permissions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit


@dataclass
class RobotsGroup:
    user_agents: list[str] = field(default_factory=list)
    allow: list[str] = field(default_factory=list)
    disallow: list[str] = field(default_factory=list)
    crawl_delay: float | None = None


@dataclass
class RobotsFile:
    """Parsed robots.txt."""

    url: str
    fetched: bool = False
    http_status: int | None = None
    raw_text: str | None = None
    groups: list[RobotsGroup] = field(default_factory=list)
    sitemaps: list[str] = field(default_factory=list)
    parse_errors: list[str] = field(default_factory=list)

    @property
    def exists(self) -> bool:
        return self.fetched and self.http_status == 200

    def groups_for(self, user_agent: str) -> list[RobotsGroup]:
        """Groups applying to ``user_agent``, preferring a specific match."""
        agent = user_agent.lower()
        specific = [
            g
            for g in self.groups
            if any(ua != "*" and ua in agent for ua in (u.lower() for u in g.user_agents))
        ]
        if specific:
            return specific
        return [g for g in self.groups if any(u.strip() == "*" for u in g.user_agents)]

    def crawl_delay_for(self, user_agent: str) -> float | None:
        delays = [g.crawl_delay for g in self.groups_for(user_agent) if g.crawl_delay is not None]
        return max(delays) if delays else None

    def is_allowed(self, path: str, user_agent: str) -> bool:
        """Standard longest-match rule, with Allow winning ties.

        A missing or unfetchable robots.txt is treated as *not* granting
        anything implicitly; the caller decides. Here, no matching rule means
        the path is not disallowed.
        """
        groups = self.groups_for(user_agent)
        if not groups:
            return True

        best_allow = -1
        best_disallow = -1
        for group in groups:
            for rule in group.allow:
                if _matches(rule, path):
                    best_allow = max(best_allow, len(rule))
            for rule in group.disallow:
                if rule == "":
                    # "Disallow:" with an empty value means allow everything.
                    continue
                if _matches(rule, path):
                    best_disallow = max(best_disallow, len(rule))

        if best_disallow == -1:
            return True
        return best_allow >= best_disallow


def _matches(rule: str, path: str) -> bool:
    """Match a robots path rule, supporting ``*`` and ``$``."""
    if not rule:
        return False
    path = unquote(path) or "/"
    rule = unquote(rule)
    if "*" not in rule and "$" not in rule:
        return path.startswith(rule)
    anchored_end = rule.endswith("$")
    body = rule[:-1] if anchored_end else rule
    pattern = "".join(".*" if ch == "*" else re.escape(ch) for ch in body)
    regex = f"^{pattern}{'$' if anchored_end else ''}"
    try:
        return re.search(regex, path) is not None
    except re.error:
        return False


def parse_robots(text: str, *, url: str = "", http_status: int | None = 200) -> RobotsFile:
    """Parse robots.txt content into groups, sitemaps and errors."""
    robots = RobotsFile(url=url, fetched=True, http_status=http_status, raw_text=text)
    current: RobotsGroup | None = None
    expecting_agent = False

    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" not in line:
            robots.parse_errors.append(f"line {lineno}: missing ':' separator")
            continue
        field_name, _, value = line.partition(":")
        key = field_name.strip().lower()
        value = value.strip()

        if key == "user-agent":
            if current is None or not expecting_agent:
                current = RobotsGroup()
                robots.groups.append(current)
                expecting_agent = True
            current.user_agents.append(value)
            continue

        expecting_agent = False
        if key == "sitemap":
            if value:
                robots.sitemaps.append(value)
            continue
        if current is None:
            robots.parse_errors.append(f"line {lineno}: '{key}' outside a user-agent group")
            continue
        if key == "allow":
            current.allow.append(value)
        elif key == "disallow":
            current.disallow.append(value)
        elif key == "crawl-delay":
            try:
                current.crawl_delay = float(value)
            except ValueError:
                robots.parse_errors.append(f"line {lineno}: invalid crawl-delay {value!r}")
        # Unknown directives are ignored, per the robots specification.

    return robots


def default_sitemap_candidates(base_url: str) -> list[str]:
    """Conventional sitemap locations to probe when robots.txt lists none."""
    parts = urlsplit(base_url)
    root = f"{parts.scheme}://{parts.netloc}"
    return [
        f"{root}/sitemap.xml",
        f"{root}/sitemap_index.xml",
        f"{root}/sitemap-index.xml",
        f"{root}/sitemap.xml.gz",
    ]
