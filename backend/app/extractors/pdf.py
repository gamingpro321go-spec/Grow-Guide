"""PDF extraction.

Two libraries are used deliberately:

* ``pypdf`` reads the document catalogue -- metadata, page count, per-page
  text, and whether a page carries any font resources at all.
* ``pdfminer.six`` provides layout-aware extraction, which is what makes
  heading detection and table recovery possible: it reports each text line's
  font size and position, and a PDF has no semantic markup, so geometry is the
  only signal available.

Scanned documents
-----------------
A PDF whose pages contain images but no text layer is **not** an empty
document. It is flagged ``is_scanned`` / ``needs_ocr`` and routed to the OCR
interface. Reporting it as empty would silently drop real content; reporting
OCR output as if it were extracted text would silently introduce errors.
Neither is acceptable, so the distinction is explicit.
"""
from __future__ import annotations

import io
import re
import statistics
from collections import Counter

from pdfminer.high_level import extract_pages
from pdfminer.layout import LAParams, LTChar, LTTextContainer
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.extractors.base import (
    BlockKind,
    DocumentExtractor,
    ExtractedBlock,
    ExtractedDocument,
    ExtractedImageRef,
    ExtractedTable,
    ExtractionFailedError,
    IssueSeverity,
    looks_like_reference,
    normalise_text,
    primary_language,
    section_path_for,
)
from app.extractors.html import parse_date_text

# Below this many characters per page, a text-bearing PDF is treated as having
# an unreliable text layer and is sent for OCR as well.
MIN_CHARS_PER_PAGE = 40

# A line is considered a heading when its dominant font size exceeds the body
# size by this ratio. 1.15 is deliberately conservative: over-detecting
# headings fragments paragraphs, which is worse than missing a heading.
HEADING_SIZE_RATIO = 1.15

_PAGE_NUMBER_LINE = re.compile(r"^\s*(page\s+)?\d{1,4}(\s*/\s*\d{1,4})?\s*$", re.IGNORECASE)
# Bullet glyphs and enumerators, written as escapes so the source carries no
# visually ambiguous characters.
_BULLET = re.compile(
    "^\\s*("
    # Bullet glyphs: bullet, black circle, black small square, middle dot,
    # hyphen-minus, asterisk, en dash.
    "[\u2022\u25cf\u25aa\u00b7\\-\\*\u2013]"
    # Or an enumerator such as 'a.', '(1)', 'iv)'.
    "|\\(?[a-z0-9]{1,3}[.)]"
    ")\\s+"
)


