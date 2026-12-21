"""Integration tests for mobile field submissions and admin review."""
from __future__ import annotations

from fastapi.testclient import TestClient


def test_mobile_submission_and_admin_review(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    # Unauthenticated mobile client can submit a report/observation.
    res = client.post(
        "/api/v1/mobile/submissions",
        json={
            "submission_type": "pest_report",
            "crop_or_subject": "Coconut",
            "title": "Rhinoceros beetle damage on young palms",
            "details": "Seeing V-shaped cuts on newly opened fronds in our plot.",
            "region": "Pollachi, Tamil Nadu",
            "language_code": "en",
            "reporter_name": "Murugan",
            "client_app_version": "1.0.0",
        },
    )
    assert res.status_code == 201, res.text
    created = res.json()
    assert created["status"] == "pending"
    submission_id = created["id"]

    # Unauthenticated caller cannot read or review submissions.
    assert client.get("/api/v1/submissions").status_code == 401
    assert (
        client.patch(
            f"/api/v1/submissions/{submission_id}",
            json={"status": "accepted"},
        ).status_code
        == 401
    )

    # Admin can list and review the submission.
    listed = client.get("/api/v1/submissions", headers=admin_headers)
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["by_status"].get("pending", 0) >= 1
    assert any(item["id"] == submission_id for item in body["items"])

    reviewed = client.patch(
        f"/api/v1/submissions/{submission_id}",
        headers=admin_headers,
        json={
            "status": "accepted",
            "reviewer_notes": "Forward to TNAU coconut pest advisory.",
        },
    )
    assert reviewed.status_code == 200, reviewed.text
    updated = reviewed.json()
    assert updated["status"] == "accepted"
    assert updated["reviewer_notes"] == "Forward to TNAU coconut pest advisory."
    assert updated["reviewed_at"] is not None
