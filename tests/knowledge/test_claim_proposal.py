"""Proposing candidate claims from extracted document text.

This path did not exist: ``KnowledgeClaim`` was constructed only in tests, so
35,377 extracted sections produced zero claims and the review queue, approval,
packaging and publishing stages all had nothing to act on.

What these tests mostly protect is restraint. The extractor must copy what the
source says and refuse to improve it — a rounded dose is a wrong dose, an
inferred region is advice delivered to the wrong state, and a claim that
arrives already looking verified defeats the entire review stage.
"""
from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import (
    DocumentSection,
    EvidenceRecord,
    KnowledgeClaim,
    KnowledgeRecord,
    ReviewQueueItem,
    ReviewState,
    RiskLevel,
    VerificationStatus,
)
from app.knowledge import claims as claim_service


@pytest.fixture
def permitted_document(db: Session, document, permitted_source):
    """The shared ``document`` fixture belongs to TNAU, which is discovery-only.

    Re-pointing it at a source that actually grants extraction keeps these
    tests about the extractor rather than about the permission gate, which has
    its own test below.
    """
    document.source_id = permitted_source.id
    db.flush()
    return document


def add_section(db: Session, document, text: str, *, page: int = 1, ordinal: int = 0):
    section = DocumentSection(
        document_id=document.id,
        ordinal=ordinal,
        kind="paragraph",
        text=text,
        page_number=page,
        section_path="Results",
        character_count=len(text),
    )
    db.add(section)
    db.flush()
    return section


# A real sentence shape: a quantity, a unit and a crop, as a paper writes it.
NITROGEN = (
    "Application of 120 kg/ha nitrogen in transplanted rice increased grain "
    "yield significantly over the control in Tamil Nadu."
)
PESTICIDE = (
    "Foliar spray of the insecticide at 2 ml/l was effective against the stem "
    "borer in paddy under field conditions."
)


class TestProposal:
    def test_a_sentence_with_a_quantity_becomes_a_candidate_claim(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, NITROGEN)

        result = claim_service.propose_claims(db, document=permitted_document)

        assert result.claims_created == 1
        claim = db.scalars(select(KnowledgeClaim)).one()
        # The statement is the source's sentence, not a paraphrase of it.
        assert claim.statement == NITROGEN
        assert claim.quoted_excerpt == NITROGEN

    def test_quantities_are_stored_exactly_as_written(
        self, db: Session, permitted_document
    ) -> None:
        # The whole reason the claim keeps original_value_text: "80-120" is not
        # one number, and choosing an end of the range is a reviewer's job.
        add_section(
            db, permitted_document,
            "A dose of 80-120 kg/ha was applied to the crop across both seasons.",
        )

        claim_service.propose_claims(db, document=permitted_document)

        claim = db.scalars(select(KnowledgeClaim)).one()
        assert claim.original_value_text == "80-120"
        assert claim.original_unit == "kg/ha"
        # Never parsed into a float, because the range has no single value.
        assert claim.value_numeric is None

    def test_a_claim_arrives_unverified_and_pending(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, NITROGEN)

        claim_service.propose_claims(db, document=permitted_document)

        claim = db.scalars(select(KnowledgeClaim)).one()
        record = db.scalars(select(KnowledgeRecord)).one()
        assert claim.verification_status is VerificationStatus.MACHINE_EXTRACTED
        assert claim.reviewed_by_id is None
        assert claim.reviewed_at is None
        assert record.review_state in (ReviewState.PENDING, ReviewState.HIGH_RISK)

    def test_evidence_points_at_the_page_it_came_from(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, NITROGEN, page=7)

        claim_service.propose_claims(db, document=permitted_document)

        ev = db.scalars(select(EvidenceRecord)).one()
        assert ev.page_number == 7
        assert ev.quoted_excerpt == NITROGEN
        # A citation a farmer can read, never a bare URL.
        assert ev.citation
        assert not ev.citation.startswith("http")

    def test_crop_and_region_are_only_taken_from_the_text(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, NITROGEN)
        add_section(
            db, permitted_document,
            "Grain yield reached 4.5 t/ha under the recommended practice.",
            page=2, ordinal=1,
        )

        claim_service.propose_claims(db, document=permitted_document)

        by_statement = {c.statement: c for c in db.scalars(select(KnowledgeClaim)).all()}
        named = by_statement[NITROGEN]
        assert named.crop_name == "rice"
        assert named.region == "tamil nadu"
        # The second sentence names neither, so neither is invented for it.
        unnamed = next(c for s, c in by_statement.items() if s != NITROGEN)
        assert unnamed.crop_name is None
        assert unnamed.region is None


