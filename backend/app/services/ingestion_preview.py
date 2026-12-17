"""Ingestion preview: what would happen if collection were authorised.

Answers, for one source and without fetching anything:

* which URLs are known, and how they were found;
* what document types they appear to be;
* which are supported by the extraction engine, and which would need OCR;
* which are already duplicates;
* which previously failed;
* which are ready to process right now;
* and precisely what is blocking the rest.

Everything here is derived from recorded metadata. A URL's type is inferred
from its extension and any content-type observed during discovery, so the
report says "appears to be" rather than asserting what a file is -- the real
type is only known once the bytes are read, which requires permission.
"""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collectors.permissions import Capability, permission_gaps
from app.database.models import (
    DocumentStatus,
    KnowledgeSource,
    SourceDocument,
    SourcePage,
)
from app.extractors import IMAGE_MEDIA_TYPES, SUPPORTED_MEDIA_TYPES
from app.extractors.ocr import ocr_status
from app.services.sources import check_capability

#: Extension -> media type, for URLs whose type was never observed over HTTP.
EXTENSION_MEDIA_TYPES: dict[str, str] = {
    "html": "text/html",
    "htm": "text/html",
    "xhtml": "application/xhtml+xml",
    "php": "text/html",
    "asp": "text/html",
    "aspx": "text/html",
    "jsp": "text/html",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel",
    "csv": "text/csv",
    "tsv": "text/tab-separated-values",
    "txt": "text/plain",
    "md": "text/markdown",
    "markdown": "text/markdown",
    "json": "application/json",
    "jsonl": "application/x-ndjson",
    "ndjson": "application/x-ndjson",
    "xml": "application/xml",
    "rss": "application/rss+xml",
    "atom": "application/atom+xml",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "tif": "image/tiff",
    "tiff": "image/tiff",
    "webp": "image/webp",
}

#: Types whose text layer is frequently absent, so OCR may be required. This is
#: a possibility flagged for the operator, not a determination.
MAY_NEED_OCR: frozenset[str] = frozenset({"application/pdf"}) | IMAGE_MEDIA_TYPES

#: Formats the platform cannot extract today. Listed explicitly so the report
#: says "unsupported" rather than quietly omitting them.
KNOWN_UNSUPPORTED: frozenset[str] = frozenset(
    {"application/msword", "application/vnd.ms-excel"}
)


@dataclass
class FormatBucket:
    media_type: str
    count: int
    supported: bool
    may_need_ocr: bool
    note: str | None = None


@dataclass
class PreviewResult:
    source_id: str
    source_name: str
    domain: str
    permission_status: str

    urls_total: int = 0
    urls_internal: int = 0
    urls_external: int = 0
    by_discovery_method: dict[str, int] = field(default_factory=dict)
    by_page_status: dict[str, int] = field(default_factory=dict)
    by_section: dict[str, int] = field(default_factory=dict)

    formats: list[FormatBucket] = field(default_factory=list)
    supported_count: int = 0
    unsupported_count: int = 0
    unknown_type_count: int = 0
    may_need_ocr_count: int = 0
    image_count: int = 0

    documents_registered: int = 0
    documents_by_status: dict[str, int] = field(default_factory=dict)
    duplicates_detected: int = 0
    failed_count: int = 0
    ready_to_process: int = 0
    awaiting_review: int = 0

    can_discover: bool = False
    can_fetch: bool = False
    permission_blockers: list[str] = field(default_factory=list)
    ocr_available: bool = False
    ocr_detail: str | None = None
    next_actions: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        data = asdict(self)
        data["formats"] = [asdict(f) for f in self.formats]
        return data


def _media_type_for(page: SourcePage) -> str | None:
    """Best available type for a page. Observed content-type wins."""
    if page.content_type:
        return page.content_type.split(";")[0].strip().lower() or None
    url = page.canonical_url.split("?", 1)[0].rstrip("/")
    last = url.rsplit("/", 1)[-1]
    if "." in last:
        return EXTENSION_MEDIA_TYPES.get(last.rsplit(".", 1)[-1].lower())
    # A path with no extension on an HTTP source is almost always a page, but
    # we do not assert that: it is reported as unknown until observed.
    return None


def _ocr_status() -> tuple[bool, str | None]:
    """Whether OCR can actually run on this host, asked of the engine itself."""
    status = ocr_status()
    detail = status.get("reason") or f"engine: {status.get('engine')}"
    return bool(status.get("available")), detail


