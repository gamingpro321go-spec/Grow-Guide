"""Manual and bulk URL intake.

This is the operator's entry point for "here are the URLs I want collected".
It accepts a pasted list, a CSV column or a newline-separated file, validates
every entry, and records the in-scope ones as ``SourcePage`` rows.

Two properties matter and are enforced here rather than left to the caller:

* **Nothing is fetched.** Intake writes URL metadata only, exactly like a
  discovery audit. It is therefore safe to run against a source with no
  permission at all -- the recorded rows simply say what is known to exist.
* **Nothing escapes the source.** A URL whose host is not covered by the
  registered source's domain is recorded as ``EXTERNAL`` and never becomes a
  collection target; a URL outside the configured scope is recorded as
  ``OUT_OF_SCOPE``. Neither is silently dropped, because an operator needs to
  see why a URL they supplied was not accepted.
"""
from __future__ import annotations

import csv
import io
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collectors.sections import classify_section
from app.collectors.urls import (
    InvalidUrlError,
    is_same_site,
    normalise_url,
    registrable_domain,
)
from app.database.models import (
    KnowledgeSource,
    PageDiscoveryStatus,
    SourcePage,
    User,
)
from app.services import audit

#: Hard ceiling on one intake request. Large imports should be split, so an
#: operator gets a reviewable report rather than a wall of rows.
MAX_URLS_PER_REQUEST = 5_000

#: Column names recognised when a CSV is pasted instead of a plain list.
_URL_COLUMNS = ("url", "link", "href", "address", "location")


@dataclass
class UrlVerdict:
    """What happened to one supplied URL, and why."""

    submitted: str
    outcome: str  # accepted | already_known | external | out_of_scope | invalid | duplicate
    canonical_url: str | None = None
    domain: str | None = None
    section: str | None = None
    reason: str | None = None
    page_id: str | None = None


@dataclass
class IntakeResult:
    source_id: str
    source_name: str
    submitted_count: int
    accepted: int = 0
    already_known: int = 0
    external: int = 0
    out_of_scope: int = 0
    invalid: int = 0
    duplicate_in_batch: int = 0
    external_domains: dict[str, int] = field(default_factory=dict)
    verdicts: list[UrlVerdict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "source_id": self.source_id,
            "source_name": self.source_name,
            "submitted_count": self.submitted_count,
            "accepted": self.accepted,
            "already_known": self.already_known,
            "external": self.external,
            "out_of_scope": self.out_of_scope,
            "invalid": self.invalid,
            "duplicate_in_batch": self.duplicate_in_batch,
            "external_domains": self.external_domains,
            "verdicts": [asdict(v) for v in self.verdicts],
            "notes": self.notes,
        }


def parse_url_text(raw: str) -> list[str]:
    """Extract URLs from pasted text, a newline list or CSV content.

    CSV is detected by the presence of a recognised URL column in the header.
    Anything else is treated as one URL per line, which also covers a
    single-column CSV with no header.
    """
    if not raw or not raw.strip():
        return []

    text = raw.replace("\r\n", "\n").replace("\r", "\n")

    # Try CSV first, but only trust it when a URL-ish header is present --
    # otherwise a plain list of URLs containing commas would be mangled.
    first_line = text.split("\n", 1)[0]
    if "," in first_line or ";" in first_line:
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
            reader = csv.DictReader(io.StringIO(text), dialect=dialect)
            fieldnames = [(f or "").strip().lower() for f in (reader.fieldnames or [])]
            column = next((c for c in _URL_COLUMNS if c in fieldnames), None)
            if column is not None:
                index = fieldnames.index(column)
                found: list[str] = []
                for row in reader:
                    key = (reader.fieldnames or [])[index]
                    value = (row.get(key) or "").strip()
                    if value:
                        found.append(value)
                return found
        except (csv.Error, StopIteration, IndexError):
            pass  # fall through to line-based parsing

    urls: list[str] = []
    for line in text.split("\n"):
        candidate = line.strip().strip(",;")
        if not candidate or candidate.startswith("#"):
            continue
        # Tolerate "title,url" rows by taking the first http(s) token.
        if "," in candidate and not candidate.lower().startswith(("http://", "https://")):
            parts = [p.strip() for p in candidate.split(",")]
            candidate = next(
                (p for p in parts if p.lower().startswith(("http://", "https://"))),
                parts[-1],
            )
        urls.append(candidate)
    return urls


def _looks_like_a_url(candidate: str) -> str | None:
    """Reject entries that are not URLs before relative resolution.

    Relative resolution is wanted -- an operator pasting ``/agriculture/x.html``
    means a page on the registered source. But resolving an arbitrary string
    against the base URL would silently turn a stray note or a spreadsheet
    header into an accepted page, so an entry must either carry an http(s)
    scheme or begin with a path separator, and must contain no whitespace.

    Returns a reason when the entry should be rejected, or ``None`` when it may
    proceed to full URL validation.
    """
    if any(ch.isspace() for ch in candidate):
        return "Contains whitespace; this does not look like a URL."
    lowered = candidate.lower()
    if lowered.startswith(("http://", "https://")):
        return None
    if candidate.startswith(("/", "./", "../")):
        return None
    if "://" in candidate:
        # Some other scheme. normalise_url will name it precisely.
        return None
    return (
        "No http(s) scheme and not a path. Supply a full URL, or a path "
        "beginning with '/' to resolve against the source's base URL."
    )


