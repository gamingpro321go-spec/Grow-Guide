"""CSV and XLSX extraction.

A dataset is not prose, and flattening it into prose destroys exactly what
makes it useful: the pairing of a value with its column header and its unit.
Both extractors therefore produce an :class:`ExtractedTable` per sheet (or per
file) with the grid intact, and emit only a short textual rendering alongside
for search.

Cell values keep their original text form. A spreadsheet that shows ``5.2``
may hold ``5.2000000001`` as a float, and a soil pH recorded as ``6.5-7.0`` is
a range, not a number; neither is reinterpreted here.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from app.extractors.base import (
    BlockKind,
    DocumentExtractor,
    ExtractedBlock,
    ExtractedDocument,
    ExtractedTable,
    ExtractionFailedError,
    IssueSeverity,
    normalise_text,
    primary_language,
)

# Guard against a spreadsheet bomb: a sheet claiming millions of rows.
MAX_ROWS_PER_SHEET = 50_000
MAX_COLUMNS = 512
# Rendering every row into the text stream would swamp search with numbers.
TEXT_PREVIEW_ROWS = 25


def _decode(payload: bytes, document: ExtractedDocument) -> str:
    """Decode text bytes, detecting the encoding where possible."""
    try:
        from charset_normalizer import from_bytes

        best = from_bytes(payload).best()
        if best is not None:
            document.metadata["detected_encoding"] = best.encoding
            return str(best)
    except Exception:  # pragma: no cover - detector is best-effort only
        pass
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return payload.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    document.add_issue(
        IssueSeverity.WARNING,
        "decode",
        "Undecodable bytes were replaced during decoding.",
    )
    return payload.decode("utf-8", errors="replace")


def _cell_text(value: object) -> str:
    """Render a cell as text without reinterpreting it."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        # Trim the float noise a spreadsheet introduces, without rounding away
        # genuine precision.
        rendered = f"{value:.10g}"
        return rendered
    return normalise_text(str(value))


def _table_preview(table: ExtractedTable) -> str:
    lines: list[str] = []
    if table.caption:
        lines.append(table.caption)
    if table.headers:
        lines.append(" | ".join(table.headers))
    for row in table.rows[:TEXT_PREVIEW_ROWS]:
        lines.append(" | ".join(row))
    if table.row_count > TEXT_PREVIEW_ROWS:
        lines.append(f"... {table.row_count - TEXT_PREVIEW_ROWS} further rows")
    return "\n".join(lines)


class CsvExtractor(DocumentExtractor):
    """Delimiter-separated values, with the delimiter sniffed."""

    name = "csv"
    media_types = ("text/csv", "text/tab-separated-values", "application/csv")
    extensions = (".csv", ".tsv", ".tab")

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
            media_type=media_type or "text/csv",
            source_url=source_url,
            filename=filename,
        )
        text = _decode(payload, document)
        if not text.strip():
            document.add_issue(IssueSeverity.WARNING, "csv", "File is empty.")
            return document.finalise()

        sample = text[:8192]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            delimiter = dialect.delimiter
        except csv.Error:
            # A single-column file has no delimiter to find; that is not an
            # error, so fall back rather than failing the extraction.
            delimiter = "\t" if "\t" in sample else ","
            document.add_issue(
                IssueSeverity.INFO,
                "csv",
                f"Delimiter could not be sniffed; assuming {delimiter!r}.",
            )
        document.metadata["delimiter"] = delimiter

        rows: list[list[str]] = []
        truncated = False
        for index, row in enumerate(csv.reader(io.StringIO(text), delimiter=delimiter)):
            if index >= MAX_ROWS_PER_SHEET:
                truncated = True
                break
            cells = [normalise_text(cell) for cell in row[:MAX_COLUMNS]]
            if any(cells):
                rows.append(cells)
        if truncated:
            document.add_issue(
                IssueSeverity.WARNING,
                "csv",
                f"Stopped after {MAX_ROWS_PER_SHEET} rows; the file is longer.",
            )

        if not rows:
            document.add_issue(IssueSeverity.WARNING, "csv", "No data rows were found.")
            return document.finalise()

        headers: list[str] = []
        # A first row whose cells are all non-numeric is a header row.
        if len(rows) > 1 and all(cell and not _is_number(cell) for cell in rows[0]):
            headers = rows.pop(0)

        table = ExtractedTable(
            ordinal=0,
            headers=headers,
            rows=rows,
            caption=filename,
            extra={"delimiter": delimiter},
        )
        document.tables.append(table)
        document.title = document.title or (filename or None)
        document.blocks.append(
            ExtractedBlock(
                kind=BlockKind.TABLE,
                text=_table_preview(table),
                ordinal=0,
                extra={"table_ordinal": 0, "row_count": table.row_count},
            )
        )
        document.raw_text = text
        return document.finalise()


