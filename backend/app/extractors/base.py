"""Format-agnostic extraction contract.

Every extractor turns one document's bytes into an :class:`ExtractedDocument`:
an ordered sequence of structural blocks plus tables, image references and
bibliographic metadata. Nothing here is format-specific, so a new format is
added by implementing :class:`DocumentExtractor` and registering it.

Two invariants hold across every extractor:

* **Original text is preserved separately from cleaned text.** ``raw_text`` is
  what came out of the file; ``cleaned_text`` is the normalised form used for
  hashing, search and AI input. Cleaning is never destructive to the original.
* **Nothing is invented.** A field the document does not contain stays
  ``None``. An extractor that cannot read a region records an
  :class:`ExtractionIssue` rather than guessing, so extraction quality is
  measurable instead of assumed.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from enum import Enum

EXTRACTOR_API_VERSION = "1.0.0"


class BlockKind(str, Enum):
    """Structural role of a block of document content."""

    TITLE = "title"
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST_ITEM = "list_item"
    TABLE = "table"
    CAPTION = "caption"
    REFERENCE = "reference"
    QUOTE = "quote"
    CODE = "code"
    FOOTNOTE = "footnote"
    # Text the extractor recovered but could not classify.
    UNKNOWN = "unknown"


class IssueSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class ExtractionIssue:
    """Something the extractor could not do, recorded rather than hidden."""

    severity: IssueSeverity
    stage: str
    message: str
    page_number: int | None = None

    def as_dict(self) -> dict:
        return {
            "severity": self.severity.value,
            "stage": self.stage,
            "message": self.message,
            "page_number": self.page_number,
        }


@dataclass(frozen=True)
class ExtractedBlock:
    """One ordered piece of document content."""

    kind: BlockKind
    text: str
    ordinal: int
    # Heading depth (1 = top level). None for non-headings.
    level: int | None = None
    page_number: int | None = None
    # Dotted path of enclosing headings, e.g. "Cultivation > Irrigation".
    section_path: str | None = None
    language: str | None = None
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "kind": self.kind.value,
            "text": self.text,
            "ordinal": self.ordinal,
            "level": self.level,
            "page_number": self.page_number,
            "section_path": self.section_path,
            "language": self.language,
            "extra": self.extra,
        }


@dataclass(frozen=True)
class ExtractedTable:
    """A table with its structure intact.

    Rows are kept as lists of cell strings rather than being flattened into
    prose: an agronomic table's meaning lives in its row/column relationship,
    and flattening it silently destroys the units and the pairing.
    """

    ordinal: int
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    caption: str | None = None
    page_number: int | None = None
    section_path: str | None = None
    # Set when the extractor could only recover a partial grid.
    is_partial: bool = False
    extra: dict = field(default_factory=dict)

    @property
    def column_count(self) -> int:
        widths = [len(self.headers)] + [len(row) for row in self.rows]
        return max(widths) if widths else 0

    @property
    def row_count(self) -> int:
        return len(self.rows)

    def as_dict(self) -> dict:
        return {
            "ordinal": self.ordinal,
            "headers": self.headers,
            "rows": self.rows,
            "caption": self.caption,
            "page_number": self.page_number,
            "section_path": self.section_path,
            "is_partial": self.is_partial,
            "row_count": self.row_count,
            "column_count": self.column_count,
            "extra": self.extra,
        }


@dataclass(frozen=True)
class ExtractedImageRef:
    """Image METADATA only.

    An image reference is never accompanied by the binary. Downloading an
    image requires a separate image-level permission on the source, which is
    enforced well above this layer; recording that an image exists is not the
    same as being allowed to copy it.
    """

    ordinal: int
    url: str | None = None
    alt_text: str | None = None
    caption: str | None = None
    width: int | None = None
    height: int | None = None
    mime_type: str | None = None
    page_number: int | None = None
    # Identifier inside a container format (e.g. the DOCX relationship id).
    internal_ref: str | None = None
    byte_size: int | None = None

    def as_dict(self) -> dict:
        return {
            "ordinal": self.ordinal,
            "url": self.url,
            "alt_text": self.alt_text,
            "caption": self.caption,
            "width": self.width,
            "height": self.height,
            "mime_type": self.mime_type,
            "page_number": self.page_number,
            "internal_ref": self.internal_ref,
            "byte_size": self.byte_size,
        }


@dataclass
class ExtractedDocument:
    """The complete result of extracting one document."""

    # --- provenance -------------------------------------------------------
    extractor: str
    extractor_version: str = EXTRACTOR_API_VERSION
    media_type: str | None = None
    source_url: str | None = None
    filename: str | None = None

    # --- bibliographic metadata, only when the document states it ---------
    title: str | None = None
    authors: list[str] = field(default_factory=list)
    publisher: str | None = None
    published_on: date | None = None
    published_on_text: str | None = None
    language: str | None = None
    detected_languages: dict[str, int] = field(default_factory=dict)
    page_count: int | None = None

    # --- content ----------------------------------------------------------
    blocks: list[ExtractedBlock] = field(default_factory=list)
    tables: list[ExtractedTable] = field(default_factory=list)
    images: list[ExtractedImageRef] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)

    # Verbatim text as produced by the parser, before normalisation.
    raw_text: str = ""
    # Normalised text: NFC, collapsed whitespace, de-hyphenated line breaks.
    cleaned_text: str = ""

    # --- quality and failures --------------------------------------------
    issues: list[ExtractionIssue] = field(default_factory=list)
    # True when a PDF (or image-only container) carries no recoverable text
    # layer. Such a document needs OCR; it is NOT reported as empty.
    is_scanned: bool = False
    needs_ocr: bool = False
    ocr_applied: bool = False
    ocr_confidence: float | None = None
    metadata: dict = field(default_factory=dict)

    # --- derived ----------------------------------------------------------

    @property
    def content_sha256(self) -> str:
        """Stable hash of the cleaned text, for duplicate detection."""
        return hashlib.sha256(self.cleaned_text.encode("utf-8")).hexdigest()

    @property
    def character_count(self) -> int:
        return len(self.cleaned_text)

    @property
    def word_count(self) -> int:
        return len(self.cleaned_text.split())

    @property
    def heading_count(self) -> int:
        return sum(
            1 for b in self.blocks if b.kind in (BlockKind.HEADING, BlockKind.TITLE)
        )

    @property
    def paragraph_count(self) -> int:
        return sum(1 for b in self.blocks if b.kind is BlockKind.PARAGRAPH)

    @property
    def has_errors(self) -> bool:
        return any(i.severity is IssueSeverity.ERROR for i in self.issues)

    def add_issue(
        self,
        severity: IssueSeverity,
        stage: str,
        message: str,
        page_number: int | None = None,
    ) -> None:
        self.issues.append(ExtractionIssue(severity, stage, message, page_number))

    def finalise(self) -> ExtractedDocument:
        """Derive ``cleaned_text`` and the language summary from the blocks.

        Called by every extractor as its last step, so the normalisation rules
        live in exactly one place.
        """
        if not self.raw_text:
            self.raw_text = "\n\n".join(b.text for b in self.blocks if b.text)
        self.cleaned_text = normalise_text(self.raw_text)
        if not self.detected_languages:
            self.detected_languages = detect_languages(self.cleaned_text)
        if self.language is None and self.detected_languages:
            self.language = max(self.detected_languages, key=self.detected_languages.get)
        return self

    def metadata_summary(self) -> dict:
        """Serialisable summary stored alongside the document row."""
        return {
            "extractor": self.extractor,
            "extractor_version": self.extractor_version,
            "media_type": self.media_type,
            "page_count": self.page_count,
            "character_count": self.character_count,
            "word_count": self.word_count,
            "block_count": len(self.blocks),
            "heading_count": self.heading_count,
            "paragraph_count": self.paragraph_count,
            "table_count": len(self.tables),
            "image_count": len(self.images),
            "reference_count": len(self.references),
            "link_count": len(self.links),
            "detected_languages": self.detected_languages,
            "is_scanned": self.is_scanned,
            "needs_ocr": self.needs_ocr,
            "ocr_applied": self.ocr_applied,
            "issues": [i.as_dict() for i in self.issues],
            **self.metadata,
        }


class UnsupportedFormatError(ValueError):
    """No registered extractor handles this media type."""


class ExtractionFailedError(RuntimeError):
    """The document could not be parsed at all."""


class DocumentExtractor(ABC):
    """One format's extractor."""

    #: Short stable name recorded on every document this extractor produces.
    name: str = "abstract"
    #: Media types this extractor claims.
    media_types: tuple[str, ...] = ()
    #: File extensions used as a fallback when the server lies about the type.
    extensions: tuple[str, ...] = ()

    @abstractmethod
    def extract(
        self,
        payload: bytes,
        *,
        filename: str | None = None,
        source_url: str | None = None,
        media_type: str | None = None,
    ) -> ExtractedDocument:
        """Parse ``payload``. Must not raise for recoverable problems.

        Recoverable problems are recorded as issues on the returned document.
        Only a genuinely unparseable payload raises
        :class:`ExtractionFailedError`.
        """