class TestRisk:
    def test_pesticide_statements_are_high_risk(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, PESTICIDE)

        result = claim_service.propose_claims(db, document=permitted_document)

        claim = db.scalars(select(KnowledgeClaim)).one()
        assert claim.risk_level is RiskLevel.HIGH
        assert claim.claim_type == "pesticide_application"
        assert result.high_risk == 1

    def test_a_high_risk_claim_routes_its_record_to_high_risk_review(
        self, db: Session, permitted_document
    ) -> None:
        # So it cannot sit in the ordinary queue where a non-specialist
        # reviewer would clear it.
        add_section(db, permitted_document, PESTICIDE)

        claim_service.propose_claims(db, document=permitted_document)

        record = db.scalars(select(KnowledgeRecord)).one()
        assert record.review_state is ReviewState.HIGH_RISK
        assert record.risk_level is RiskLevel.HIGH

    def test_fertiliser_rates_are_moderate_not_low(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, NITROGEN)

        claim_service.propose_claims(db, document=permitted_document)

        claim = db.scalars(select(KnowledgeClaim)).one()
        assert claim.risk_level is RiskLevel.MODERATE


class TestSelection:
    def test_prose_without_a_quantity_is_not_a_claim(
        self, db: Session, permitted_document
    ) -> None:
        # Discussion is not actionable, and including it buries what is.
        add_section(
            db, permitted_document,
            "The experiment was conducted to evaluate the response of the crop "
            "to various treatments under rainfed conditions.",
        )

        result = claim_service.propose_claims(db, document=permitted_document)

        assert result.claims_created == 0
        assert not db.scalars(select(KnowledgeClaim)).all()

    def test_short_fragments_are_ignored(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, "12 kg/ha")

        result = claim_service.propose_claims(db, document=permitted_document)

        assert result.claims_created == 0

    def test_max_claims_bounds_a_single_document(
        self, db: Session, permitted_document
    ) -> None:
        for i in range(12):
            add_section(
                db, permitted_document,
                f"Treatment {i} received {10 + i} kg/ha of the applied material "
                "during the season under study.",
                page=i + 1, ordinal=i,
            )

        result = claim_service.propose_claims(db, document=permitted_document, max_claims=5)

        assert result.claims_created == 5
        assert len(db.scalars(select(KnowledgeClaim)).all()) == 5


class TestIdempotency:
    def test_running_twice_creates_nothing_the_second_time(
        self, db: Session, permitted_document
    ) -> None:
        # A review queue that doubles on every retried batch is worthless.
        add_section(db, permitted_document, NITROGEN)

        first = claim_service.propose_claims(db, document=permitted_document)
        second = claim_service.propose_claims(db, document=permitted_document)

        assert first.claims_created == 1
        assert second.claims_created == 0
        assert second.claims_existing == 1
        assert len(db.scalars(select(KnowledgeClaim)).all()) == 1

    def test_the_second_run_reuses_the_same_record(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, NITROGEN)

        first = claim_service.propose_claims(db, document=permitted_document)
        second = claim_service.propose_claims(db, document=permitted_document)

        assert first.record_id == second.record_id
        assert len(db.scalars(select(KnowledgeRecord)).all()) == 1


class TestPermission:
    def test_a_source_without_extraction_permission_is_refused(
        self, db: Session, tnau_source, document
    ) -> None:
        # TNAU is discovery-only. Having its text stored is not permission to
        # derive claims from it.
        document.source_id = tnau_source.id
        db.flush()
        add_section(db, document, NITROGEN)

        with pytest.raises(claim_service.ClaimsNotPermitted, match="extract_content"):
            claim_service.propose_claims(db, document=document)

        assert not db.scalars(select(KnowledgeClaim)).all()


