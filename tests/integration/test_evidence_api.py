"""Claims, evidence and the evidence-review workflow.

The properties under test are the ones that make published agricultural
knowledge trustworthy: evidence is traceable to a document section, detaching
never destroys history, a model's confidence cannot substitute for human
verification, and contradicting sources are kept rather than discarded.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import (
    ConflictRecord,
    EvidenceRecord,
    KnowledgeCategory,
    KnowledgeClaim,
    KnowledgeRecord,
    KnowledgeSource,
    SourceDocument,
    User,
    UserRole,
    VerificationStatus,
)
from tests.conftest import ADMIN_PASSWORD, _make_user, auth_headers


@pytest.fixture
def claim(db: Session, tnau_source: KnowledgeSource) -> KnowledgeClaim:
    record = KnowledgeRecord(
        title="Paddy spacing",
        category=KnowledgeCategory.AGRICULTURE,
        source_id=tnau_source.id,
        language="en",
    )
    db.add(record)
    db.flush()
    row = KnowledgeClaim(
        record_id=record.id,
        claim_type="spacing",
        statement="Adopt 20 cm between rows and 10 cm between plants for transplanted paddy.",
        crop_name="Paddy",
        region="Tamil Nadu",
        season="kharif",
        original_value_text="20 x 10 cm",
        original_unit="cm",
        source_id=tnau_source.id,
        source_url="https://agritech.tnau.ac.in/agriculture/paddy.html",
        language="en",
    )
    db.add(row)
    db.commit()
    return row


@pytest.fixture
def document(db: Session, tnau_source: KnowledgeSource) -> SourceDocument:
    doc = SourceDocument(
        source_id=tnau_source.id,
        url="https://agritech.tnau.ac.in/agriculture/paddy.html",
        title="Paddy Cultivation Guide",
        document_type="html",
        language="en",
    )
    db.add(doc)
    db.commit()
    return doc


@pytest.fixture
def expert_headers(client: TestClient, db: Session) -> dict:
    user = _make_user(db, UserRole.SUBJECT_MATTER_REVIEWER, "expert@foundry.test")
    return auth_headers(client, user.email, ADMIN_PASSWORD)


def _attach(client: TestClient, headers: dict, claim_id, **kwargs) -> dict:
    payload = {"stance": "supports", "evidence_class": "university_extension", **kwargs}
    response = client.post(
        f"/api/v1/claims/{claim_id}/evidence", json=payload, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


class TestTraceability:
    def test_evidence_requires_a_locatable_origin(
        self, client: TestClient, admin_headers: dict, claim: KnowledgeClaim
    ) -> None:
        """Evidence with nothing to point at is not evidence."""
        response = client.post(
            f"/api/v1/claims/{claim.id}/evidence",
            json={"stance": "supports", "quoted_excerpt": "trust me"},
            headers=admin_headers,
        )
        assert response.status_code == 422
        assert "locatable origin" in response.json()["detail"]

    def test_evidence_pins_document_section_page_and_excerpt(
        self,
        client: TestClient,
        admin_headers: dict,
        claim: KnowledgeClaim,
        document: SourceDocument,
    ) -> None:
        body = _attach(
            client,
            admin_headers,
            claim.id,
            document_id=str(document.id),
            page_number=12,
            section_reference="3.2 Spacing",
            quoted_excerpt="Adopt a spacing of 20 cm between rows.",
        )
        assert body["document_id"] == str(document.id)
        assert body["page_number"] == 12
        assert body["section_reference"] == "3.2 Spacing"
        assert body["quoted_excerpt"]
        assert body["source_url"] == document.url

    def test_a_url_alone_is_an_acceptable_origin(
        self, client: TestClient, admin_headers: dict, claim: KnowledgeClaim
    ) -> None:
        body = _attach(
            client,
            admin_headers,
            claim.id,
            source_url="https://icar.gov.in/paper.pdf",
            citation="ICAR Bulletin 2024",
        )
        assert body["source_url"] == "https://icar.gov.in/paper.pdf"

    def test_duplicate_attachment_is_refused(
        self,
        client: TestClient,
        admin_headers: dict,
        claim: KnowledgeClaim,
        document: SourceDocument,
    ) -> None:
        _attach(client, admin_headers, claim.id, document_id=str(document.id))
        again = client.post(
            f"/api/v1/claims/{claim.id}/evidence",
            json={"document_id": str(document.id), "stance": "supports"},
            headers=admin_headers,
        )
        assert again.status_code == 422
        assert "already attached" in again.json()["detail"]


class TestDetachPreservesHistory:
    def test_detach_requires_a_reason(
        self,
        client: TestClient,
        admin_headers: dict,
        claim: KnowledgeClaim,
        document: SourceDocument,
    ) -> None:
        evidence = _attach(client, admin_headers, claim.id, document_id=str(document.id))
        response = client.post(
            f"/api/v1/evidence/{evidence['id']}/detach",
            json={"reason": ""},
            headers=admin_headers,
        )
        assert response.status_code == 422

    def test_detached_evidence_is_retained_not_deleted(
        self,
        client: TestClient,
        admin_headers: dict,
        claim: KnowledgeClaim,
        document: SourceDocument,
        db: Session,
    ) -> None:
        evidence = _attach(client, admin_headers, claim.id, document_id=str(document.id))
        response = client.post(
            f"/api/v1/evidence/{evidence['id']}/detach",
            json={"reason": "The cited section is about a different crop."},
            headers=admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["is_active"] is False
        assert response.json()["detached_reason"]

        db.expire_all()
        assert db.query(EvidenceRecord).count() == 1, "the row must survive"

        # It is hidden by default but reachable with include_detached.
        default = client.get(
            f"/api/v1/claims/{claim.id}", headers=admin_headers
        ).json()
        assert default["evidence"] == []
        with_detached = client.get(
            f"/api/v1/claims/{claim.id}?include_detached=true", headers=admin_headers
        ).json()
        assert len(with_detached["evidence"]) == 1

    def test_history_records_attach_and_detach(
        self,
        client: TestClient,
        admin_headers: dict,
        claim: KnowledgeClaim,
        document: SourceDocument,
    ) -> None:
        evidence = _attach(client, admin_headers, claim.id, document_id=str(document.id))
        client.post(
            f"/api/v1/evidence/{evidence['id']}/detach",
            json={"reason": "Superseded by the 2025 revision."},
            headers=admin_headers,
        )
        events = client.get(
            f"/api/v1/evidence/{evidence['id']}/events", headers=admin_headers
        ).json()
        actions = [e["action"] for e in events]
        assert actions == ["attached", "detached"]
        assert events[-1]["notes"] == "Superseded by the 2025 revision."
        assert events[-1]["actor_label"] == "admin@foundry.test"

    def test_reattaching_revives_the_same_record(
        self,
        client: TestClient,
        admin_headers: dict,
        claim: KnowledgeClaim,
        document: SourceDocument,
        db: Session,
    ) -> None:
        evidence = _attach(client, admin_headers, claim.id, document_id=str(document.id))
        client.post(
            f"/api/v1/evidence/{evidence['id']}/detach",
            json={"reason": "Mistake."},
            headers=admin_headers,
        )
        again = _attach(client, admin_headers, claim.id, document_id=str(document.id))
        assert again["id"] == evidence["id"], "no duplicate row for the same passage"
        assert again["is_active"] is True

        db.expire_all()
        assert db.query(EvidenceRecord).count() == 1
        events = client.get(
            f"/api/v1/evidence/{evidence['id']}/events", headers=admin_headers
        ).json()
        assert [e["action"] for e in events] == ["attached", "detached", "reattached"]

    def test_evidence_cannot_be_deleted(
        self,
        client: TestClient,
        admin_headers: dict,
        claim: KnowledgeClaim,
        document: SourceDocument,
    ) -> None:
        evidence = _attach(client, admin_headers, claim.id, document_id=str(document.id))
        response = client.delete(
            f"/api/v1/evidence/{evidence['id']}", headers=admin_headers
        )
        assert response.status_code == 405
        assert "never deleted" in response.json()["detail"]


class TestConfidenceIsNotVerification:
    def test_ai_evidence_starts_machine_extracted(
        self,
        client: TestClient,
        admin_headers: dict,
        claim: KnowledgeClaim,
        document: SourceDocument,
    ) -> None:
        body = _attach(
            client,
            admin_headers,
            claim.id,
            document_id=str(document.id),
            extraction_method="ai",
        )
        assert body["verification_status"] == "machine_extracted"

    def test_claim_is_not_publishable_on_ai_evidence_alone(
        self,
        client: TestClient,
        admin_headers: dict,
        claim: KnowledgeClaim,
        document: SourceDocument,
    ) -> None:
        _attach(
            client,
            admin_headers,
            claim.id,
            document_id=str(document.id),
            extraction_method="ai",
        )
        readiness = client.get(
            f"/api/v1/claims/{claim.id}/readiness", headers=admin_headers
        ).json()
        assert readiness["publishable"] is False
        joined = " ".join(readiness["blockers"])
        assert "not verification" in joined

    def test_human_review_moves_evidence_forward(
        self,
        client: TestClient,
        admin_headers: dict,
        reviewer_user: User,
        claim: KnowledgeClaim,
        document: SourceDocument,
    ) -> None:
        evidence = _attach(
            client, admin_headers, claim.id, document_id=str(document.id),
            extraction_method="ai",
        )
        headers = auth_headers(client, reviewer_user.email)
        response = client.post(
            f"/api/v1/evidence/{evidence['id']}/review",
            json={
                "verified": True,
                "strength": "strong",
                "quality_factors": {"peer_reviewed": False, "official_extension": True},
                "notes": "Checked against the printed bulletin.",
            },
            headers=headers,
        )
        assert response.status_code == 200
        assert response.json()["verification_status"] == "human_reviewed"
        assert response.json()["strength"] == "strong"

    def test_expert_verification_requires_the_expert_role(
        self,
        client: TestClient,
        admin_headers: dict,
        reviewer_user: User,
        claim: KnowledgeClaim,
        document: SourceDocument,
    ) -> None:
        evidence = _attach(client, admin_headers, claim.id, document_id=str(document.id))
        headers = auth_headers(client, reviewer_user.email)
        response = client.post(
            f"/api/v1/evidence/{evidence['id']}/review",
            json={"verified": True, "expert": True},
            headers=headers,
        )
        assert response.status_code == 403
        assert "subject_matter_reviewer" in response.json()["detail"]

    def test_expert_can_expert_verify(
        self,
        client: TestClient,
        admin_headers: dict,
        expert_headers: dict,
        claim: KnowledgeClaim,
        document: SourceDocument,
    ) -> None:
        evidence = _attach(client, admin_headers, claim.id, document_id=str(document.id))
        response = client.post(
            f"/api/v1/evidence/{evidence['id']}/review",
            json={"verified": True, "expert": True},
            headers=expert_headers,
        )
        assert response.status_code == 200
        assert response.json()["verification_status"] == "expert_verified"


class TestPublicationReadiness:
    def test_claim_without_evidence_is_not_publishable(
        self, client: TestClient, admin_headers: dict, claim: KnowledgeClaim
    ) -> None:
        readiness = client.get(
            f"/api/v1/claims/{claim.id}/readiness", headers=admin_headers
        ).json()
        assert readiness["publishable"] is False
        assert any("No active supporting evidence" in b for b in readiness["blockers"])

    def test_fully_verified_claim_becomes_publishable(
        self,
        client: TestClient,
        admin_headers: dict,
        reviewer_user: User,
        claim: KnowledgeClaim,
        document: SourceDocument,
        db: Session,
    ) -> None:
        evidence = _attach(client, admin_headers, claim.id, document_id=str(document.id))
        headers = auth_headers(client, reviewer_user.email)
        client.post(
            f"/api/v1/evidence/{evidence['id']}/review",
            json={"verified": True, "strength": "strong"},
            headers=headers,
        )
        # The claim itself must also be reviewed.
        db.expire_all()
        row = db.get(KnowledgeClaim, claim.id)
        row.verification_status = VerificationStatus.HUMAN_REVIEWED
        db.commit()

        readiness = client.get(
            f"/api/v1/claims/{claim.id}/readiness", headers=admin_headers
        ).json()
        assert readiness["publishable"] is True, readiness["blockers"]
        assert readiness["supporting_active"] == 1
        assert readiness["human_verified_evidence"] == 1

    def test_an_open_conflict_blocks_publication(
        self,
        client: TestClient,
        admin_headers: dict,
        reviewer_user: User,
        claim: KnowledgeClaim,
        document: SourceDocument,
        db: Session,
    ) -> None:
        evidence = _attach(client, admin_headers, claim.id, document_id=str(document.id))
        headers = auth_headers(client, reviewer_user.email)
        client.post(
            f"/api/v1/evidence/{evidence['id']}/review",
            json={"verified": True},
            headers=headers,
        )
        db.expire_all()
        row = db.get(KnowledgeClaim, claim.id)
        row.verification_status = VerificationStatus.HUMAN_REVIEWED

        other = KnowledgeClaim(
            record_id=row.record_id,
            claim_type="spacing",
            statement="Adopt 25 x 25 cm spacing.",
            source_id=row.source_id,
            source_url=row.source_url,
        )
        db.add(other)
        db.flush()
        db.add(
            ConflictRecord(
                left_claim_id=row.id,
                right_claim_id=other.id,
                conflict_type="numeric_disagreement",
            )
        )
        db.commit()

        readiness = client.get(
            f"/api/v1/claims/{claim.id}/readiness", headers=admin_headers
        ).json()
        assert readiness["publishable"] is False
        assert readiness["open_conflicts"] == 1
        assert any("never auto-resolved" in b for b in readiness["blockers"])

    def test_contradicting_evidence_is_kept_and_surfaced(
        self,
        client: TestClient,
        admin_headers: dict,
        claim: KnowledgeClaim,
        document: SourceDocument,
    ) -> None:
        _attach(client, admin_headers, claim.id, document_id=str(document.id))
        _attach(
            client,
            admin_headers,
            claim.id,
            source_url="https://icar.gov.in/other.pdf",
            stance="contradicts",
        )
        readiness = client.get(
            f"/api/v1/claims/{claim.id}/readiness", headers=admin_headers
        ).json()
        assert readiness["contradicting_active"] == 1
        assert any("Both sides are retained" in n for n in readiness["notes"])


class TestClaimRevisions:
    def test_editing_substance_writes_a_revision_and_resets_verification(
        self, client: TestClient, admin_headers: dict, claim: KnowledgeClaim, db: Session
    ) -> None:
        db.expire_all()
        row = db.get(KnowledgeClaim, claim.id)
        row.verification_status = VerificationStatus.HUMAN_REVIEWED
        db.commit()

        response = client.patch(
            f"/api/v1/claims/{claim.id}",
            json={
                "statement": "Adopt 22.5 x 10 cm spacing for transplanted paddy.",
                "change_reason": "Corrected against the 2025 bulletin.",
            },
            headers=admin_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()

        assert body["revision"] == 2
        assert body["verification_status"] == "unverified", (
            "approval must not carry over to changed wording"
        )
        assert len(body["revisions"]) == 1
        assert "statement" in body["revisions"][0]["changed_fields"]
        # The snapshot holds the OUTGOING wording.
        assert "20 cm" in body["revisions"][0]["snapshot"]["statement"]

    def test_non_substantive_edit_does_not_bump_the_revision(
        self, client: TestClient, admin_headers: dict, claim: KnowledgeClaim
    ) -> None:
        response = client.patch(
            f"/api/v1/claims/{claim.id}",
            json={"change_reason": "note only", "statement": claim.statement},
            headers=admin_headers,
        )
        assert response.json()["revision"] == 1

    def test_empty_patch_is_refused(
        self, client: TestClient, admin_headers: dict, claim: KnowledgeClaim
    ) -> None:
        response = client.patch(
            f"/api/v1/claims/{claim.id}", json={}, headers=admin_headers
        )
        assert response.status_code == 422


class TestListingAndStatistics:
    def test_claims_without_evidence_filter(
        self,
        client: TestClient,
        admin_headers: dict,
        claim: KnowledgeClaim,
        document: SourceDocument,
    ) -> None:
        orphans = client.get(
            "/api/v1/claims?without_evidence=true", headers=admin_headers
        ).json()
        assert orphans["total"] == 1

        _attach(client, admin_headers, claim.id, document_id=str(document.id))
        after = client.get(
            "/api/v1/claims?without_evidence=true", headers=admin_headers
        ).json()
        assert after["total"] == 0

    def test_statistics_reflect_the_database(
        self,
        client: TestClient,
        admin_headers: dict,
        claim: KnowledgeClaim,
        document: SourceDocument,
    ) -> None:
        _attach(client, admin_headers, claim.id, document_id=str(document.id))
        stats = client.get("/api/v1/claims/statistics", headers=admin_headers).json()
        assert stats["claims_total"] == 1
        assert stats["evidence_active"] == 1
        assert stats["by_stance"]["supports"] == 1
        assert stats["awaiting_review"] >= 1

    def test_statistics_on_an_empty_system(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        stats = client.get("/api/v1/claims/statistics", headers=admin_headers).json()
        assert stats["claims_total"] == 0
        assert stats["evidence_active"] == 0

    def test_unknown_claim_is_404(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        response = client.get(f"/api/v1/claims/{uuid.uuid4()}", headers=admin_headers)
        assert response.status_code == 404


class TestAccessControl:
    def test_viewer_may_read_but_not_attach(
        self,
        client: TestClient,
        viewer_headers: dict,
        claim: KnowledgeClaim,
        document: SourceDocument,
    ) -> None:
        assert client.get("/api/v1/claims", headers=viewer_headers).status_code == 200
        response = client.post(
            f"/api/v1/claims/{claim.id}/evidence",
            json={"document_id": str(document.id), "stance": "supports"},
            headers=viewer_headers,
        )
        assert response.status_code == 403

    def test_viewer_cannot_edit_a_claim(
        self, client: TestClient, viewer_headers: dict, claim: KnowledgeClaim
    ) -> None:
        response = client.patch(
            f"/api/v1/claims/{claim.id}",
            json={"statement": "rewritten"},
            headers=viewer_headers,
        )
        assert response.status_code == 403

    def test_unauthenticated_access_is_refused(
        self, client: TestClient, claim: KnowledgeClaim
    ) -> None:
        assert client.get("/api/v1/claims").status_code == 401
        assert client.get("/api/v1/evidence").status_code == 401
        assert (
            client.post(f"/api/v1/claims/{claim.id}/evidence", json={}).status_code == 401
        )


def test_two_different_studies_can_support_the_same_claim(
    db: Session, claim: KnowledgeClaim, admin_user: User
):
    """Regression: evidence identity is its origin, not just its document.

    A study citation leaves document_id and section_id NULL, so a duplicate
    check keyed only on (claim, document, section) collapsed every citation on
    a claim into one row and refused the second paper as a duplicate of the
    first. Corroboration was impossible.
    """
    from sqlalchemy import select

    from app.database.models import ResearchStudy
    from app.knowledge.evidence import attach_evidence

    studies = []
    for suffix in ("a.1", "b.2"):
        study = ResearchStudy(title=f"Trial {suffix}", doi=f"10.1016/{suffix}")
        db.add(study)
        studies.append(study)
    db.flush()

    for study in studies:
        attach_evidence(db, claim=claim, research_study_id=study.id, actor=admin_user)
    db.commit()

    attached = db.scalars(
        select(EvidenceRecord).where(
            EvidenceRecord.claim_id == claim.id,
            EvidenceRecord.is_active.is_(True),
        )
    ).all()
    assert len(attached) == 2
    assert {r.research_study_id for r in attached} == {s.id for s in studies}


class TestReviewQueueRouteOrdering:
    """A literal path must beat the {claim_id} catch-all.

    In production /claims/review-queue answered 422 because FastAPI matched
    "review-queue" as a claim UUID. The same trap has now caught this project
    three times, so it gets a test rather than another fix.
    """

    def test_review_queue_is_not_parsed_as_a_claim_id(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        response = client.get("/api/v1/claims/review-queue", headers=admin_headers)

        assert response.status_code == 200, response.text
        body = response.json()
        assert "items" in body
        assert "requiring_expert" in body

    def test_statistics_is_not_parsed_as_a_claim_id_either(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        response = client.get("/api/v1/claims/statistics", headers=admin_headers)

        assert response.status_code == 200, response.text
