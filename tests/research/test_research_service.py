"""Research studies, retraction and the research/guidance boundary.

The central property: a research finding is never presented as an extension
recommendation. A single trial is evidence; a package of practices is guidance.
"""
from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models import (
    EvidenceClass,
    EvidenceRecord,
    KnowledgeClaim,
    ResearchStudy,
    SourceDocument,
    User,
    VerificationStatus,
)
from app.research import service as research


def _study(db: Session, title: str, **kw) -> ResearchStudy:
    study, _ = research.register_study(db, title=title, **kw)
    return study


# --- identity -------------------------------------------------------------


def test_the_same_doi_wrapped_differently_is_one_study(db: Session):
    first, created_first = research.register_study(
        db, title="Nitrogen response in transplanted paddy", doi="10.1016/j.fcr.2020.1"
    )
    second, created_second = research.register_study(
        db,
        title="Nitrogen response in transplanted paddy (preprint)",
        doi="https://doi.org/10.1016/J.FCR.2020.1",
    )

    assert created_first is True
    assert created_second is False
    assert first.id == second.id


def test_studies_without_a_doi_are_deduplicated_on_title(db: Session):
    """Extension bulletins and departmental reports often have no DOI."""
    first = _study(db, "Package of practices for paddy, 2024")
    second, created = research.register_study(
        db, title="  Package of Practices for Paddy, 2024.  "
    )

    assert created is False
    assert first.id == second.id


def test_a_title_match_does_not_override_a_differing_doi(db: Session):
    """Two papers can share a title; a DOI is the stronger identity.

    A preprint and its published version are a real case, and collapsing them
    would hide that one has been peer reviewed and the other has not.
    """
    first = _study(db, "Nitrogen response in paddy", doi="10.1016/a.1")
    second, created = research.register_study(
        db, title="Nitrogen response in paddy", doi="10.1016/b.2"
    )

    assert created is True
    assert first.id != second.id


def test_a_malformed_doi_is_refused(db: Session):
    with pytest.raises(research.ResearchError):
        research.register_study(db, title="A study", doi="not-a-doi")


def test_a_study_without_a_title_is_refused(db: Session):
    with pytest.raises(research.ResearchError):
        research.register_study(db, title="   ")


def test_importing_a_paper_is_not_reviewing_it(db: Session):
    study = _study(db, "A study", doi="10.1016/a.1", metadata_source="import")
    assert study.verification_status is VerificationStatus.UNVERIFIED


def test_an_existing_study_is_enriched_not_duplicated(db: Session):
    _study(db, "A study", doi="10.1016/a.1")
    study, created = research.register_study(
        db,
        title="A study",
        doi="10.1016/a.1",
        journal="Field Crops Research",
        findings="Yield rose by 11 percent.",
        peer_reviewed=True,
    )

    assert created is False
    assert study.journal == "Field Crops Research"
    assert study.peer_reviewed is True
    assert db.scalar(select(func.count()).select_from(ResearchStudy)) == 1


# --- duplicate proposals --------------------------------------------------


def test_a_shared_title_with_different_dois_is_flagged_for_review(db: Session):
    first = _study(db, "Nitrogen response in paddy", doi="10.1016/a.1")
    _study(db, "Nitrogen response in paddy", doi="10.1016/b.2")

    matches = research.find_possible_duplicates(db, study=first)
    assert len(matches) == 1
    assert matches[0].basis == "title"
    assert "preprint" in matches[0].reason


def test_merging_moves_evidence_and_keeps_the_merged_row(
    db: Session, claim: KnowledgeClaim, admin_user: User
):
    keep = _study(db, "Published version", doi="10.1016/a.1")
    merge = _study(db, "Preprint version", doi="10.1016/b.2")
    research.cite_study(db, claim=claim, study=merge, actor=admin_user)
    db.commit()

    research.merge_studies(db, keep=keep, merge=merge, reviewer=admin_user)
    db.commit()

    assert merge.duplicate_of_id == keep.id
    assert db.get(ResearchStudy, merge.id) is not None
    moved = db.scalars(
        select(EvidenceRecord).where(EvidenceRecord.research_study_id == keep.id)
    ).all()
    assert len(moved) == 1


