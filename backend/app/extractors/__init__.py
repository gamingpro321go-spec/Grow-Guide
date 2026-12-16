"""Document extraction.

A registry maps a media type (or, failing that, a filename extension or the
payload's magic bytes) to the extractor that handles it. Adding a format means
writing one :class:`~app.extractors.base.DocumentExtractor` and registering it;
nothing else in the platform changes.

Resolution order is deliberate:

1. the **declared** media type, when a registered extractor claims it;
2. the **filename extension**, because institutional servers routinely serve a
   PDF as ``text/html`` or ``application/octet-stream``;
3. the payload's **magic bytes**, which is the only trustworthy signal when
   both of the above are wrong.

A payload whose real format contradicts its declared type is extracted
according to its real format, and the discrepancy is recorded on the document.
"""
from __future__ import annotations

from app.extractors.base import (
    EXTRACTOR_API_VERSION,
    BlockKind,
    DocumentExtractor,
    ExtractedBlock,
    ExtractedDocument,
    ExtractedImageRef,
    ExtractedTable,
    ExtractionFailedError,
    ExtractionIssue,
    IssueSeverity,
    UnsupportedFormatError,
    detect_languages,
    normalise_text,
    primary_language,
)
from app.extractors.html import HtmlExtractor
from app.extractors.ocr import (
    OcrEngine,
    OcrResult,
    get_ocr_engine,
    ocr_status,
    register_ocr_engine,
    reset_ocr_engine,
)
from app.extractors.office import DocxExtractor
from app.extractors.pdf import PdfExtractor
from app.extractors.quality import ExtractionQuality, score_extraction
from app.extractors.structured import (
    JsonExtractor,
    PlainTextExtractor,
    XmlExtractor,
)
from app.extractors.tabular import CsvExtractor, XlsxExtractor

#: Registered extractors, most specific first.
EXTRACTORS: tuple[DocumentExtractor, ...] = (
    HtmlExtractor(),
    PdfExtractor(),
    DocxExtractor(),
    XlsxExtractor(),
    CsvExtractor(),
    JsonExtractor(),
    XmlExtractor(),
    PlainTextExtractor(),
)

# Magic-byte signatures, checked when the declared type and the extension both
# fail to identify the payload.
_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"%PDF", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"II*\x00", "image/tiff"),
    (b"MM\x00*", "image/tiff"),
)

#: Media types the platform can extract, for the API and the dashboard.
SUPPORTED_MEDIA_TYPES: tuple[str, ...] = tuple(
    sorted({media for e in EXTRACTORS for media in e.media_types})
)

#: Image types recorded as assets rather than extracted as documents.
IMAGE_MEDIA_TYPES: frozenset[str] = frozenset(
    {"image/png", "image/jpeg", "image/gif", "image/tiff", "image/webp", "image/bmp"}
)


def _normalise_media_type(media_type: str | None) -> str | None:
    if not media_type:
        return None
    return media_type.split(";")[0].strip().lower() or None


def _zip_subtype(payload: bytes) -> str | None:
    """Distinguish DOCX from XLSX: both are ZIP containers."""
    if payload[:2] != b"PK":
        return None
    try:
        import io
        import zipfile

        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            names = set(archive.namelist())
    except Exception:
        return None
    if "word/document.xml" in names:
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if any(name.startswith("xl/") for name in names):
        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return None


def sniff_media_type(payload: bytes) -> str | None:
    """Identify a payload from its leading bytes alone."""
    for signature, media_type in _MAGIC:
        if payload.startswith(signature):
            return media_type
    zipped = _zip_subtype(payload)
    if zipped:
        return zipped
    head = payload[:1024].lstrip()
    if head[:5].lower() == b"<?xml":
        # An XHTML document is XML, but the HTML extractor handles it better.
        if b"<html" in payload[:4096].lower():
            return "application/xhtml+xml"
        return "application/xml"
    lowered = head.lower()
    if lowered.startswith((b"<!doctype html", b"<html")):
        return "text/html"
    if head[:1] in (b"{", b"["):
        return "application/json"
    return None


