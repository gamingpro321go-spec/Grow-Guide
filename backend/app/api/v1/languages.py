"""Language coverage and translation provenance.

What this is, stated plainly: a **coverage report**, not a translation engine.
The platform has no translation pipeline, and this endpoint does not pretend
otherwise. It counts what exists in each language across the content that is
already stored, so an operator can see where the gaps are before deciding what
is worth translating.

That distinction matters for a farmer-facing product. Tamil coverage of three
documents and no claims is a very different thing from Tamil support, and a
screen that showed a single "Tamil: enabled" badge would obscure exactly the
difference that determines whether the app is usable in the field.

Translation rows are reported with their provenance and review state, because
a machine-translated dose is not a translated dose until someone qualified has
read it. ``requires_expert_review`` exists on the model for that reason and is
surfaced here rather than averaged away.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import LanguageCoverageResponse, LanguageRowRead
from app.auth.dependencies import require_any_user
from app.database.models import (
    DocumentSection,
    KnowledgeClaim,
    KnowledgeRecord,
    SourceDocument,
    SpeciesName,
    Translation,
    User,
    VerificationStatus,
)
from app.database.session import get_db

router = APIRouter(prefix="/languages", tags=["languages"])

#: Languages the platform is built to serve. Listed explicitly so a language
#: with zero content still appears as a gap rather than silently missing from
#: a report assembled only from what happens to exist.
TARGET_LANGUAGES: dict[str, str] = {
    "en": "English",
    "ta": "Tamil",
}


@router.get("/coverage", response_model=LanguageCoverageResponse)
def get_coverage(
    db: Session = Depends(get_db), _: User = Depends(require_any_user)
) -> LanguageCoverageResponse:
    """Per-language counts across every store that carries a language.

    Measured, never estimated. A language with no content reports zeros rather
    than being omitted, because the gap is the useful part.
    """

    def tally(column) -> dict[str, int]:
        return {
            (row[0] or "unknown"): row[1]
            for row in db.execute(
                select(column, func.count()).group_by(column)
            ).all()
        }

    documents = tally(SourceDocument.language)
    sections = tally(DocumentSection.language)
    claims = tally(KnowledgeClaim.language)
    records = tally(KnowledgeRecord.language)
    species = tally(SpeciesName.language_code)
    translations = tally(Translation.language_code)

    seen = (
        set(TARGET_LANGUAGES)
        | set(documents)
        | set(sections)
        | set(claims)
        | set(records)
        | set(species)
        | set(translations)
    )
    seen.discard("unknown")

    rows: list[LanguageRowRead] = []
    for code in sorted(seen):
        claims_in_language = claims.get(code, 0)
        approved = (
            db.scalar(
                select(func.count())
                .select_from(KnowledgeClaim)
                .where(
                    KnowledgeClaim.language == code,
                    KnowledgeClaim.verification_status.in_(
                        [
                            VerificationStatus.HUMAN_REVIEWED,
                            VerificationStatus.EXPERT_VERIFIED,
                        ]
                    ),
                )
            )
            or 0
        )
        rows.append(
            LanguageRowRead(
                code=code,
                label=TARGET_LANGUAGES.get(code, code),
                is_target=code in TARGET_LANGUAGES,
                documents=documents.get(code, 0),
                sections=sections.get(code, 0),
                knowledge_records=records.get(code, 0),
                claims=claims_in_language,
                approved_claims=approved,
                species_names=species.get(code, 0),
                translations=translations.get(code, 0),
            )
        )

    needing_review = (
        db.scalar(
            select(func.count())
            .select_from(Translation)
            .where(Translation.requires_expert_review.is_(True))
        )
        or 0
    )
    machine = (
        db.scalar(
            select(func.count())
            .select_from(Translation)
            .where(Translation.translation_method == "machine")
        )
        or 0
    )

    return LanguageCoverageResponse(
        languages=rows,
        total_translations=sum(translations.values()),
        machine_translations=machine,
        translations_needing_expert_review=needing_review,
        has_translation_pipeline=False,
        notice=(
            "This is a coverage report, not a translation engine. The platform "
            "has no translation pipeline: these counts describe content that "
            "was already stored in each language, usually because the source "
            "published it that way. Nothing here translates anything."
        ),
        caveats=[
            "A language with documents but no approved claims cannot answer a "
            "farmer's question in that language, however large the document "
            "count looks.",
            "Machine-translated dosages and treatment advice are never "
            "auto-approved. Any translation of high-risk content requires a "
            "subject-matter reviewer, which an administrator cannot "
            "substitute for.",
            "Tamil content normalises correctly throughout the platform, "
            "including entity names, which was fixed after a Unicode category "
            "bug silently stripped vowel signs and the virama.",
        ],
    )
