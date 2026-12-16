"""DOCX extraction.

Unlike PDF, a .docx carries real structure: paragraph styles name headings and
list items explicitly, and tables are a first-class element. Nothing has to be
inferred from geometry, so this extractor is the most faithful of the set.

Body order matters. ``python-docx`` exposes paragraphs and tables as two
separate collections, which loses their interleaving; this module walks the
underlying body XML instead, so a table stays between the paragraphs that
introduce and discuss it.
"""
from __future__ import annotations

import io
import re
import zipfile

from docx import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table as DocxTable
from docx.text.paragraph import Paragraph as DocxParagraph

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

_HEADING_STYLE = re.compile(r"^heading\s*(\d+)$", re.IGNORECASE)
_LIST_STYLE = re.compile(r"list|bullet", re.IGNORECASE)
_REFERENCE_HEADING = re.compile(
    r"^\s*(references|bibliography|works cited|literature cited)\s*$", re.IGNORECASE
)


class DocxExtractor(DocumentExtractor):
    """Structured extraction from a Word document."""

    name = "docx"
    media_types = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    extensions = (".docx",)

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
            media_type=media_type or self.media_types[0],
            source_url=source_url,
            filename=filename,
        )
        if not payload[:2] == b"PK":
            raise ExtractionFailedError("Payload is not a ZIP container (.docx)")

        try:
            docx = DocxDocument(io.BytesIO(payload))
        except (KeyError, ValueError, zipfile.BadZipFile) as exc:
            raise ExtractionFailedError(
                f"DOCX could not be opened: {type(exc).__name__}"
            ) from exc

        self._read_metadata(docx, document)
        self._walk_body(docx, document)
        self._read_images(payload, document)

        document.finalise()
        if document.character_count == 0:
            document.add_issue(
                IssueSeverity.WARNING, "docx", "No textual content was recovered."
            )
        return document

    # --- helpers ---------------------------------------------------------

    @staticmethod
    def _read_metadata(docx: DocxDocument, document: ExtractedDocument) -> None:
        core = docx.core_properties
        if core.title:
            document.title = str(core.title).strip()[:600] or None
        if core.author:
            document.authors = [
                part.strip()[:300]
                for part in re.split(r";| and ", str(core.author))
                if part.strip()
            ][:50]
        if getattr(core, "category", None):
            document.metadata["category"] = str(core.category)[:200]
        if core.created:
            document.published_on = core.created.date()
            document.published_on_text = core.created.isoformat()
        if getattr(core, "language", None):
            document.language = str(core.language).strip().lower()[:16]
        if getattr(core, "subject", None):
            document.metadata["subject"] = str(core.subject)[:500]
        if getattr(core, "keywords", None):
            document.metadata["keywords"] = str(core.keywords)[:500]
        document.page_count = None  # a .docx has no fixed pagination

    def _walk_body(self, docx: DocxDocument, document: ExtractedDocument) -> None:
        """Walk the body XML so paragraphs and tables keep their order."""
        headings: list[tuple[int, str]] = []
        ordinal = 0
        table_ordinal = 0
        in_references = False
        body = docx.element.body

        for child in body.iterchildren():
            if child.tag == qn("w:p"):
                paragraph = DocxParagraph(child, docx)
                text = normalise_text(paragraph.text)
                if not text:
                    continue
                style = self._style_name(paragraph, child)
                # "Heading 2", "Heading2" and "heading2" all occur in the wild.
                heading_match = _HEADING_STYLE.match(
                    style.replace(" ", "")
                ) or _HEADING_STYLE.match(style)

                if heading_match or style.lower() == "title":
                    level = 1 if style.lower() == "title" else int(heading_match.group(1))
                    level = max(1, min(level, 9))
                    while headings and headings[-1][0] >= level:
                        headings.pop()
                    headings.append((level, text[:300]))
                    in_references = bool(_REFERENCE_HEADING.match(text))
                    document.blocks.append(
                        ExtractedBlock(
                            kind=BlockKind.TITLE
                            if style.lower() == "title"
                            else BlockKind.HEADING,
                            text=text,
                            ordinal=ordinal,
                            level=level,
                            section_path=section_path_for(headings),
                            language=primary_language(text),
                        )
                    )
                    ordinal += 1
                    continue

                if _LIST_STYLE.search(style):
                    kind = BlockKind.LIST_ITEM
                elif in_references or looks_like_reference(text):
                    document.references.append(text[:1000])
                    kind = BlockKind.REFERENCE
                elif style.lower().startswith("caption"):
                    kind = BlockKind.CAPTION
                elif style.lower().startswith("quote"):
                    kind = BlockKind.QUOTE
                else:
                    kind = BlockKind.PARAGRAPH

                document.blocks.append(
                    ExtractedBlock(
                        kind=kind,
                        text=text,
                        ordinal=ordinal,
                        section_path=section_path_for(headings),
                        language=primary_language(text),
                        extra={"style": style[:80]} if style else {},
                    )
                )
                ordinal += 1

            elif child.tag == qn("w:tbl"):
                table = self._read_table(
                    DocxTable(child, docx), table_ordinal, section_path_for(headings)
                )
                if table is None:
                    continue
                document.tables.append(table)
                document.blocks.append(
                    ExtractedBlock(
                        kind=BlockKind.TABLE,
                        text="\n".join(
                            [" | ".join(table.headers)] if table.headers else []
                        )
                        + "\n"
                        + "\n".join(" | ".join(r) for r in table.rows),
                        ordinal=ordinal,
                        section_path=section_path_for(headings),
                        extra={"table_ordinal": table.ordinal},
                    )
                )
                ordinal += 1
                table_ordinal += 1

    @staticmethod
    def _style_name(paragraph: DocxParagraph, element) -> str:
        """Resolve a paragraph's style, preferring the raw ``w:pStyle`` id.

        ``paragraph.style.name`` only resolves when the package ships a
        ``styles.xml`` part that defines the id. Plenty of generated .docx
        files omit it, and then the resolved name is useless while the raw id
        ("Heading1") still says exactly what the producer meant. The raw id is
        therefore read first, with the resolved name as the fallback.
        """
        try:
            style_element = element.find(qn("w:pPr"))
            if style_element is not None:
                p_style = style_element.find(qn("w:pStyle"))
                if p_style is not None:
                    raw = p_style.get(qn("w:val"))
                    if raw:
                        return str(raw)
        except Exception:  # pragma: no cover - malformed paragraph properties
            pass
        try:
            return (paragraph.style.name if paragraph.style else "") or ""
        except (KeyError, ValueError):  # pragma: no cover - missing styles part
            return ""

    @staticmethod
    def _read_table(
        table: DocxTable, ordinal: int, section_path: str | None
    ) -> ExtractedTable | None:
        rows: list[list[str]] = []
        for row in table.rows:
            cells = [normalise_text(cell.text) for cell in row.cells]
            if any(cells):
                rows.append(cells)
        if not rows:
            return None
        # Word marks no header row, so the first row is taken as the header
        # only when every one of its cells is non-empty: that is the shape an
        # actual header has, and guessing wrong would lose a data row.
        headers: list[str] = []
        if len(rows) > 1 and all(cell for cell in rows[0]):
            headers = rows.pop(0)
        return ExtractedTable(
            ordinal=ordinal,
            headers=headers,
            rows=rows,
            section_path=section_path,
            extra={"source": "docx-table"},
        )

    @staticmethod
    def _read_images(payload: bytes, document: ExtractedDocument) -> None:
        """List embedded media as metadata. No binary is retained."""
        try:
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                for ordinal, info in enumerate(
                    sorted(
                        (i for i in archive.infolist() if i.filename.startswith("word/media/")),
                        key=lambda i: i.filename,
                    )
                ):
                    suffix = info.filename.rsplit(".", 1)[-1].lower()
                    document.images.append(
                        ExtractedImageRef(
                            ordinal=ordinal,
                            internal_ref=info.filename,
                            mime_type=_MEDIA_TYPES.get(suffix),
                            byte_size=info.file_size,
                        )
                    )
        except zipfile.BadZipFile:  # pragma: no cover - opening already succeeded
            document.add_issue(
                IssueSeverity.INFO, "docx_images", "Embedded media could not be listed."
            )


_MEDIA_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "tif": "image/tiff",
    "tiff": "image/tiff",
    "webp": "image/webp",
    "emf": "image/emf",
    "wmf": "image/wmf",
    "svg": "image/svg+xml",
}


__all__ = ["DocxExtractor"]