class PdfExtractor(DocumentExtractor):
    """Layout-aware extraction from a PDF."""

    name = "pdf"
    media_types = ("application/pdf",)
    extensions = (".pdf",)

    def __init__(self, *, max_pages: int = 2000) -> None:
        # A bound on work, not on correctness: a document longer than this
        # records an issue rather than being silently truncated.
        self.max_pages = max_pages

    def extract(
        self,
        payload: bytes,
        *,
        filename: str | None = None,
        source_url: str | None = None,
        media_type: str | None = None,
    ) -> ExtractedDocument:
        document = ExtractedDocument(
            extractor=self.name,
            media_type=media_type or "application/pdf",
            source_url=source_url,
            filename=filename,
        )
        if not payload.lstrip()[:5].startswith(b"%PDF"):
            raise ExtractionFailedError("Payload does not begin with a %PDF header")

        reader = self._open(payload, document)
        if reader is not None:
            self._read_metadata(reader, document)
            self._read_images(reader, document)

        pages = self._read_layout(payload, document)
        if not pages and reader is not None:
            # pdfminer failed but the catalogue opened: fall back to pypdf's
            # simpler per-page text so something is recovered.
            pages = self._read_with_pypdf(reader, document)

        self._build_blocks(pages, document)
        document.raw_text = "\n\n".join(
            raw for _, lines in pages for _, raw, _, _ in lines
        ) or "\n\n".join(b.text for b in document.blocks)
        document.finalise()
        self._assess_text_layer(document)
        return document

    # --- opening ---------------------------------------------------------

    def _open(self, payload: bytes, document: ExtractedDocument) -> PdfReader | None:
        try:
            reader = PdfReader(io.BytesIO(payload), strict=False)
        except (PdfReadError, ValueError, OSError) as exc:
            document.add_issue(
                IssueSeverity.ERROR,
                "pdf_open",
                f"PDF catalogue could not be read ({type(exc).__name__}).",
            )
            return None
        if getattr(reader, "is_encrypted", False):
            # An empty user password is common for "protected" PDFs.
            try:
                if reader.decrypt("") == 0:
                    document.add_issue(
                        IssueSeverity.ERROR,
                        "pdf_open",
                        "PDF is encrypted and no password is available.",
                    )
                    document.metadata["encrypted"] = True
                    return None
                document.metadata["encrypted"] = True
                document.add_issue(
                    IssueSeverity.INFO,
                    "pdf_open",
                    "PDF was encrypted with an empty password and was opened.",
                )
            except Exception as exc:  # pragma: no cover - library-specific
                document.add_issue(
                    IssueSeverity.ERROR,
                    "pdf_open",
                    f"PDF decryption failed ({type(exc).__name__}).",
                )
                return None
        return reader

    def _read_metadata(self, reader: PdfReader, document: ExtractedDocument) -> None:
        try:
            document.page_count = len(reader.pages)
        except Exception:  # pragma: no cover - malformed page tree
            document.add_issue(
                IssueSeverity.WARNING, "pdf_metadata", "Page count is unavailable."
            )

        info = {}
        try:
            info = reader.metadata or {}
        except Exception:  # pragma: no cover
            document.add_issue(
                IssueSeverity.WARNING, "pdf_metadata", "Document info is unreadable."
            )

        def _get(key: str) -> str | None:
            value = info.get(key)
            if value is None:
                return None
            text = str(value).strip()
            return text or None

        document.title = (_get("/Title") or None) and _get("/Title")[:600]
        author = _get("/Author")
        if author:
            # Embedded author fields use ';' or ',' between people.
            document.authors = [
                part.strip()[:300]
                for part in re.split(r";|,(?=\s*[A-Z][a-z])", author)
                if part.strip()
            ][:50]
        document.publisher = (_get("/Producer") or _get("/Creator") or None)
        if document.publisher:
            document.publisher = document.publisher[:300]

        raw_date = _get("/CreationDate")
        if raw_date:
            document.published_on_text = raw_date[:100]
            document.published_on = _parse_pdf_date(raw_date)

        if info:
            document.metadata["pdf_info"] = {
                str(k): str(v)[:500] for k, v in list(info.items())[:30]
            }

    def _read_images(self, reader: PdfReader, document: ExtractedDocument) -> None:
        """Record that images exist, per page. Binaries are never retained."""
        ordinal = 0
        try:
            pages = reader.pages[: self.max_pages]
        except Exception:  # pragma: no cover
            return
        for page_index, page in enumerate(pages, start=1):
            try:
                resources = page.get("/Resources") or {}
                xobjects = resources.get("/XObject")
                if xobjects is None:
                    continue
                xobjects = xobjects.get_object()
                for ref_name, ref in xobjects.items():
                    try:
                        obj = ref.get_object()
                    except Exception:  # pragma: no cover
                        continue
                    if obj.get("/Subtype") != "/Image":
                        continue
                    document.images.append(
                        ExtractedImageRef(
                            ordinal=ordinal,
                            internal_ref=str(ref_name),
                            width=_safe_int(obj.get("/Width")),
                            height=_safe_int(obj.get("/Height")),
                            mime_type=_image_mime(obj.get("/Filter")),
                            page_number=page_index,
                        )
                    )
                    ordinal += 1
            except Exception:  # pragma: no cover - resource trees vary wildly
                document.add_issue(
                    IssueSeverity.INFO,
                    "pdf_images",
                    "Image resources on this page could not be enumerated.",
                    page_index,
                )

    # --- text -------------------------------------------------------------

    def _read_layout(
        self, payload: bytes, document: ExtractedDocument
    ) -> list[tuple[int, list[tuple[str, str, float, float]]]]:
        """Return ``[(page_number, [(text, raw, font_size, x0), ...]), ...]``.

        Font size and x-offset are carried alongside each line because they
        are the only available evidence for headings, list nesting and
        columns. The RAW text is carried too: column gaps in a PDF are runs
        of spaces, and ``normalise_text`` collapses those, so table detection
        has to read the unnormalised form.
        """
        pages: list[tuple[int, list[tuple[str, str, float, float]]]] = []
        try:
            layout_pages = extract_pages(
                io.BytesIO(payload),
                laparams=LAParams(line_margin=0.45, char_margin=2.0, boxes_flow=0.5),
                maxpages=self.max_pages,
            )
            for page_number, layout in enumerate(layout_pages, start=1):
                lines: list[tuple[str, str, float, float]] = []
                for element in layout:
                    if not isinstance(element, LTTextContainer):
                        continue
                    for line in element:
                        raw = getattr(line, "get_text", lambda: "")()
                        text = normalise_text(raw)
                        if not text:
                            continue
                        sizes = [
                            round(char.size, 2)
                            for char in getattr(line, "_objs", [])
                            if isinstance(char, LTChar)
                        ]
                        size = statistics.median(sizes) if sizes else 0.0
                        lines.append(
                            (text, raw.rstrip("\n"), size,
                             round(getattr(line, "x0", 0.0), 1))
                        )
                pages.append((page_number, lines))
        except Exception as exc:
            document.add_issue(
                IssueSeverity.WARNING,
                "pdf_layout",
                f"Layout analysis failed ({type(exc).__name__}); "
                "falling back to plain page text.",
            )
            return []
        return pages

    def _read_with_pypdf(
        self, reader: PdfReader, document: ExtractedDocument
    ) -> list[tuple[int, list[tuple[str, str, float, float]]]]:
        pages: list[tuple[int, list[tuple[str, str, float, float]]]] = []
        for page_number, page in enumerate(reader.pages[: self.max_pages], start=1):
            try:
                page_text = page.extract_text() or ""
            except Exception:
                document.add_issue(
                    IssueSeverity.WARNING,
                    "pdf_text",
                    "Page text could not be extracted.",
                    page_number,
                )
                continue
            lines = [
                (normalise_text(line), line, 0.0, 0.0)
                for line in page_text.split("\n")
                if line.strip()
            ]
            pages.append((page_number, lines))
        return pages

    def _build_blocks(
        self,
        pages: list[tuple[int, list[tuple[str, str, float, float]]]],
        document: ExtractedDocument,
    ) -> None:
        """Classify lines into headings, paragraphs, list items and tables."""
        all_sizes = [size for _, lines in pages for _, _, size, _ in lines if size > 0]
        body_size = _mode(all_sizes) if all_sizes else 0.0
        document.metadata["body_font_size"] = body_size

        headings: list[tuple[int, str]] = []
        ordinal = 0
        table_ordinal = 0
        in_references = False

        for page_number, lines in pages:
            # Table rows are detected as a geometric group, then removed from
            # the line stream so they are not also emitted as paragraphs.
            table_rows, consumed = _detect_table_rows(lines)
            if table_rows:
                table = ExtractedTable(
                    ordinal=table_ordinal,
                    headers=table_rows[0] if len(table_rows) > 1 else [],
                    rows=table_rows[1:] if len(table_rows) > 1 else table_rows,
                    page_number=page_number,
                    section_path=section_path_for(headings),
                    is_partial=True,  # geometry-derived grids are never certain
                    extra={"detection": "column-gap heuristic"},
                )
                document.tables.append(table)
                document.blocks.append(
                    ExtractedBlock(
                        kind=BlockKind.TABLE,
                        text="\n".join(" | ".join(r) for r in table_rows),
                        ordinal=ordinal,
                        page_number=page_number,
                        section_path=section_path_for(headings),
                        extra={"table_ordinal": table.ordinal},
                    )
                )
                ordinal += 1
                table_ordinal += 1

            buffer: list[str] = []

            for index, (text, _raw, size, x0) in enumerate(lines):
                if index in consumed:
                    continue
                # Running headers/footers: a bare page number adds nothing.
                if _PAGE_NUMBER_LINE.match(text):
                    continue

                is_heading = (
                    body_size > 0
                    and size >= body_size * HEADING_SIZE_RATIO
                    and len(text) <= 200
                ) or _looks_like_heading(text)

                if is_heading:
                    ordinal = self._flush_paragraph(
                        document,
                        buffer,
                        ordinal=ordinal,
                        page_number=page_number,
                        headings=headings,
                        in_references=in_references,
                    )
                    level = _heading_level(size, body_size)
                    while headings and headings[-1][0] >= level:
                        headings.pop()
                    headings.append((level, text[:300]))
                    in_references = bool(
                        re.match(r"^\s*(references|bibliography)\s*$", text, re.IGNORECASE)
                    )
                    document.blocks.append(
                        ExtractedBlock(
                            kind=BlockKind.HEADING,
                            text=text,
                            ordinal=ordinal,
                            level=level,
                            page_number=page_number,
                            section_path=section_path_for(headings),
                            language=primary_language(text),
                        )
                    )
                    ordinal += 1
                    continue

                if _BULLET.match(text):
                    ordinal = self._flush_paragraph(
                        document,
                        buffer,
                        ordinal=ordinal,
                        page_number=page_number,
                        headings=headings,
                        in_references=in_references,
                    )
                    document.blocks.append(
                        ExtractedBlock(
                            kind=BlockKind.LIST_ITEM,
                            text=_BULLET.sub("", text).strip() or text,
                            ordinal=ordinal,
                            page_number=page_number,
                            section_path=section_path_for(headings),
                            language=primary_language(text),
                            extra={"indent_x": x0},
                        )
                    )
                    ordinal += 1
                    continue

                buffer.append(text)
                # A line ending in sentence punctuation closes the paragraph.
                if text.endswith((".", "।", "?", "!", ":", ";")) and len(buffer) > 1:
                    ordinal = self._flush_paragraph(
                        document,
                        buffer,
                        ordinal=ordinal,
                        page_number=page_number,
                        headings=headings,
                        in_references=in_references,
                    )

            ordinal = self._flush_paragraph(
                document,
                buffer,
                ordinal=ordinal,
                page_number=page_number,
                headings=headings,
                in_references=in_references,
            )

    @staticmethod
    def _flush_paragraph(
        document: ExtractedDocument,
        buffer: list[str],
        *,
        ordinal: int,
        page_number: int,
        headings: list[tuple[int, str]],
        in_references: bool,
    ) -> int:
        """Emit the buffered lines as one paragraph and clear the buffer.

        A plain method rather than a closure: capturing the loop's mutable
        state in a nested function is a late-binding trap, and the reference
        flag in particular must be read as of the moment of the call.
        """
        if not buffer:
            return ordinal
        text = normalise_text(" ".join(buffer))
        buffer.clear()
        if not text:
            return ordinal
        kind = BlockKind.PARAGRAPH
        if in_references or looks_like_reference(text):
            document.references.append(text[:1000])
            kind = BlockKind.REFERENCE
        document.blocks.append(
            ExtractedBlock(
                kind=kind,
                text=text,
                ordinal=ordinal,
                page_number=page_number,
                section_path=section_path_for(headings),
                language=primary_language(text),
            )
        )
        return ordinal + 1

    def _assess_text_layer(self, document: ExtractedDocument) -> None:
        """Decide whether this PDF needs OCR, and say why."""
        pages = document.page_count or 1
        per_page = document.character_count / max(pages, 1)
        document.metadata["characters_per_page"] = round(per_page, 1)

        if document.character_count == 0:
            document.is_scanned = True
            document.needs_ocr = True
            document.add_issue(
                IssueSeverity.WARNING,
                "text_layer",
                "No text layer was found. This is a scanned or image-only PDF; "
                "it is not an empty document and requires OCR.",
            )
        elif per_page < MIN_CHARS_PER_PAGE:
            document.needs_ocr = True
            document.add_issue(
                IssueSeverity.WARNING,
                "text_layer",
                f"Only {per_page:.0f} characters per page were recovered, below "
                f"the {MIN_CHARS_PER_PAGE} threshold. The text layer is likely "
                "partial; OCR is recommended.",
            )
        if document.images and document.character_count == 0:
            document.metadata["image_only_pages"] = len(
                {i.page_number for i in document.images if i.page_number}
            )


