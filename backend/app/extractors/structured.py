"""JSON, XML and plain-text extraction.

JSON and XML already carry structure, so these extractors flatten them into
labelled blocks whose ``section_path`` is the document path to that value
(``crop.varieties[0].name``). A reviewer can then cite a specific field rather
than "somewhere in the file".

XML security
------------
XML is parsed with entity resolution, DTD loading and network access all
disabled. An agricultural dataset has no legitimate need for an external
entity, and leaving them enabled is the billion-laughs and XXE file-disclosure
vector. The collector's sitemap parser already takes the same position.
"""
from __future__ import annotations

import json
import re

from lxml import etree

from app.extractors.base import (
    BlockKind,
    DocumentExtractor,
    ExtractedBlock,
    ExtractedDocument,
    ExtractionFailedError,
    IssueSeverity,
    looks_like_reference,
    normalise_text,
    primary_language,
)
from app.extractors.tabular import _decode

# Bounds on structural recursion, so a deeply nested or enormous document
# cannot exhaust the stack or the response size.
MAX_DEPTH = 24
MAX_NODES = 20_000

_MARKDOWN_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_SETEXT_H1 = re.compile(r"^={3,}\s*$")
_SETEXT_H2 = re.compile(r"^-{3,}\s*$")
_LIST_LINE = re.compile("^\\s*([\\-\\*\\+•]|\\d{1,3}[.)])\\s+")