class TestQualitative:
    """Descriptive knowledge, which carries no number.

    Most of what lets a farmer recognise a problem in the field is qualitative:
    what the lesion looks like, which stage the pest attacks. A quantity-only
    extractor would discard all of it.
    """

    SYMPTOM = (
        "The lesions are characterised by sunken dark brown spots with "
        "concentric rings on the mature fruit surface."
    )

    def test_a_description_with_no_quantity_becomes_a_claim(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, self.SYMPTOM)

        result = claim_service.propose_claims(db, document=permitted_document)

        assert result.claims_created == 1
        assert result.qualitative_claims == 1
        claim = db.scalars(select(KnowledgeClaim)).one()
        assert claim.claim_type == "symptom_description"
        # No number was present, so none is invented.
        assert claim.original_value_text is None
        assert claim.original_unit is None

    def test_topic_mention_without_description_is_still_refused(
        self, db: Session, permitted_document
    ) -> None:
        # Naming a disease is not describing it. Without this the extractor
        # would admit every passing reference in a discussion section.
        add_section(
            db, permitted_document,
            "Anthracnose disease of chilli has become a major constraint for "
            "growers throughout the region in recent years.",
        )

        result = claim_service.propose_claims(db, document=permitted_document)

        assert result.claims_created == 0

    def test_descriptive_claims_cannot_crowd_out_measured_ones(
        self, db: Session, permitted_document
    ) -> None:
        # Doses and rates are rarer and more consequential, so the descriptive
        # pass gets its own smaller budget rather than the shared one.
        for i in range(20):
            add_section(
                db, permitted_document,
                f"The affected leaves of plant {i} are characterised by "
                "yellowing along the margins and premature wilting.",
                page=i + 1, ordinal=i,
            )

        result = claim_service.propose_claims(db, document=permitted_document, max_claims=10)

        assert result.qualitative_claims <= 4
        assert result.skipped_reasons.get("qualitative_budget", 0) > 0

    def test_a_qualitative_claim_still_carries_its_evidence(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, self.SYMPTOM, page=12)

        claim_service.propose_claims(db, document=permitted_document)

        ev = db.scalars(select(EvidenceRecord)).one()
        assert ev.page_number == 12
        assert ev.quoted_excerpt == self.SYMPTOM


class TestReviewQueue:
    """Claims have to reach a human.

    ReviewQueueItem was never constructed anywhere, so the dashboard reported
    an empty review queue while a thousand claims sat unverified. A queue
    nothing writes to is not a workflow.
    """

    def test_a_proposed_claim_is_queued_for_review(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, NITROGEN)

        claim_service.propose_claims(db, document=permitted_document)

        item = db.scalars(select(ReviewQueueItem)).one()
        claim = db.scalars(select(KnowledgeClaim)).one()
        assert item.claim_id == claim.id
        assert item.state is ReviewState.PENDING

    def test_safety_critical_claims_require_a_subject_matter_reviewer(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, PESTICIDE)

        claim_service.propose_claims(db, document=permitted_document)

        item = db.scalars(select(ReviewQueueItem)).one()
        assert item.requires_subject_matter_expert is True
        # Still PENDING: a different state would drop it out of the pending
        # count and hide it rather than escalate it.
        assert item.state is ReviewState.PENDING

    def test_a_pesticide_claim_outranks_a_routine_one(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, PESTICIDE, page=1, ordinal=0)
        add_section(
            db, permitted_document,
            "Grain yield reached 4.5 t/ha under the recommended practice.",
            page=2, ordinal=1,
        )

        claim_service.propose_claims(db, document=permitted_document)

        by_priority = db.scalars(
            select(ReviewQueueItem).order_by(ReviewQueueItem.priority)
        ).all()
        first = db.get(KnowledgeClaim, by_priority[0].claim_id)
        assert first.risk_level is RiskLevel.HIGH
        assert by_priority[0].priority < by_priority[-1].priority

    def test_requeueing_does_not_stack_duplicate_work_on_a_reviewer(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, NITROGEN)

        claim_service.propose_claims(db, document=permitted_document)
        claim_service.propose_claims(db, document=permitted_document)

        assert len(db.scalars(select(ReviewQueueItem)).all()) == 1

    def test_backfill_queues_claims_that_predate_the_queue(
        self, db: Session, permitted_document
    ) -> None:
        # 1,029 claims were proposed in production before the queue was wired.
        add_section(db, permitted_document, NITROGEN)
        claim_service.propose_claims(db, document=permitted_document)
        for item in db.scalars(select(ReviewQueueItem)).all():
            db.delete(item)
        db.flush()

        result = claim_service.backfill_review_queue(db)

        assert result["queued"] == 1
        assert len(db.scalars(select(ReviewQueueItem)).all()) == 1

    def test_backfill_is_idempotent(
        self, db: Session, permitted_document
    ) -> None:
        add_section(db, permitted_document, NITROGEN)
        claim_service.propose_claims(db, document=permitted_document)

        result = claim_service.backfill_review_queue(db)

        assert result["queued"] == 0
        assert len(db.scalars(select(ReviewQueueItem)).all()) == 1