def test_a_study_cannot_be_merged_into_itself(db: Session, admin_user: User):
    study = _study(db, "A study")
    with pytest.raises(research.ResearchError):
        research.merge_studies(db, keep=study, merge=study, reviewer=admin_user)


def test_registering_a_merged_doi_returns_the_survivor(db: Session, admin_user: User):
    keep = _study(db, "Published", doi="10.1016/a.1")
    merge = _study(db, "Preprint", doi="10.1016/b.2")
    research.merge_studies(db, keep=keep, merge=merge, reviewer=admin_user)

    resolved, created = research.register_study(db, title="Preprint", doi="10.1016/b.2")
    assert created is False
    assert resolved.id == keep.id


# --- citation -------------------------------------------------------------


def test_citing_a_study_creates_unverified_evidence(
    db: Session, claim: KnowledgeClaim, admin_user: User
):
    """A citation is not a verification."""
    study = _study(
        db,
        "Nitrogen trial",
        doi="10.1016/a.1",
        evidence_class=EvidenceClass.PEER_REVIEWED,
    )
    record = research.cite_study(db, claim=claim, study=study, actor=admin_user)
    db.commit()

    assert record.research_study_id == study.id
    assert record.verification_status is VerificationStatus.UNVERIFIED
    assert record.evidence_class is EvidenceClass.PEER_REVIEWED
    assert record.citation
    assert "10.1016/a.1" in record.citation


def test_a_retracted_study_cannot_be_cited_as_support(
    db: Session, claim: KnowledgeClaim, admin_user: User
):
    study = _study(db, "Withdrawn trial", doi="10.1016/a.1")
    research.mark_retracted(
        db, study=study, reviewer=admin_user, notes="Retracted by the journal, 2025."
    )

    with pytest.raises(research.ResearchError, match="retracted"):
        research.cite_study(db, claim=claim, study=study, actor=admin_user)


def test_a_merged_study_cannot_be_cited(
    db: Session, claim: KnowledgeClaim, admin_user: User
):
    """The citation must resolve, so it has to point at the surviving row."""
    keep = _study(db, "Published", doi="10.1016/a.1")
    merge = _study(db, "Preprint", doi="10.1016/b.2")
    research.merge_studies(db, keep=keep, merge=merge, reviewer=admin_user)

    with pytest.raises(research.ResearchError, match="merged"):
        research.cite_study(db, claim=claim, study=merge, actor=admin_user)


# --- retraction -----------------------------------------------------------


def test_a_retraction_keeps_the_study_and_reports_affected_claims(
    db: Session, claim: KnowledgeClaim, admin_user: User
):
    """Deleting a retracted paper would leave citing claims looking supported."""
    study = _study(db, "Nitrogen trial", doi="10.1016/a.1")
    research.cite_study(db, claim=claim, study=study, actor=admin_user)
    db.commit()

    affected = research.mark_retracted(
        db,
        study=study,
        reviewer=admin_user,
        notes="Retraction notice published in volume 290.",
    )
    db.commit()

    assert db.get(ResearchStudy, study.id) is not None
    assert study.is_retracted is True
    assert study.verification_status is VerificationStatus.DISPUTED
    assert [c.id for c in affected] == [claim.id]


def test_a_retraction_requires_a_note(db: Session, admin_user: User):
    study = _study(db, "A study")
    with pytest.raises(research.ResearchError, match="note"):
        research.mark_retracted(db, study=study, reviewer=admin_user, notes="  ")


# --- the research / guidance boundary -------------------------------------


def test_a_claim_backed_only_by_research_is_not_extension_guidance(
    db: Session, claim: KnowledgeClaim, admin_user: User
):
    """The rule this module exists for.

    However good a trial is, it is a finding. Presenting it as settled
    guidance is how a farmer ends up applying a rate tested on one soil in one
    season.
    """
    study = _study(
        db,
        "Nitrogen trial",
        doi="10.1016/a.1",
        evidence_class=EvidenceClass.PEER_REVIEWED,
    )
    research.cite_study(db, claim=claim, study=study, actor=admin_user)
    db.commit()

    support = research.claim_support(db, claim=claim)
    assert support.primary_research_only is True
    assert support.may_present_as_extension_guidance is False
    assert any("not an extension recommendation" in c for c in support.caveats)