# --- shared text utilities -------------------------------------------------

# Unicode blocks for the Indian scripts the platform targets. Script detection
# is used instead of a statistical language model because these scripts map
# almost one-to-one onto languages, and because it works on a single word --
# which matters for vernacular crop names embedded in English prose.
SCRIPT_RANGES: tuple[tuple[str, int, int], ...] = (
    ("ta", 0x0B80, 0x0BFF),  # Tamil
    ("hi", 0x0900, 0x097F),  # Devanagari (Hindi, Marathi)
    ("bn", 0x0980, 0x09FF),  # Bengali
    ("pa", 0x0A00, 0x0A7F),  # Gurmukhi (Punjabi)
    ("gu", 0x0A80, 0x0AFF),  # Gujarati
    ("or", 0x0B00, 0x0B7F),  # Odia
    ("te", 0x0C00, 0x0C7F),  # Telugu
    ("kn", 0x0C80, 0x0CFF),  # Kannada
    ("ml", 0x0D00, 0x0D7F),  # Malayalam
    ("si", 0x0D80, 0x0DFF),  # Sinhala
)

# Devanagari is shared by several languages; the code reports the script's
# primary language and records the ambiguity rather than guessing.
AMBIGUOUS_SCRIPTS = {"hi": ("hi", "mr", "ne", "sa")}
# Space-like characters, including the non-breaking and typographic spaces
# that PDF producers emit liberally.
_WHITESPACE = re.compile("[ \t\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]+")
_BLANK_LINES = re.compile(r"\n{3,}")
# A hyphen at the end of a line followed by a lowercase continuation is a
# word the typesetter split across lines, not a real hyphen. Tamil is
# caseless, so its whole block counts as a continuation.
_LINE_HYPHEN = re.compile("([^\\W\\d_])-\\n([a-z\u0b80-\u0bff])")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def normalise_text(text: str) -> str:
    """Normalise extracted text without destroying meaning.

    Applies NFC composition (so Tamil and other Indic text compares equal
    regardless of how the producer encoded its combining marks), strips control
    characters, rejoins typesetter hyphenation, and collapses runs of spaces
    and blank lines. Does NOT lowercase, transliterate or strip punctuation:
    those would change the content, and the cleaned text is what reviewers read.
    """
    if not text:
        return ""
    # NFC, not NFKC: NFKC rewrites characters such as ½ and superscripts,
    # which carry real meaning in agronomic units.
    text = unicodedata.normalize("NFC", text)
    text = _CONTROL.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _LINE_HYPHEN.sub(r"\1\2", text)
    text = _WHITESPACE.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = _BLANK_LINES.sub("\n\n", text)
    return text.strip()


