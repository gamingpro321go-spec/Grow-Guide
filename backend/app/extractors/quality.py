"""Extraction quality scoring.

An extraction that "succeeded" can still be useless: a PDF may yield three
characters per page, an HTML page may yield nothing but a cookie banner, a
spreadsheet may be entirely empty. Scoring makes that measurable, so a
reviewer's queue can be ordered by how likely a document is to be usable and
so a systematically broken source becomes visible.

The score is advisory. It never causes a document to be discarded: a low score
routes a document to review, and the reasons are always recorded alongside it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.extractors.base import BlockKind, ExtractedDocument, IssueSeverity

# A document scoring below this is unlikely to be usable as-is.
POOR_THRESHOLD = 0.35
# At or above this, the extraction looks structurally sound.
GOOD_THRESHOLD = 0.70


@dataclass
class ExtractionQuality:
    """A 0..1 score with the reasoning that produced it."""

    score: float
    grade: str
    signals: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)

    @property
    def is_poor(self) -> bool:
        return self.score < POOR_THRESHOLD

    @property
    def needs_review(self) -> bool:
        return self.score < GOOD_THRESHOLD

    def as_dict(self) -> dict:
        return {
            "score": round(self.score, 3),
            "grade": self.grade,
            "signals": {k: round(v, 3) for k, v in self.signals.items()},
            "reasons": self.reasons,
            "thresholds": {"poor": POOR_THRESHOLD, "good": GOOD_THRESHOLD},
        }


def score_extraction(document: ExtractedDocument) -> ExtractionQuality:
    """Score how usable an extraction looks.

    Signals are weighted rather than averaged, because they are not equally
    informative: a document with no recoverable text is unusable regardless of
    how much metadata it carries.
    """
    signals: dict[str, float] = {}
    reasons: list[str] = []

    # --- text volume, the dominant signal --------------------------------
    characters = document.character_count
    if characters == 0:
        signals["text_volume"] = 0.0
        reasons.append("No text was recovered.")
    elif characters < 200:
        signals["text_volume"] = 0.25
        reasons.append(f"Only {characters} characters were recovered.")
    elif characters < 1000:
        signals["text_volume"] = 0.6
    else:
        signals["text_volume"] = 1.0

    # --- per-page density, for paginated formats -------------------------
    if document.page_count:
        per_page = characters / max(document.page_count, 1)
        if per_page < 40:
            signals["page_density"] = 0.0
            reasons.append(
                f"{per_page:.0f} characters per page suggests a missing or "
                "partial text layer."
            )
        elif per_page < 300:
            signals["page_density"] = 0.5
        else:
            signals["page_density"] = 1.0

    # --- structure --------------------------------------------------------
    if document.blocks:
        structured = sum(
            1
            for b in document.blocks
            if b.kind
            in (
                BlockKind.HEADING,
                BlockKind.TITLE,
                BlockKind.LIST_ITEM,
                BlockKind.TABLE,
            )
        )
        signals["structure"] = min(1.0, structured / max(len(document.blocks) * 0.2, 1))
        if document.heading_count == 0 and len(document.blocks) > 5:
            reasons.append("No headings were identified; sections cannot be cited.")
    else:
        signals["structure"] = 0.0
        reasons.append("No structural blocks were produced.")

    # --- bibliographic metadata ------------------------------------------
    present = sum(
        1
        for value in (
            document.title,
            document.authors or None,
            document.published_on,
            document.publisher,
        )
        if value
    )
    signals["metadata"] = present / 4
    if not document.title:
        reasons.append("No document title was found.")

    # --- language identification ------------------------------------------
    signals["language"] = 1.0 if document.language else 0.0
    if not document.language:
        reasons.append("Document language could not be determined.")

    # --- recorded problems -------------------------------------------------
    errors = sum(1 for i in document.issues if i.severity is IssueSeverity.ERROR)
    warnings = sum(1 for i in document.issues if i.severity is IssueSeverity.WARNING)
    signals["cleanliness"] = max(0.0, 1.0 - (errors * 0.5 + warnings * 0.15))
    if errors:
        reasons.append(f"{errors} extraction error(s) were recorded.")

    # --- combine -----------------------------------------------------------
    weights = {
        "text_volume": 0.35,
        "page_density": 0.15,
        "structure": 0.15,
        "metadata": 0.10,
        "language": 0.05,
        "cleanliness": 0.20,
    }
    available = {k: v for k, v in weights.items() if k in signals}
    total_weight = sum(available.values())
    score = (
        sum(signals[k] * w for k, w in available.items()) / total_weight
        if total_weight
        else 0.0
    )

    # A scanned document is not a bad extraction, it is an unread one. It gets
    # a floor of zero and an unambiguous reason, so it is never mistaken for a
    # document that was read and found wanting.
    if document.needs_ocr and characters == 0:
        score = 0.0
        reasons.append(
            "Document has no text layer and OCR did not produce usable text; "
            "it requires human reading."
        )

    if score >= GOOD_THRESHOLD:
        grade = "good"
    elif score >= POOR_THRESHOLD:
        grade = "fair"
    else:
        grade = "poor"

    return ExtractionQuality(
        score=round(score, 4), grade=grade, signals=signals, reasons=reasons
    )


__all__ = [
    "GOOD_THRESHOLD",
    "POOR_THRESHOLD",
    "ExtractionQuality",
    "score_extraction",
]
