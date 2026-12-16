"""The permission gate: the platform's most important safety control."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.collectors.permissions import (
    Capability,
    PermissionDeniedError,
    evaluate,
    granted_capabilities,
    permission_gaps,
)
from app.database.models.enums import PermissionStatus


class TestNoImpliedPermissions:
    def test_pending_grants_nothing(self) -> None:
        for capability in Capability:
            assert not evaluate(PermissionStatus.PENDING, capability).allowed

    def test_discovery_does_not_imply_extraction(self) -> None:
        decision = evaluate(PermissionStatus.DISCOVERY_ALLOWED, Capability.EXTRACT_CONTENT)
        assert not decision.allowed
        assert "does not grant" in decision.reason

    def test_extraction_does_not_imply_redistribution(self) -> None:
        assert not evaluate(
            PermissionStatus.EXTRACTION_ALLOWED, Capability.REDISTRIBUTE
        ).allowed

    def test_derivative_use_does_not_imply_redistribution(self) -> None:
        assert not evaluate(
            PermissionStatus.DERIVATIVE_USE_ALLOWED, Capability.REDISTRIBUTE
        ).allowed

    def test_redistribution_grants_the_lesser_text_capabilities(self) -> None:
        granted = granted_capabilities(PermissionStatus.REDISTRIBUTION_ALLOWED)
        assert Capability.DISCOVER_METADATA in granted
        assert Capability.EXTRACT_CONTENT in granted
        assert Capability.DERIVATIVE_USE in granted
        assert Capability.REDISTRIBUTE in granted

    @pytest.mark.parametrize(
        "status", [PermissionStatus.RESTRICTED, PermissionStatus.REJECTED]
    )
    def test_restricted_and_rejected_grant_nothing(self, status: PermissionStatus) -> None:
        for capability in Capability:
            assert not evaluate(status, capability).allowed


class TestImagePermissions:
    @pytest.mark.parametrize("status", list(PermissionStatus))
    def test_images_always_need_an_explicit_grant(self, status: PermissionStatus) -> None:
        # No site-wide status, not even redistribution_allowed, covers photos.
        assert not evaluate(status, Capability.DOWNLOAD_IMAGES).allowed

    def test_image_grant_unlocks_image_download(self) -> None:
        decision = evaluate(
            PermissionStatus.EXTRACTION_ALLOWED,
            Capability.DOWNLOAD_IMAGES,
            image_level_grant=True,
        )
        assert decision.allowed

    def test_image_grant_is_still_void_when_the_source_is_restricted(self) -> None:
        assert not evaluate(
            PermissionStatus.RESTRICTED,
            Capability.DOWNLOAD_IMAGES,
            image_level_grant=True,
        ).allowed


class TestEvidenceRequirement:
    def test_elevated_capability_needs_a_recorded_basis(self) -> None:
        decision = evaluate(
            PermissionStatus.EXTRACTION_ALLOWED,
            Capability.EXTRACT_CONTENT,
            has_recorded_basis=False,
        )
        assert not decision.allowed
        assert "legal basis" in decision.reason

    def test_discovery_does_not_require_a_basis(self) -> None:
        assert evaluate(
            PermissionStatus.DISCOVERY_ALLOWED,
            Capability.DISCOVER_METADATA,
            has_recorded_basis=False,
        ).allowed


class TestExpiry:
    def test_expired_grant_denies(self) -> None:
        decision = evaluate(
            PermissionStatus.EXTRACTION_ALLOWED,
            Capability.EXTRACT_CONTENT,
            expires_on=date.today() - timedelta(days=1),
        )
        assert not decision.allowed
        assert "expired" in decision.reason

    def test_future_expiry_allows(self) -> None:
        assert evaluate(
            PermissionStatus.EXTRACTION_ALLOWED,
            Capability.EXTRACT_CONTENT,
            expires_on=date.today() + timedelta(days=30),
        ).allowed


class TestRaising:
    def test_raise_if_denied(self) -> None:
        decision = evaluate(PermissionStatus.PENDING, Capability.EXTRACT_CONTENT)
        with pytest.raises(PermissionDeniedError) as excinfo:
            decision.raise_if_denied()
        assert excinfo.value.capability is Capability.EXTRACT_CONTENT

    def test_allowed_decision_does_not_raise(self) -> None:
        evaluate(
            PermissionStatus.DISCOVERY_ALLOWED, Capability.DISCOVER_METADATA
        ).raise_if_denied()


class TestGaps:
    def test_pending_reports_every_gap(self) -> None:
        gaps = permission_gaps(PermissionStatus.PENDING)
        joined = " ".join(gaps)
        assert "Content extraction is BLOCKED" in joined
        assert "Redistribution" in joined
        assert "image-level permission" in joined

    def test_image_gap_is_always_reported(self) -> None:
        for status in PermissionStatus:
            assert any("image-level" in gap for gap in permission_gaps(status))