class XlsxExtractor(DocumentExtractor):
    """Excel workbooks, one table per worksheet."""

    name = "xlsx"
    media_types = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-excel",
    )
    extensions = (".xlsx", ".xlsm")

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
        if payload[:2] != b"PK":
            raise ExtractionFailedError("Payload is not a ZIP container (.xlsx)")

        try:
            # read_only keeps memory bounded on large workbooks; data_only
            # returns the cached value of a formula rather than its text, which
            # is what a reviewer sees in the sheet.
            workbook = load_workbook(
                io.BytesIO(payload), read_only=True, data_only=True
            )
        except (InvalidFileException, KeyError, ValueError, OSError) as exc:
            raise ExtractionFailedError(
                f"Workbook could not be opened: {type(exc).__name__}"
            ) from exc

        try:
            properties = workbook.properties
            if properties is not None:
                if properties.title:
                    document.title = str(properties.title)[:600]
                if properties.creator:
                    document.authors = [str(properties.creator)[:300]]
                if properties.created:
                    document.published_on = properties.created.date()
                    document.published_on_text = properties.created.isoformat()

            ordinal = 0
            for sheet_index, sheet in enumerate(workbook.worksheets):
                rows: list[list[str]] = []
                truncated = False
                for row_index, row in enumerate(sheet.iter_rows(values_only=True)):
                    if row_index >= MAX_ROWS_PER_SHEET:
                        truncated = True
                        break
                    cells = [_cell_text(value) for value in row[:MAX_COLUMNS]]
                    if any(cells):
                        rows.append(cells)
                if truncated:
                    document.add_issue(
                        IssueSeverity.WARNING,
                        "xlsx",
                        f"Sheet {sheet.title!r} was truncated at "
                        f"{MAX_ROWS_PER_SHEET} rows.",
                    )
                if not rows:
                    continue

                headers: list[str] = []
                if len(rows) > 1 and all(
                    cell and not _is_number(cell) for cell in rows[0]
                ):
                    headers = rows.pop(0)

                table = ExtractedTable(
                    ordinal=sheet_index,
                    headers=headers,
                    rows=rows,
                    caption=sheet.title,
                    extra={"sheet": sheet.title},
                )
                document.tables.append(table)
                document.blocks.append(
                    ExtractedBlock(
                        kind=BlockKind.HEADING,
                        text=sheet.title,
                        ordinal=ordinal,
                        level=1,
                        section_path=sheet.title,
                        language=primary_language(sheet.title),
                    )
                )
                ordinal += 1
                document.blocks.append(
                    ExtractedBlock(
                        kind=BlockKind.TABLE,
                        text=_table_preview(table),
                        ordinal=ordinal,
                        section_path=sheet.title,
                        extra={"table_ordinal": table.ordinal, "row_count": table.row_count},
                    )
                )
                ordinal += 1

            document.metadata["sheet_names"] = [s.title for s in workbook.worksheets]
            document.metadata["sheet_count"] = len(workbook.worksheets)
        finally:
            workbook.close()

        if not document.tables:
            document.add_issue(
                IssueSeverity.WARNING, "xlsx", "The workbook contains no populated cells."
            )
        return document.finalise()


def _is_number(value: str) -> bool:
    try:
        float(value.replace(",", ""))
    except (TypeError, ValueError):
        return False
    return True


__all__ = ["CsvExtractor", "XlsxExtractor"]
