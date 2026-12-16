"""Pluggable OCR interface.

**No OCR engine is bundled or available in this deployment.** Tesseract is not
installed, so :class:`NullOcrEngine` is the active engine and every OCR request
is reported as *unavailable* rather than silently returning nothing.

That distinction is the entire point of this module. A scanned document which
cannot be read must stay visibly unread:

* it is never recorded as an empty document;
* it is never given fabricated or partial text;
* its document status becomes ``needs_review``, not ``extracted``.

Substituting inaccurate OCR output for real text is worse than having no text
at all, because a downstream claim would then carry a citation to a page whose
content was never actually read. Every OCR result therefore carries a
confidence and an explicit engine name, and a low-confidence result is flagged
for human reading rather than accepted.

Adding an engine
----------------
Implement :class:`OcrEngine` and register it::

    register_ocr_engine(TesseractOcrEngine(languages=("eng", "tam")))

A Tesseract implementation is provided below but stays inactive until both the
``pytesseract`` package and the ``tesseract`` binary (with the ``tam`` and
``eng`` language packs) are present.
"""
from __future__ import annotations

import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

# Below this mean confidence, OCR output is treated as unreliable: it is
# retained for a reviewer to look at but must not be promoted to document text.
MIN_ACCEPTABLE_CONFIDENCE = 0.70


@dataclass
class OcrPageResult:
    """OCR output for one page."""

    page_number: int
    text: str = ""
    confidence: float | None = None
    language: str | None = None
    error: str | None = None

    def as_dict(self) -> dict:
        return {
            "page_number": self.page_number,
            "characters": len(self.text),
            "confidence": self.confidence,
            "language": self.language,
            "error": self.error,
        }


@dataclass
class OcrResult:
    """OCR output for a whole document."""

    engine: str
    available: bool
    pages: list[OcrPageResult] = field(default_factory=list)
    # Why OCR could not run, when ``available`` is False.
    unavailable_reason: str | None = None

    @property
    def text(self) -> str:
        return "\n\n".join(page.text for page in self.pages if page.text)

    @property
    def mean_confidence(self) -> float | None:
        scores = [p.confidence for p in self.pages if p.confidence is not None]
        return sum(scores) / len(scores) if scores else None

    @property
    def is_reliable(self) -> bool:
        """Whether this output may be used as document text.

        Unavailable OCR is never reliable, and neither is output whose mean
        confidence sits below the acceptance threshold.
        """
        if not self.available or not self.text.strip():
            return False
        confidence = self.mean_confidence
        return confidence is not None and confidence >= MIN_ACCEPTABLE_CONFIDENCE

    def as_dict(self) -> dict:
        return {
            "engine": self.engine,
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
            "page_count": len(self.pages),
            "mean_confidence": self.mean_confidence,
            "is_reliable": self.is_reliable,
            "characters": len(self.text),
            "pages": [p.as_dict() for p in self.pages],
        }


class OcrEngine(ABC):
    """An OCR backend."""

    name: str = "abstract"
    #: ISO 639-2 codes the engine is configured for, e.g. ("eng", "tam").
    languages: tuple[str, ...] = ()

    @abstractmethod
    def is_available(self) -> tuple[bool, str | None]:
        """Return ``(available, reason_if_not)``."""

    @abstractmethod
    def recognise(
        self, payload: bytes, *, media_type: str, page_numbers: list[int] | None = None
    ) -> OcrResult:
        """Run OCR over a document or image."""


class NullOcrEngine(OcrEngine):
    """The default engine: reports that OCR is unavailable.

    It returns an explicit unavailable result instead of empty text, so a
    scanned document is routed to human review rather than appearing to have
    been read and found blank.
    """

    name = "unavailable"
    languages = ()

    def is_available(self) -> tuple[bool, str | None]:
        return False, (
            "No OCR engine is configured. Scanned documents cannot be read in "
            "this deployment. Install Tesseract with the 'eng' and 'tam' "
            "language packs plus the pytesseract package, then register "
            "TesseractOcrEngine."
        )

    def recognise(
        self, payload: bytes, *, media_type: str, page_numbers: list[int] | None = None
    ) -> OcrResult:
        _available, reason = self.is_available()
        return OcrResult(
            engine=self.name, available=False, unavailable_reason=reason, pages=[]
        )


