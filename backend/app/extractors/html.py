"""HTML extraction.

Produces structured blocks rather than a wall of text: headings keep their
depth, lists keep their items, tables keep their grid, and every block records
the heading path it sits under. That structure is what makes a later claim
citable as "section X of document Y" instead of "somewhere in this page".

Main-content detection removes navigation, headers, footers and sidebars. On
the older institutional portals this platform targets, that boilerplate often
outweighs the article, so leaving it in would swamp both search and any AI
input with menu text.
"""
from __future__ import annotations

import re
from datetime import date, datetime

from bs4 import BeautifulSoup, Tag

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

# Stripped entirely: these never contain document content.
_DROP_TAGS = (
    "script",
    "style",
    "noscript",
    "template",
    "svg",
    "canvas",
    "iframe",
    "form",
    "button",
    "select",
    "textarea",
)

# Elements and class/id tokens that mark site chrome rather than content.
_CHROME_TAGS = ("nav", "header", "footer", "aside")
_CHROME_TOKENS = (
    "nav",
    "navigation",
    "menu",
    "sidebar",
    "side-bar",
    "breadcrumb",
    "header",
    "footer",
    "banner",
    "advert",
    "advertisement",
    "cookie",
    "social",
    "share",
    "related-links",
    "skip-link",
    "pagination",
    "site-map",
    "sitemap",
)

# Containers that usually hold the article itself, best candidate first.
_CONTENT_SELECTORS = (
    "main",
    "article",
    '[role="main"]',
    "#content",
    "#main-content",
    "#maincontent",
    ".content",
    ".main-content",
    ".post-content",
    ".entry-content",
    ".article-body",
    "#primary",
)

_HEADING_TAGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}

_DATE_PATTERNS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%d %B %Y",
    "%B %d, %Y",
    "%d %b %Y",
    "%b %d, %Y",
)

_REFERENCE_HEADINGS = re.compile(
    r"^\s*(references|bibliography|works cited|literature cited|citations)\s*$",
    re.IGNORECASE,
)