def extractor_for(
    *, media_type: str | None = None, filename: str | None = None, payload: bytes = b""
) -> tuple[DocumentExtractor, str | None]:
    """Resolve the extractor for a payload.

    Returns ``(extractor, resolved_media_type)``.

    Raises:
        UnsupportedFormatError: when no registered extractor claims the format.
    """
    declared = _normalise_media_type(media_type)
    lowered_name = (filename or "").lower()

    by_media = {m: e for e in EXTRACTORS for m in e.media_types}
    by_extension = {ext: e for e in EXTRACTORS for ext in e.extensions}

    # 1. the declared type
    if declared and declared in by_media:
        # Guard the common lie: a server declaring HTML or octet-stream for
        # what is really a PDF. Only these vague types are overridden; a
        # specific declared type is trusted.
        sniffed = sniff_media_type(payload)
        if (
            sniffed
            and sniffed in by_media
            and sniffed != declared
            and declared in ("text/html", "text/plain", "application/octet-stream")
        ):
            return by_media[sniffed], sniffed
        return by_media[declared], declared

    # 2. the filename extension
    for extension, extractor in by_extension.items():
        if lowered_name.endswith(extension):
            return extractor, (
                declared if declared in extractor.media_types else extractor.media_types[0]
            )

    # 3. the payload itself
    sniffed = sniff_media_type(payload)
    if sniffed and sniffed in by_media:
        return by_media[sniffed], sniffed

    raise UnsupportedFormatError(
        f"No extractor handles media type {declared or 'unknown'!r} "
        f"(filename {filename or 'unknown'!r}). Supported: "
        f"{', '.join(SUPPORTED_MEDIA_TYPES)}"
    )


def extract_document(
    payload: bytes,
    *,
    media_type: str | None = None,
    filename: str | None = None,
    source_url: str | None = None,
) -> ExtractedDocument:
    """Extract one document, choosing the extractor automatically.

    Also attempts OCR when the chosen extractor reports that the document has
    no usable text layer. OCR output is only promoted to document text when the
    engine reports it as reliable; otherwise the document keeps ``needs_ocr``
    set and the reason is recorded.
    """
    extractor, resolved = extractor_for(
        media_type=media_type, filename=filename, payload=payload
    )
    document = extractor.extract(
        payload, filename=filename, source_url=source_url, media_type=resolved
    )

    declared = _normalise_media_type(media_type)
    if declared and resolved and declared != resolved:
        document.metadata["declared_media_type"] = declared
        document.add_issue(
            IssueSeverity.INFO,
            "format",
            f"Declared type {declared!r} did not match the payload; extracted "
            f"as {resolved!r}.",
        )

    if document.needs_ocr and not document.ocr_applied:
        _attempt_ocr(payload, document, resolved)

    return document


def _attempt_ocr(
    payload: bytes, document: ExtractedDocument, media_type: str | None
) -> None:
    """Try OCR, and record honestly whether it produced usable text."""
    engine = get_ocr_engine()
    result = engine.recognise(payload, media_type=media_type or "application/octet-stream")
    document.metadata["ocr"] = result.as_dict()

    if not result.available:
        document.add_issue(
            IssueSeverity.WARNING,
            "ocr",
            result.unavailable_reason or "OCR is unavailable.",
        )
        return

    if not result.is_reliable:
        document.ocr_confidence = result.mean_confidence
        document.add_issue(
            IssueSeverity.WARNING,
            "ocr",
            "OCR output was below the confidence threshold and was NOT used as "
            "document text. The document needs human reading.",
        )
        return

    # Reliable output: it becomes the document text, flagged as OCR-derived so
    # nothing downstream mistakes it for a publisher's own text layer.
    document.ocr_applied = True
    document.ocr_confidence = result.mean_confidence
    document.needs_ocr = False
    document.raw_text = result.text
    document.blocks.append(
        ExtractedBlock(
            kind=BlockKind.PARAGRAPH,
            text=normalise_text(result.text),
            ordinal=len(document.blocks),
            extra={"ocr": True, "confidence": result.mean_confidence},
        )
    )
    document.finalise()


__all__ = [
    "EXTRACTORS",
    "EXTRACTOR_API_VERSION",
    "IMAGE_MEDIA_TYPES",
    "SUPPORTED_MEDIA_TYPES",
    "BlockKind",
    "CsvExtractor",
    "DocumentExtractor",
    "DocxExtractor",
    "ExtractedBlock",
    "ExtractedDocument",
    "ExtractedImageRef",
    "ExtractedTable",
    "ExtractionFailedError",
    "ExtractionIssue",
    "ExtractionQuality",
    "HtmlExtractor",
    "IssueSeverity",
    "JsonExtractor",
    "OcrEngine",
    "OcrResult",
    "PdfExtractor",
    "PlainTextExtractor",
    "UnsupportedFormatError",
    "XlsxExtractor",
    "XmlExtractor",
    "detect_languages",
    "extract_document",
    "extractor_for",
    "get_ocr_engine",
    "normalise_text",
    "ocr_status",
    "primary_language",
    "register_ocr_engine",
    "reset_ocr_engine",
    "score_extraction",
    "sniff_media_type",
]