class TesseractOcrEngine(OcrEngine):
    """Tesseract-backed OCR, including Tamil when the ``tam`` pack is present.

    Inactive unless both the Python binding and the native binary are
    installed. ``is_available`` reports precisely which part is missing rather
    than failing at call time.
    """

    name = "tesseract"

    def __init__(self, languages: tuple[str, ...] = ("eng", "tam")) -> None:
        self.languages = languages

    def is_available(self) -> tuple[bool, str | None]:
        try:
            import pytesseract  # noqa: F401
        except ImportError:
            return False, "The pytesseract package is not installed."
        if shutil.which("tesseract") is None:
            return False, "The tesseract binary is not on PATH."
        try:
            import pytesseract as pt

            installed = set(pt.get_languages(config=""))
        except Exception as exc:  # pragma: no cover - depends on local install
            return False, f"Tesseract language list unavailable: {type(exc).__name__}"
        missing = [code for code in self.languages if code not in installed]
        if missing:
            return False, f"Tesseract language packs missing: {', '.join(missing)}"
        return True, None

    def recognise(
        self, payload: bytes, *, media_type: str, page_numbers: list[int] | None = None
    ) -> OcrResult:
        available, reason = self.is_available()
        if not available:
            return OcrResult(
                engine=self.name, available=False, unavailable_reason=reason
            )

        # Imported lazily so the module stays importable without the engine.
        import io

        import pytesseract
        from PIL import Image

        result = OcrResult(engine=self.name, available=True)
        language = "+".join(self.languages)

        if media_type == "application/pdf":
            # Rasterising a PDF needs a renderer (pdf2image/poppler or PyMuPDF)
            # that is deliberately not a dependency here. Reported rather than
            # half-attempted.
            return OcrResult(
                engine=self.name,
                available=False,
                unavailable_reason=(
                    "PDF rasterisation is not configured. Install PyMuPDF or "
                    "pdf2image with poppler to OCR scanned PDFs."
                ),
            )

        try:
            image = Image.open(io.BytesIO(payload))
            data = pytesseract.image_to_data(
                image, lang=language, output_type=pytesseract.Output.DICT
            )
            words = [
                (text, int(conf))
                for text, conf in zip(data["text"], data["conf"], strict=False)
                if text.strip() and str(conf).lstrip("-").isdigit() and int(conf) >= 0
            ]
            text = " ".join(word for word, _ in words)
            confidence = (
                sum(conf for _, conf in words) / (len(words) * 100) if words else None
            )
            result.pages.append(
                OcrPageResult(
                    page_number=1,
                    text=text,
                    confidence=confidence,
                    language=language,
                )
            )
        except Exception as exc:  # pragma: no cover - depends on local install
            result.pages.append(
                OcrPageResult(page_number=1, error=f"{type(exc).__name__}: {exc}")
            )
        return result


# --- registry --------------------------------------------------------------

_engine: OcrEngine = NullOcrEngine()


def register_ocr_engine(engine: OcrEngine) -> None:
    """Install the process-wide OCR engine."""
    global _engine
    _engine = engine


def get_ocr_engine() -> OcrEngine:
    return _engine


def reset_ocr_engine() -> None:
    """Restore the default (unavailable) engine. Used by tests."""
    register_ocr_engine(NullOcrEngine())


def ocr_status() -> dict:
    """Non-secret description of OCR availability, for the health endpoints."""
    engine = get_ocr_engine()
    available, reason = engine.is_available()
    return {
        "engine": engine.name,
        "available": available,
        "reason": reason,
        "languages": list(engine.languages),
        "minimum_confidence": MIN_ACCEPTABLE_CONFIDENCE,
        "policy": (
            "Unavailable or low-confidence OCR is never substituted for document "
            "text; the document is routed to human review instead."
        ),
    }


__all__ = [
    "MIN_ACCEPTABLE_CONFIDENCE",
    "NullOcrEngine",
    "OcrEngine",
    "OcrPageResult",
    "OcrResult",
    "TesseractOcrEngine",
    "get_ocr_engine",
    "ocr_status",
    "register_ocr_engine",
    "reset_ocr_engine",
]
