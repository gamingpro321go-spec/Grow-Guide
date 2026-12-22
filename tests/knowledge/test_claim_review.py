"""Reviewing a claim — the decision the pipeline was missing.

Until this existed, ``verification_status`` was never written by anything, so
``approved_claims`` was permanently zero and the publish gate carried a blocker
that could not be cleared.

Most of what these tests protect is the refusal: a high-risk claim must not be
approvable by someone whose role does not carry the expert capability, however
senior their account. Owning the system is not the same as being qualified to
confirm a pesticide dose.
"""
from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import (
    AuditLog,
    KnowledgeClaim,
    ReviewQueueItem,
    ReviewState,
    RiskLevel,
    UserRole,
    VerificationStatus,
)
from app.knowledge.claims import enqueue_for_review
from app.knowledge.evidence import HighRiskReviewRefused, review_claim


@pytest.fixture
def queued_claim(db: Session, claim: KnowledgeClaim):
    """The shared claim fixture, with a queue item like production has."""
    enqueue_for_review(db, claim=claim, record=claim.record, risk=claim.risk_level)
    db.flush()
    return claim


def make_reviewer(db: Session, role: UserRole, email: str):
    from app.database.models import User

    user = User(
        email=email,
        full_name=f"{role.value} tester",
        hashed_password="x",
        role=role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


class TestApproval:
    def test_approving_marks_the_claim_human_reviewed(
        self, db: Session, queued_claim, admin_user
    ) -> None:
        queued_claim.risk_level = RiskLevel.LOW
        db.flush()

        review_claim(db, claim=queued_claim, decision="approve", reviewer=admin_user)

        assert queued_claim.verification_status is VerificationStatus.HUMAN_REVIEWED
        assert queued_claim.reviewed_by_id == admin_user.id
        assert queued_claim.reviewed_at is not None

    def test_a_subject_matter_reviewer_records_expert_verification(
        self, db: Session, queued_claim
    ) -> None:
        # A stronger statement than an ordinary review, and the retrieval layer
        # treats both as publishable.
        expert = make_reviewer(db, UserRole.SUBJECT_MATTER_REVIEWER, "smr@example.test")
        queued_claim.risk_level = RiskLevel.LOW
        db.flush()

        review_claim(db, claim=queued_claim, decision="approve", reviewer=expert)

        assert queued_claim.verification_status is VerificationStatus.EXPERT_VERIFIED

    def test_the_queue_item_follows_the_decision(
        self, db: Session, queued_claim, admin_user
    ) -> None:
        queued_claim.risk_level = RiskLevel.LOW
        db.flush()

        review_claim(db, claim=queued_claim, decision="approve", reviewer=admin_user)

        item = db.scalars(select(ReviewQueueItem)).one()
        assert item.state is ReviewState.APPROVED
        assert item.reviewed_by_id == admin_user.id

    def test_the_decision_trail_is_append_only(
        self, db: Session, queued_claim, admin_user
    ) -> None:
        # A later reversal must not erase who said what first.
        queued_claim.risk_level = RiskLevel.LOW
        db.flush()

        review_claim(db, claim=queued_claim, decision="approve", reviewer=admin_user)
        review_claim(db, claim=queued_claim, decision="reject", reviewer=admin_user)

        item = db.scalars(select(ReviewQueueItem)).one()
        assert len(item.decision_trail) == 2
        assert item.decision_trail[0]["decision"] == "approve"
        assert item.decision_trail[1]["decision"] == "reject"


class TestHighRiskGate:
    """The reason this module exists."""

    def test_an_administrator_cannot_approve_a_high_risk_claim(
        self, db: Session, queued_claim, admin_user
    ) -> None:
        queued_claim.risk_level = RiskLevel.HIGH
        db.flush()

        with pytest.raises(HighRiskReviewRefused, match="subject-matter"):
            review_claim(db, claim=queued_claim, decision="approve", reviewer=admin_user)

        # And nothing moved.
        assert queued_claim.verification_status is not VerificationStatus.HUMAN_REVIEWED
        assert queued_claim.reviewed_by_id is None

    def test_an_ordinary_reviewer_cannot_either(
        self, db: Session, queued_claim
    ) -> None:
        reviewer = make_reviewer(db, UserRole.REVIEWER, "reviewer@example.test")
        queued_claim.risk_level = RiskLevel.HIGH
        db.flush()

        with pytest.raises(HighRiskReviewRefused):
            review_claim(db, claim=queued_claim, decision="approve", reviewer=reviewer)

    def test_a_subject_matter_reviewer_can(
        self, db: Session, queued_claim
    ) -> None:
        expert = make_reviewer(db, UserRole.SUBJECT_MATTER_REVIEWER, "smr2@example.test")
        queued_claim.risk_level = RiskLevel.HIGH
        db.flush()

        review_claim(db, claim=queued_claim, decision="approve", reviewer=expert)

        assert queued_claim.verification_status is VerificationStatus.EXPERT_VERIFIED

    def test_anyone_may_reject_a_high_risk_claim(
        self, db: Session, queued_claim, admin_user
    ) -> None:
        # Refusing is never the dangerous direction, so the gate does not
        # apply to it. An admin who spots a wrong dose must be able to stop it.
        queued_claim.risk_level = RiskLevel.HIGH
        db.flush()

        review_claim(db, claim=queued_claim, decision="reject", reviewer=admin_user)

        assert queued_claim.verification_status is VerificationStatus.DISPUTED

    def test_anyone_may_request_a_correction_on_a_high_risk_claim(
        self, db: Session, queued_claim, admin_user
    ) -> None:
        queued_claim.risk_level = RiskLevel.HIGH
        db.flush()

        review_claim(
            db, claim=queued_claim, decision="needs_correction", reviewer=admin_user
        )

        assert queued_claim.verification_status is VerificationStatus.UNVERIFIED


class TestRejection:
    def test_rejecting_marks_the_claim_disputed_and_unsupported(
        self, db: Session, queued_claim, admin_user
    ) -> None:
        review_claim(db, claim=queued_claim, decision="reject", reviewer=admin_user)

        assert queued_claim.verification_status is VerificationStatus.DISPUTED
        assert queued_claim.is_unsupported is True

    def test_a_rejected_claim_is_not_publishable(
        self, db: Session, queued_claim, admin_user
    ) -> None:
        from app.knowledge.evidence import HUMAN_VERIFIED

        review_claim(db, claim=queued_claim, decision="reject", reviewer=admin_user)

        assert queued_claim.verification_status not in HUMAN_VERIFIED

    def test_needs_correction_returns_the_claim_to_unverified(
        self, db: Session, queued_claim, admin_user
    ) -> None:
        from app.knowledge.evidence import HUMAN_VERIFIED

        review_claim(
            db, claim=queued_claim, decision="needs_correction", reviewer=admin_user
        )

        assert queued_claim.verification_status not in HUMAN_VERIFIED


class TestAudit:
    def test_every_decision_is_audited_with_the_reviewer(
        self, db: Session, queued_claim, admin_user
    ) -> None:
        review_claim(
            db, claim=queued_claim, decision="reject", reviewer=admin_user,
            notes="Table fragment, not a claim.",
        )

        events = db.scalars(
            select(AuditLog).where(AuditLog.action == "claim.reviewed")
        ).all()
        assert len(events) == 1
        assert events[0].payload["decision"] == "reject"
        assert events[0].payload["notes"] == "Table fragment, not a claim."

    def test_a_refused_high_risk_approval_changes_nothing(
        self, db: Session, queued_claim, admin_user
    ) -> None:
        queued_claim.risk_level = RiskLevel.HIGH
        db.flush()
        before = queued_claim.verification_status

        with pytest.raises(HighRiskReviewRefused):
            review_claim(db, claim=queued_claim, decision="approve", reviewer=admin_user)

        assert queued_claim.verification_status is before
        assert not db.scalars(
            select(AuditLog).where(AuditLog.action == "claim.reviewed")
        ).all()


class TestValidation:
    def test_an_unknown_decision_is_refused(
        self, db: Session, queued_claim, admin_user
    ) -> None:
        with pytest.raises(ValueError, match="Unknown decision"):
            review_claim(
                db, claim=queued_claim, decision="looks-fine", reviewer=admin_user
            )