def test_a_single_study_is_reported_as_uncorroborated(
    db: Session, claim: KnowledgeClaim, admin_user: User
):
    study = _study(db, "Nitrogen trial", doi="10.1016/a.1")
    research.cite_study(db, claim=claim, study=study, actor=admin_user)
    db.commit()

    support = research.claim_support(db, claim=claim)
    assert support.corroborated is False
    assert any("single study" in c for c in support.caveats)


def test_two_studies_count_as_corroborated(
    db: Session, claim: KnowledgeClaim, admin_user: User
):
    for suffix in ("a.1", "b.2"):
        study = _study(db, f"Trial {suffix}", doi=f"10.1016/{suffix}")
        research.cite_study(db, claim=claim, study=study, actor=admin_user)
    db.commit()

    support = research.claim_support(db, claim=claim)
    assert support.studies == 2
    assert support.corroborated is True
    assert not any("single study" in c for c in support.caveats)


def test_extension_guidance_may_be_presented_as_guidance(
    db: Session, claim: KnowledgeClaim, admin_user: User
):
    study = _study(
        db,
        "Package of practices, 2024",
        evidence_class=EvidenceClass.UNIVERSITY_EXTENSION,
    )
    research.cite_study(db, claim=claim, study=study, actor=admin_user)
    db.commit()

    support = research.claim_support(db, claim=claim)
    assert support.may_present_as_extension_guidance is True
    assert support.primary_research_only is False


def test_a_retraction_revokes_guidance_status(
    db: Session, claim: KnowledgeClaim, admin_user: User
):
    study = _study(
        db,
        "Package of practices, 2024",
        evidence_class=EvidenceClass.UNIVERSITY_EXTENSION,
    )
    research.cite_study(db, claim=claim, study=study, actor=admin_user)
    db.commit()
    assert research.claim_support(db, claim=claim).may_present_as_extension_guidance

    research.mark_retracted(
        db, study=study, reviewer=admin_user, notes="Superseded and withdrawn."
    )
    db.commit()

    support = research.claim_support(db, claim=claim)
    assert support.may_present_as_extension_guidance is False
    assert support.retracted_studies == 1
    assert any("re-reviewed" in c for c in support.caveats)


def test_a_claim_with_no_evidence_says_so(db: Session, claim: KnowledgeClaim):
    support = research.claim_support(db, claim=claim)
    assert support.studies == 0
    assert any("No active evidence" in c for c in support.caveats)


# --- discovery from documents --------------------------------------------


def test_dois_are_extracted_from_a_documents_sections(
    db: Session, sectioned_document: SourceDocument
):
    from app.database.models import DocumentSection

    db.add(
        DocumentSection(
            document_id=sectioned_document.id,
            ordinal=99,
            kind="reference",
            text="Based on 10.1016/j.fcr.2020.107890 and https://doi.org/10.1234/x.1",
            section_path="References",
            language="en",
        )
    )
    db.commit()

    found = research.dois_in_document(db, document=sectioned_document)
    assert found == ["10.1016/j.fcr.2020.107890", "10.1234/x.1"]


# --- statistics -----------------------------------------------------------


def test_statistics_count_real_rows(
    db: Session, claim: KnowledgeClaim, admin_user: User
):
    cited = _study(db, "Cited trial", doi="10.1016/a.1")
    _study(db, "Uncited bulletin")
    withdrawn = _study(db, "Withdrawn trial", doi="10.1016/c.3")
    research.cite_study(db, claim=claim, study=cited, actor=admin_user)
    research.mark_retracted(
        db, study=withdrawn, reviewer=admin_user, notes="Retracted."
    )
    db.commit()

    stats = research.research_statistics(db)
    assert stats["total"] == 3
    assert stats["with_doi"] == 2
    assert stats["without_doi"] == 1
    assert stats["retracted"] == 1
    assert stats["cited_by_claims"] == 1
    assert stats["awaiting_review"] == 2  # the retracted one is now disputed