def parse_date_text(value: str | None) -> date | None:
    """Parse a date string, or return ``None``. Never guesses a partial date."""
    if not value:
        return None
    candidate = value.strip()[:40]
    # ISO 8601 with a time component, as used by most meta tags.
    try:
        return datetime.fromisoformat(candidate.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for pattern in _DATE_PATTERNS:
        try:
            return datetime.strptime(candidate, pattern).date()
        except ValueError:
            continue
    return None


def _token_bag(element: Tag) -> str:
    """Lower-cased class and id tokens of an element, for chrome detection."""
    tokens = list(element.get("class") or [])
    if element.get("id"):
        tokens.append(str(element["id"]))
    if element.get("role"):
        tokens.append(str(element["role"]))
    return " ".join(tokens).lower()


def _is_chrome(element: Tag) -> bool:
    if element.name in _CHROME_TAGS:
        return True
    bag = _token_bag(element)
    return any(token in bag for token in _CHROME_TOKENS)


class HtmlExtractor(DocumentExtractor):
    """Structured extraction from an HTML document."""

    name = "html"
    media_types = ("text/html", "application/xhtml+xml")
    extensions = (".html", ".htm", ".xhtml")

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
            media_type=media_type or "text/html",
            source_url=source_url,
            filename=filename,
        )

        html = self._decode(payload, document)
        try:
            soup = BeautifulSoup(html, "lxml")
        except Exception as exc:  # pragma: no cover - lxml is very tolerant
            raise ExtractionFailedError(f"HTML could not be parsed: {exc}") from exc

        self._read_metadata(soup, document)

        for tag in soup.find_all(_DROP_TAGS):
            tag.decompose()

        root = self._main_content(soup, document)

        # The ORIGINAL text is taken from the DOM before any block is
        # normalised. Building it from the normalised blocks instead would make
        # raw_text and cleaned_text identical, and the document would then have
        # no record of what the publisher actually served -- which is the thing
        # the separation exists to preserve.
        document.raw_text = root.get_text("\n", strip=False)

        self._walk(root, document)
        document.finalise()

        if document.character_count == 0:
            document.add_issue(
                IssueSeverity.WARNING,
                "html",
                "No textual content was recovered from this HTML document.",
            )
        return document

    # --- helpers ---------------------------------------------------------

    def _decode(self, payload: bytes, document: ExtractedDocument) -> str:
        """Decode bytes to text, honouring a declared charset where present."""
        # A meta charset appears in the first kilobyte by specification.
        head = payload[:2048].decode("ascii", errors="ignore").lower()
        match = re.search(r'charset=["\']?([a-z0-9_\-]+)', head)
        encodings = [match.group(1)] if match else []
        encodings += ["utf-8", "cp1252", "latin-1"]
        for encoding in encodings:
            try:
                return payload.decode(encoding)
            except (UnicodeDecodeError, LookupError):
                continue
        document.add_issue(
            IssueSeverity.WARNING,
            "decode",
            "Byte sequence was not valid in any attempted encoding; "
            "undecodable bytes were replaced.",
        )
        return payload.decode("utf-8", errors="replace")

    def _read_metadata(self, soup: BeautifulSoup, document: ExtractedDocument) -> None:
        if soup.title and soup.title.string:
            document.title = soup.title.string.strip()[:600] or None

        meta: dict[str, str] = {}
        for tag in soup.find_all("meta"):
            key = (tag.get("name") or tag.get("property") or "").strip().lower()
            value = (tag.get("content") or "").strip()
            if key and value:
                meta.setdefault(key, value)

        # Prefer explicit document metadata over the <title>, which often
        # carries the site name as well.
        for key in ("citation_title", "dc.title", "og:title"):
            if meta.get(key):
                document.title = meta[key][:600]
                break

        authors: list[str] = []
        # citation_author carries ONE author per tag and repeats for more, so
        # its value is taken verbatim. Splitting it on commas would turn the
        # standard "Surname, Initials" form into two fictional people.
        for tag in soup.find_all("meta", attrs={"name": "citation_author"}):
            value = (tag.get("content") or "").strip()
            if value:
                authors.append(value[:300])
        # The generic fields may list several authors. Only semicolons and
        # " and " are treated as separators, for the same reason.
        if not authors:
            for key in ("author", "dc.creator", "article:author"):
                if meta.get(key):
                    authors.extend(
                        part.strip()[:300]
                        for part in re.split(r";| and ", meta[key])
                        if part.strip()
                    )
        document.authors = list(dict.fromkeys(authors))[:50]

        for key in ("citation_publisher", "dc.publisher", "og:site_name", "publisher"):
            if meta.get(key):
                document.publisher = meta[key][:300]
                break

        for key in (
            "citation_publication_date",
            "citation_date",
            "article:published_time",
            "dc.date",
            "date",
        ):
            if meta.get(key):
                document.published_on_text = meta[key][:100]
                document.published_on = parse_date_text(meta[key])
                if document.published_on:
                    break

        html_tag = soup.find("html")
        if html_tag is not None:
            declared = html_tag.get("lang") or html_tag.get("xml:lang")
            if declared:
                document.language = str(declared).strip().lower()[:16]

        canonical = soup.find("link", rel="canonical")
        if canonical and canonical.get("href"):
            document.metadata["canonical_url"] = canonical["href"][:2048]
        if meta:
            document.metadata["meta_tags"] = dict(list(meta.items())[:60])

    def _main_content(self, soup: BeautifulSoup, document: ExtractedDocument) -> Tag:
        """Pick the element most likely to contain the article."""
        body = soup.body or soup

        best: Tag | None = None
        best_length = 0
        for selector in _CONTENT_SELECTORS:
            for candidate in body.select(selector):
                if _is_chrome(candidate):
                    continue
                length = len(candidate.get_text(" ", strip=True))
                if length > best_length:
                    best, best_length = candidate, length

        whole_length = len(body.get_text(" ", strip=True))
        # Only trust a container if it holds a meaningful share of the page;
        # a tiny "#content" wrapper around a menu is worse than the whole body.
        if best is not None and best_length >= max(200, whole_length * 0.25):
            document.metadata["main_content_selector"] = best.name
            root = best
        else:
            root = body

        # Whatever the root, strip chrome inside it.
        removed = 0
        for element in list(root.find_all(True)):
            if element.parent is None:
                continue
            if _is_chrome(element):
                element.decompose()
                removed += 1
        if removed:
            document.metadata["chrome_elements_removed"] = removed
        return root

    def _walk(self, root: Tag, document: ExtractedDocument) -> None:
        """Walk the DOM in order, emitting blocks, tables and image refs."""
        headings: list[tuple[int, str]] = []
        ordinal = 0
        table_ordinal = 0
        image_ordinal = 0
        in_references = False
        seen_tables: set[int] = set()

        for element in root.find_all(
            [
                *(_HEADING_TAGS),
                "p",
                "li",
                "table",
                "figcaption",
                "caption",
                "blockquote",
                "pre",
                "dt",
                "dd",
                "img",
            ]
        ):
            # Skip nodes already consumed as part of an emitted table.
            if any(id(parent) in seen_tables for parent in element.parents):
                continue

            if element.name == "img":
                src = (element.get("src") or element.get("data-src") or "").strip()
                if not src or src.startswith("data:"):
                    continue
                document.images.append(
                    ExtractedImageRef(
                        ordinal=image_ordinal,
                        url=src[:2048],
                        alt_text=(element.get("alt") or "").strip()[:2000] or None,
                        caption=self._figure_caption(element),
                        width=_int_or_none(element.get("width")),
                        height=_int_or_none(element.get("height")),
                        page_number=None,
                    )
                )
                image_ordinal += 1
                continue

            if element.name == "table":
                table = self._read_table(
                    element, table_ordinal, section_path_for(headings)
                )
                if table is not None:
                    document.tables.append(table)
                    document.blocks.append(
                        ExtractedBlock(
                            kind=BlockKind.TABLE,
                            text=_table_as_text(table),
                            ordinal=ordinal,
                            page_number=None,
                            section_path=section_path_for(headings),
                            extra={"table_ordinal": table.ordinal},
                        )
                    )
                    ordinal += 1
                    table_ordinal += 1
                seen_tables.add(id(element))
                continue

            text = normalise_text(element.get_text(" ", strip=True))
            if not text:
                continue

            if element.name in _HEADING_TAGS:
                level = _HEADING_TAGS[element.name]
                while headings and headings[-1][0] >= level:
                    headings.pop()
                headings.append((level, text[:300]))
                in_references = bool(_REFERENCE_HEADINGS.match(text))
                document.blocks.append(
                    ExtractedBlock(
                        kind=BlockKind.HEADING,
                        text=text,
                        ordinal=ordinal,
                        level=level,
                        section_path=section_path_for(headings),
                        language=primary_language(text),
                    )
                )
                ordinal += 1
                continue

            if in_references or looks_like_reference(text):
                document.references.append(text[:1000])
                kind = BlockKind.REFERENCE
            elif element.name in ("figcaption", "caption"):
                kind = BlockKind.CAPTION
            elif element.name == "li":
                kind = BlockKind.LIST_ITEM
            elif element.name == "blockquote":
                kind = BlockKind.QUOTE
            elif element.name == "pre":
                kind = BlockKind.CODE
            else:
                kind = BlockKind.PARAGRAPH

            document.blocks.append(
                ExtractedBlock(
                    kind=kind,
                    text=text,
                    ordinal=ordinal,
                    page_number=None,
                    section_path=section_path_for(headings),
                    language=primary_language(text),
                )
            )
            ordinal += 1

        for anchor in root.find_all("a", href=True):
            href = str(anchor["href"]).strip()
            if href and not href.startswith(("#", "javascript:", "mailto:", "tel:")):
                document.links.append(href[:2048])
        document.links = list(dict.fromkeys(document.links))[:500]

    @staticmethod
    def _figure_caption(element: Tag) -> str | None:
        figure = element.find_parent("figure")
        if figure is None:
            return None
        caption = figure.find("figcaption")
        return normalise_text(caption.get_text(" ", strip=True))[:2000] if caption else None

    @staticmethod
    def _read_table(
        element: Tag, ordinal: int, section_path: str | None
    ) -> ExtractedTable | None:
        """Read a table's grid, keeping rows and columns paired."""
        rows: list[list[str]] = []
        for tr in element.find_all("tr"):
            cells = [
                normalise_text(cell.get_text(" ", strip=True))
                for cell in tr.find_all(["td", "th"])
            ]
            if any(cell for cell in cells):
                rows.append(cells)
        if not rows:
            return None

        headers: list[str] = []
        head = element.find("thead")
        if head is not None and rows:
            headers = rows.pop(0)
        else:
            first = element.find("tr")
            # A first row made entirely of <th> is a header row.
            if first is not None and first.find("th") and not first.find("td"):
                headers = rows.pop(0) if rows else []

        caption_tag = element.find("caption")
        caption = (
            normalise_text(caption_tag.get_text(" ", strip=True))[:1000]
            if caption_tag
            else None
        )
        # A single-column "table" is almost always a layout artefact.
        widths = {len(r) for r in rows if r}
        return ExtractedTable(
            ordinal=ordinal,
            headers=headers,
            rows=rows,
            caption=caption,
            section_path=section_path,
            is_partial=len(widths) > 1,
            extra={"used_for_layout": widths == {1}},
        )


def _int_or_none(value: object) -> int | None:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if 0 < number < 100_000 else None


def _table_as_text(table: ExtractedTable) -> str:
    """A readable rendering of a table, for the block stream and for search.

    The structured grid remains available on the table itself; this is the
    human- and index-friendly projection of it.
    """
    lines: list[str] = []
    if table.caption:
        lines.append(table.caption)
    if table.headers:
        lines.append(" | ".join(table.headers))
    lines.extend(" | ".join(row) for row in table.rows)
    return "\n".join(lines)


__all__ = ["HtmlExtractor", "parse_date_text"]