def _safe_xml_parser() -> etree.XMLParser:
    """A parser with every external-input feature switched off."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        huge_tree=False,
        recover=True,
    )


class JsonExtractor(DocumentExtractor):
    """Flatten a JSON document into path-labelled blocks."""

    name = "json"
    media_types = ("application/json", "text/json", "application/ld+json")
    extensions = (".json", ".jsonl", ".geojson")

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
            media_type=media_type or "application/json",
            source_url=source_url,
            filename=filename,
        )
        text = _decode(payload, document)
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            # JSON Lines: one object per line, common for dataset exports.
            records = []
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    records = []
                    break
            if not records:
                raise ExtractionFailedError(
                    f"Invalid JSON at line {exc.lineno}, column {exc.colno}"
                ) from exc
            data = records
            document.metadata["format"] = "json-lines"
            document.metadata["record_count"] = len(records)

        ordinal = 0
        nodes = 0
        for path, value in _walk_json(data, "", 0):
            nodes += 1
            if nodes > MAX_NODES:
                document.add_issue(
                    IssueSeverity.WARNING,
                    "json",
                    f"Stopped after {MAX_NODES} values; the document is larger.",
                )
                break
            rendered = normalise_text(str(value))
            if not rendered:
                continue
            document.blocks.append(
                ExtractedBlock(
                    kind=BlockKind.PARAGRAPH,
                    text=f"{path}: {rendered}" if path else rendered,
                    ordinal=ordinal,
                    section_path=path or None,
                    language=primary_language(rendered),
                    extra={"json_path": path},
                )
            )
            ordinal += 1

        # Common title-ish keys, used only when actually present.
        if isinstance(data, dict):
            for key in ("title", "name", "label", "crop", "scientific_name"):
                if isinstance(data.get(key), str):
                    document.title = data[key][:600]
                    break
        document.raw_text = text
        return document.finalise()


class XmlExtractor(DocumentExtractor):
    """Flatten an XML document into path-labelled blocks."""

    name = "xml"
    media_types = ("application/xml", "text/xml")
    extensions = (".xml",)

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
            media_type=media_type or "application/xml",
            source_url=source_url,
            filename=filename,
        )
        try:
            root = etree.fromstring(payload, parser=_safe_xml_parser())
        except etree.XMLSyntaxError as exc:
            raise ExtractionFailedError(f"Invalid XML: {exc}") from exc
        if root is None:
            raise ExtractionFailedError("XML document has no root element")

        document.metadata["root_tag"] = etree.QName(root).localname

        ordinal = 0
        nodes = 0
        for element in root.iter():
            nodes += 1
            if nodes > MAX_NODES:
                document.add_issue(
                    IssueSeverity.WARNING,
                    "xml",
                    f"Stopped after {MAX_NODES} elements; the document is larger.",
                )
                break
            if not isinstance(element.tag, str):
                continue  # comments and processing instructions
            text = normalise_text(element.text or "")
            if not text:
                continue
            path = _xml_path(element, root)
            # Attributes carry real meaning in agronomic XML (stage="sowing"),
            # so they are preserved rather than dropped.
            attributes = {
                etree.QName(k).localname if "}" in k else k: str(v)[:200]
                for k, v in element.attrib.items()
            }
            label = etree.QName(element).localname
            document.blocks.append(
                ExtractedBlock(
                    kind=BlockKind.PARAGRAPH,
                    text=f"{label}: {text}",
                    ordinal=ordinal,
                    section_path=path,
                    language=primary_language(text),
                    extra={"attributes": attributes} if attributes else {},
                )
            )
            ordinal += 1

        for candidate in ("title", "name", "scientific_name"):
            found = root.find(f".//{candidate}")
            if found is not None and found.text:
                document.title = normalise_text(found.text)[:600]
                break

        # raw_text is built from the PARSED element text, not from the source
        # bytes. A DOCTYPE can name a local file path (the XXE vector); the
        # entity is never resolved, but echoing the declaration into retained
        # text would still carry that path into search and AI input.
        if root.getroottree().docinfo.internalDTD is not None:
            document.add_issue(
                IssueSeverity.INFO,
                "xml",
                "Document declares an internal DTD. Entities were not resolved "
                "and the declaration is not retained.",
            )
            document.metadata["had_internal_dtd"] = True
        document.raw_text = "\n\n".join(b.text for b in document.blocks if b.text)
        return document.finalise()


class PlainTextExtractor(DocumentExtractor):
    """Plain text and Markdown.

    Markdown headings and list markers are honoured when present; a plain
    .txt file simply yields paragraphs split on blank lines.
    """

    name = "text"
    media_types = ("text/plain", "text/markdown", "text/x-markdown")
    extensions = (".txt", ".text", ".md", ".markdown")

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
            media_type=media_type or "text/plain",
            source_url=source_url,
            filename=filename,
        )
        text = _decode(payload, document)
        document.raw_text = text

        lines = text.replace("\r\n", "\n").split("\n")
        headings: list[tuple[int, str]] = []
        ordinal = 0
        buffer: list[str] = []
        in_references = False

        def emit(kind: BlockKind, body: str, level: int | None = None) -> None:
            nonlocal ordinal
            cleaned = normalise_text(body)
            if not cleaned:
                return
            document.blocks.append(
                ExtractedBlock(
                    kind=kind,
                    text=cleaned,
                    ordinal=ordinal,
                    level=level,
                    section_path=" > ".join(h for _, h in headings) or None,
                    language=primary_language(cleaned),
                )
            )
            ordinal += 1

        index = 0
        while index < len(lines):
            line = lines[index]
            stripped = line.strip()

            # Setext heading: the NEXT line is a rule of = or -.
            if (
                stripped
                and index + 1 < len(lines)
                and (
                    _SETEXT_H1.match(lines[index + 1].strip())
                    or _SETEXT_H2.match(lines[index + 1].strip())
                )
            ):
                if buffer:
                    emit(BlockKind.PARAGRAPH, " ".join(buffer))
                    buffer.clear()
                level = 1 if _SETEXT_H1.match(lines[index + 1].strip()) else 2
                while headings and headings[-1][0] >= level:
                    headings.pop()
                headings.append((level, stripped[:300]))
                in_references = bool(
                    re.match(r"^(references|bibliography)$", stripped, re.IGNORECASE)
                )
                emit(BlockKind.HEADING, stripped, level)
                index += 2
                continue

            heading = _MARKDOWN_HEADING.match(line)
            if heading:
                if buffer:
                    emit(BlockKind.PARAGRAPH, " ".join(buffer))
                    buffer.clear()
                level = len(heading.group(1))
                body = heading.group(2)
                while headings and headings[-1][0] >= level:
                    headings.pop()
                headings.append((level, body[:300]))
                in_references = bool(
                    re.match(r"^(references|bibliography)$", body, re.IGNORECASE)
                )
                emit(BlockKind.HEADING, body, level)
                index += 1
                continue

            if _LIST_LINE.match(line):
                if buffer:
                    emit(BlockKind.PARAGRAPH, " ".join(buffer))
                    buffer.clear()
                emit(BlockKind.LIST_ITEM, _LIST_LINE.sub("", line))
                index += 1
                continue

            if not stripped:
                if buffer:
                    body = " ".join(buffer)
                    buffer.clear()
                    if in_references or looks_like_reference(body):
                        document.references.append(normalise_text(body)[:1000])
                        emit(BlockKind.REFERENCE, body)
                    else:
                        emit(BlockKind.PARAGRAPH, body)
                index += 1
                continue

            buffer.append(stripped)
            index += 1

        if buffer:
            body = " ".join(buffer)
            if in_references or looks_like_reference(body):
                document.references.append(normalise_text(body)[:1000])
                emit(BlockKind.REFERENCE, body)
            else:
                emit(BlockKind.PARAGRAPH, body)

        # The first heading, or the first line, serves as a title.
        first_heading = next(
            (b.text for b in document.blocks if b.kind is BlockKind.HEADING), None
        )
        document.title = first_heading or (
            normalise_text(lines[0])[:600] if lines and lines[0].strip() else None
        )
        return document.finalise()


# --- helpers ---------------------------------------------------------------


def _walk_json(node: object, path: str, depth: int):
    """Yield ``(path, scalar)`` for every leaf value."""
    if depth > MAX_DEPTH:
        return
    if isinstance(node, dict):
        for key, value in node.items():
            child = f"{path}.{key}" if path else str(key)
            yield from _walk_json(value, child, depth + 1)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk_json(value, f"{path}[{index}]", depth + 1)
    elif node is not None and node != "":
        yield path, node


def _xml_path(element, root) -> str:
    """Dotted path from the root to an element, using local names."""
    parts: list[str] = []
    current = element
    while current is not None:
        parts.append(etree.QName(current).localname)
        if current is root:
            break
        current = current.getparent()
    return ".".join(reversed(parts))


__all__ = ["JsonExtractor", "PlainTextExtractor", "XmlExtractor"]