def build_preview(
    db: Session, *, source: KnowledgeSource, sample_limit: int = 0
) -> PreviewResult:
    """Build the ingestion preview for one source."""
    result = PreviewResult(
        source_id=str(source.id),
        source_name=source.name,
        domain=source.domain,
        permission_status=source.permission_status.value,
    )

    discover = check_capability(db, source, Capability.DISCOVER_METADATA)
    fetch = check_capability(db, source, Capability.EXTRACT_CONTENT)
    result.can_discover = discover.allowed
    result.can_fetch = fetch.allowed
    if not discover.allowed:
        result.permission_blockers.append(f"Discovery: {discover.reason}")
    if not fetch.allowed:
        result.permission_blockers.append(f"Fetch and extract: {fetch.reason}")
    result.permission_blockers.extend(permission_gaps(source.permission_status))

    result.ocr_available, result.ocr_detail = _ocr_status()

    scope_label = (
        source.collection_scope.value
        if hasattr(source.collection_scope, "value")
        else str(source.collection_scope)
    ).replace("_", " ")

    pages = db.scalars(select(SourcePage).where(SourcePage.source_id == source.id)).all()
    result.urls_total = len(pages)

    format_counts: dict[str, int] = {}
    for page in pages:
        if page.is_external:
            result.urls_external += 1
            continue
        result.urls_internal += 1

        method = page.discovered_via or "unknown"
        result.by_discovery_method[method] = result.by_discovery_method.get(method, 0) + 1

        status_key = page.status.value
        result.by_page_status[status_key] = result.by_page_status.get(status_key, 0) + 1

        section_key = page.section or "(root)"
        result.by_section[section_key] = result.by_section.get(section_key, 0) + 1

        media = _media_type_for(page)
        if media is None:
            result.unknown_type_count += 1
        else:
            format_counts[media] = format_counts.get(media, 0) + 1

    for media, count in sorted(format_counts.items(), key=lambda kv: -kv[1]):
        supported = media in SUPPORTED_MEDIA_TYPES
        is_image = media in IMAGE_MEDIA_TYPES
        needs_ocr = media in MAY_NEED_OCR
        note = None
        if is_image:
            note = (
                "Recorded as an image asset, not extracted as a document. Image "
                "binaries always need a separate image-level permission."
            )
            result.image_count += count
        elif media in KNOWN_UNSUPPORTED:
            note = "Legacy Office format; no extractor is installed for it."
        elif needs_ocr:
            note = (
                "May have no text layer. OCR is "
                + ("available" if result.ocr_available else "NOT available")
                + " on this host."
            )
        if supported:
            result.supported_count += count
        else:
            result.unsupported_count += count
        if needs_ocr:
            result.may_need_ocr_count += count
        result.formats.append(
            FormatBucket(
                media_type=media,
                count=count,
                supported=supported,
                may_need_ocr=needs_ocr,
                note=note,
            )
        )

    documents = db.scalars(
        select(SourceDocument).where(
            SourceDocument.source_id == source.id,
            SourceDocument.is_current.is_(True),
        )
    ).all()
    result.documents_registered = len(documents)
    for document in documents:
        key = document.status.value
        result.documents_by_status[key] = result.documents_by_status.get(key, 0) + 1

    result.failed_count = result.documents_by_status.get(
        DocumentStatus.EXTRACTION_FAILED.value, 0
    )
    result.awaiting_review = result.documents_by_status.get(
        DocumentStatus.NEEDS_REVIEW.value, 0
    )
    # Duplicates are not a status: the pipeline detects them by content hash.
    # Counted here as current documents whose SHA-256 is shared with another.
    duplicate_hashes = db.execute(
        select(SourceDocument.content_sha256, func.count())
        .where(
            SourceDocument.source_id == source.id,
            SourceDocument.is_current.is_(True),
            SourceDocument.content_sha256.is_not(None),
        )
        .group_by(SourceDocument.content_sha256)
        .having(func.count() > 1)
    ).all()
    result.duplicates_detected = sum(count - 1 for _, count in duplicate_hashes)
    # Ready to process = a registered document that permission permits and that
    # has not already been extracted.
    if result.can_fetch:
        result.ready_to_process = sum(
            result.documents_by_status.get(s.value, 0)
            for s in (DocumentStatus.DISCOVERED, DocumentStatus.QUEUED)
        )

    # --- what the operator should do next -------------------------------
    if result.urls_total == 0:
        result.next_actions.append(
            "No URLs are recorded yet. Submit a URL list, or run a discovery audit "
            "once discovery permission is recorded."
        )
    if not result.can_discover:
        result.next_actions.append(
            "Record a discovery_allowed permission to enable automated URL discovery."
        )
    if not result.can_fetch:
        result.next_actions.append(
            "Record an extraction_allowed permission WITH a legal basis to enable "
            "fetching. Until then no document content can be retrieved."
        )
    elif result.documents_registered == 0 and result.urls_internal > 0:
        result.next_actions.append(
            f"Register documents from the {result.urls_internal} known URL(s), then "
            "start ingestion."
        )
    elif result.ready_to_process:
        result.next_actions.append(
            f"{result.ready_to_process} document(s) are ready to fetch and extract."
        )
    out_of_scope_pages = sum(
        1
        for page in pages
        if not page.is_external and (page.extra or {}).get("in_configured_scope") is False
    )
    if out_of_scope_pages:
        result.notes.append(
            f"{out_of_scope_pages} recorded URL(s) sit outside this source's "
            f"'{scope_label}' scope. They were kept because they were supplied "
            "explicitly, but automated discovery will not revisit them. Widen the "
            "source's collection scope to include them."
        )
        result.next_actions.append(
            f"Consider widening the collection scope: {out_of_scope_pages} supplied "
            f"URL(s) fall outside the current '{scope_label}' scope."
        )

    if result.awaiting_review:
        result.next_actions.append(
            f"{result.awaiting_review} extracted document(s) are awaiting human review."
        )
    if result.failed_count:
        result.next_actions.append(
            f"{result.failed_count} document(s) failed extraction and need attention."
        )
    if result.may_need_ocr_count and not result.ocr_available:
        result.next_actions.append(
            f"{result.may_need_ocr_count} file(s) may need OCR, which is not available "
            f"on this host ({result.ocr_detail or 'Tesseract not found'})."
        )

    result.notes.append(
        "Document types are inferred from the URL and from any content-type seen "
        "during discovery. The real type is confirmed only when the bytes are read, "
        "which requires fetch permission."
    )
    if result.urls_external:
        result.notes.append(
            f"{result.urls_external} external URL(s) are catalogued as candidates and "
            "are never fetched under this source."
        )
    return result


def preview_for_source_id(db: Session, source_id: uuid.UUID) -> PreviewResult | None:
    source = db.get(KnowledgeSource, source_id)
    if source is None:
        return None
    return build_preview(db, source=source)