def detect_languages(text: str) -> dict[str, int]:
    """Count characters per detected script, as language codes.

    Returns a mapping such as ``{"ta": 180, "en": 42}``. Latin script is
    reported as ``en`` because this platform's Latin-script content is English;
    that assumption is explicit here rather than buried.
    """
    if not text:
        return {}
    counts: dict[str, int] = {}
    for char in text:
        code = ord(char)
        if not char.isalpha():
            continue
        matched = False
        for language, low, high in SCRIPT_RANGES:
            if low <= code <= high:
                counts[language] = counts.get(language, 0) + 1
                matched = True
                break
        if not matched and char.isascii():
            counts["en"] = counts.get("en", 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: -kv[1]))


def primary_language(text: str) -> str | None:
    languages = detect_languages(text)
    return max(languages, key=languages.get) if languages else None


def looks_like_reference(line: str) -> bool:
    """Heuristic: does this line look like a bibliographic reference?

    Deliberately conservative. A false negative leaves a reference classified
    as a paragraph, which is harmless; a false positive would hide real content
    in the reference list.
    """
    stripped = line.strip()
    if len(stripped) < 20 or len(stripped) > 600:
        return False
    signals = 0
    if re.search(r"\(\s*(19|20)\d{2}\s*\)|,\s*(19|20)\d{2}[.,;]", stripped):
        signals += 1
    if re.search(r"\bdoi\b|doi\.org|\bDOI:", stripped, re.IGNORECASE):
        signals += 2
    if re.search(r"\bpp?\.\s*\d+|\bvol\.?\s*\d+|\bno\.?\s*\d+", stripped, re.IGNORECASE):
        signals += 1
    if re.match(r"^\[\d{1,3}\]|^\d{1,3}\.\s+[A-Z]", stripped):
        signals += 1
    # "Surname, A.B." author pattern
    if re.search(r"[A-Z][a-z]+,\s*[A-Z]\.\s*[A-Z]?\.?", stripped):
        signals += 1
    return signals >= 2


def section_path_for(headings: list[tuple[int, str]]) -> str | None:
    """Render the current heading stack as a readable path."""
    return " > ".join(text for _, text in headings) if headings else None