def intake_urls(
    db: Session,
    *,
    source: KnowledgeSource,
    urls: list[str],
    actor: audit.Actor | User | None = None,
    job_id: uuid.UUID | None = None,
) -> IntakeResult:
    """Record supplied URLs against a source. Fetches nothing.

    Returns a per-URL verdict so an operator can see exactly which entries
    were accepted and why the rest were not.
    """
    if len(urls) > MAX_URLS_PER_REQUEST:
        raise ValueError(
            f"{len(urls)} URLs exceeds the {MAX_URLS_PER_REQUEST} limit for one "
            "request. Split the list into smaller batches."
        )

    result = IntakeResult(
        source_id=str(source.id),
        source_name=source.name,
        submitted_count=len(urls),
    )
    result.notes.append(
        "URL intake records metadata only. No page was fetched, and no content "
        "was retained, regardless of the source's permission status."
    )

    domain = source.domain
    seed = normalise_url(source.base_url)
    scope = (
        source.collection_scope.value
        if hasattr(source.collection_scope, "value")
        else str(source.collection_scope)
    )

    existing: dict[str, SourcePage] = {
        page.canonical_url: page
        for page in db.scalars(select(SourcePage).where(SourcePage.source_id == source.id))
    }
    seen_in_batch: set[str] = set()

    for submitted in urls:
        rejection = _looks_like_a_url(submitted.strip())
        if rejection is not None:
            result.invalid += 1
            result.verdicts.append(
                UrlVerdict(submitted=submitted, outcome="invalid", reason=rejection)
            )
            continue

        try:
            parsed = normalise_url(submitted, base=source.base_url)
        except InvalidUrlError as exc:
            result.invalid += 1
            result.verdicts.append(
                UrlVerdict(submitted=submitted, outcome="invalid", reason=str(exc))
            )
            continue

        canonical = parsed.canonical

        if canonical in seen_in_batch:
            result.duplicate_in_batch += 1
            result.verdicts.append(
                UrlVerdict(
                    submitted=submitted,
                    outcome="duplicate",
                    canonical_url=canonical,
                    reason="Appears more than once in this batch; recorded once.",
                )
            )
            continue
        seen_in_batch.add(canonical)

        if not is_same_site(parsed.host, domain):
            external_domain = registrable_domain(parsed.host)
            result.external += 1
            result.external_domains[external_domain] = (
                result.external_domains.get(external_domain, 0) + 1
            )
            result.verdicts.append(
                UrlVerdict(
                    submitted=submitted,
                    outcome="external",
                    canonical_url=canonical,
                    domain=external_domain,
                    reason=(
                        f"Host is outside {domain}. Register {external_domain} as its "
                        "own source, with its own permission record, before "
                        "collecting from it."
                    ),
                )
            )
            continue

        # Scope is advisory for a manually supplied URL: the operator has named
        # this page deliberately. It is recorded, but flagged so a later widening
        # of the configured scope is a conscious decision.
        in_configured_scope = True
        if scope == "single_page":
            in_configured_scope = parsed.path.rstrip("/") == seed.path.rstrip("/")
        elif scope == "selected_section":
            prefixes = [p for p in (source.scope_paths or []) if p] or [seed.path]
            in_configured_scope = any(
                parsed.path.startswith(p.rstrip("/") or "/") for p in prefixes
            )

        section, label, category = classify_section(parsed)

        page = existing.get(canonical)
        if page is not None:
            result.already_known += 1
            result.verdicts.append(
                UrlVerdict(
                    submitted=submitted,
                    outcome="already_known",
                    canonical_url=canonical,
                    domain=parsed.host,
                    section=section,
                    page_id=str(page.id),
                    reason="Already in the inventory; not duplicated.",
                )
            )
            continue

        page = SourcePage(
            source_id=source.id,
            job_id=job_id,
            url=parsed.canonical,
            canonical_url=canonical,
            url_sha256=parsed.sha256,
            domain=parsed.host,
            path_depth=parsed.path_depth,
            discovery_depth=0,
            status=PageDiscoveryStatus.DISCOVERED,
            is_external=False,
            discovered_via="manual",
            section=section,
            section_label=label,
            inferred_category=category,
            extra={
                "intake": "manual",
                "submitted_as": submitted,
                "in_configured_scope": in_configured_scope,
                "recorded_at": datetime.now(UTC).isoformat(),
            },
        )
        db.add(page)
        db.flush()
        existing[canonical] = page

        if in_configured_scope:
            result.accepted += 1
            outcome = "accepted"
            reason = None
        else:
            result.out_of_scope += 1
            outcome = "out_of_scope"
            reason = (
                f"Outside the source's configured {scope.replace('_', ' ')} scope. "
                "Recorded because you supplied it explicitly; widen the scope to "
                "include it in automated discovery."
            )
        result.verdicts.append(
            UrlVerdict(
                submitted=submitted,
                outcome=outcome,
                canonical_url=canonical,
                domain=parsed.host,
                section=section,
                page_id=str(page.id),
                reason=reason,
            )
        )

    if result.external:
        result.notes.append(
            f"{result.external} URL(s) belong to {len(result.external_domains)} other "
            "domain(s) and were not added as collection targets."
        )
    if result.out_of_scope:
        result.notes.append(
            f"{result.out_of_scope} URL(s) sit outside the configured scope. They are "
            "recorded and can be fetched individually once permission allows."
        )

    audit.record(
        db,
        action="source.urls_submitted",
        actor=actor,
        actor_default=audit.system_actor("url-intake"),
        entity_type="knowledge_source",
        entity_id=source.id,
        summary=(
            f"{result.accepted} URL(s) added to {source.name} "
            f"({result.already_known} already known, {result.external} external, "
            f"{result.invalid} invalid)"
        ),
        payload={
            "submitted": result.submitted_count,
            "accepted": result.accepted,
            "already_known": result.already_known,
            "external": result.external,
            "out_of_scope": result.out_of_scope,
            "invalid": result.invalid,
            "duplicate_in_batch": result.duplicate_in_batch,
            "external_domains": result.external_domains,
        },
    )
    db.flush()
    return result