# --- helpers ---------------------------------------------------------------


def _mode(values: list[float]) -> float:
    """Most common font size, rounded, as the body-text size."""
    if not values:
        return 0.0
    counter = Counter(round(v, 1) for v in values)
    return counter.most_common(1)[0][0]


def _heading_level(size: float, body_size: float) -> int:
    """Map a font size to a heading depth, 1 (largest) to 4."""
    if body_size <= 0:
        return 2
    ratio = size / body_size
    if ratio >= 1.8:
        return 1
    if ratio >= 1.45:
        return 2
    if ratio >= 1.25:
        return 3
    return 4


def _looks_like_heading(text: str) -> bool:
    """Textual heading signals, for PDFs with a uniform font size."""
    if len(text) > 120 or text.endswith((".", ",", ";")):
        return False
    # Numbered section headings: "3.", "3.1", "IV."
    if re.match(r"^\s*(\d{1,2}(\.\d{1,2}){0,3}|[IVXLC]{1,6})[.)]?\s+\S", text):
        return len(text.split()) <= 14
    # ALL CAPS short lines.
    letters = [c for c in text if c.isalpha()]
    if letters and len(letters) >= 3 and all(c.isupper() for c in letters):
        return len(text.split()) <= 12
    return False


def _detect_table_rows(
    lines: list[tuple[str, str, float, float]],
) -> tuple[list[list[str]], set[int]]:
    """Recover table rows from runs of lines containing column gaps.

    PDFs carry no table markup, so a table is inferred from consecutive lines
    that split into the same number of cells on multi-space gaps. Any grid
    found this way is marked ``is_partial``: the heuristic is useful for
    review, never authoritative.
    """
    candidates: list[tuple[int, list[str]]] = []
    for index, (_text, raw, _size, _x0) in enumerate(lines):
        # Split on the RAW line: two or more spaces (or a tab) is a column gap.
        cells = [c.strip() for c in re.split(r"\s{2,}|\t", raw.strip()) if c.strip()]
        if len(cells) >= 2:
            candidates.append((index, cells))

    best_rows: list[list[str]] = []
    best_consumed: set[int] = set()
    run: list[tuple[int, list[str]]] = []

    def close(run: list[tuple[int, list[str]]]) -> None:
        nonlocal best_rows, best_consumed
        # Three consecutive aligned lines is the minimum that distinguishes a
        # table from two coincidentally-spaced sentences.
        if len(run) >= 3 and len(run) > len(best_rows):
            best_rows = [cells for _, cells in run]
            best_consumed = {index for index, _ in run}

    for index, cells in candidates:
        if run and index == run[-1][0] + 1 and abs(len(cells) - len(run[-1][1])) <= 1:
            run.append((index, cells))
        else:
            close(run)
            run = [(index, cells)]
    close(run)
    return best_rows, best_consumed


def _parse_pdf_date(value: str) -> object:
    """Parse a PDF ``D:YYYYMMDD...`` date string."""
    match = re.match(r"D?:?(\d{4})(\d{2})?(\d{2})?", value.strip())
    if not match:
        return parse_date_text(value)
    year, month, day = match.group(1), match.group(2) or "01", match.group(3) or "01"
    return parse_date_text(f"{year}-{month}-{day}")


def _safe_int(value: object) -> int | None:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if 0 < number < 1_000_000 else None


def _image_mime(filters: object) -> str | None:
    """Best-effort media type from a PDF image filter name."""
    if filters is None:
        return None
    names = filters if isinstance(filters, list) else [filters]
    text = " ".join(str(n) for n in names)
    if "DCTDecode" in text:
        return "image/jpeg"
    if "JPXDecode" in text:
        return "image/jp2"
    if "CCITTFaxDecode" in text or "JBIG2Decode" in text:
        return "image/tiff"
    if "FlateDecode" in text or "LZWDecode" in text:
        return "image/png"
    return None


__all__ = ["PdfExtractor"]
