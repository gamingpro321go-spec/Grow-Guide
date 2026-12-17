"""The package-distribution contract consumed by the GrowGuide Android app.

These assertions exist because the Android client and this API are versioned
and deployed separately. A field rename here is invisible at build time and
shows up on a grower's phone as a package that will not install, so the field
names the client actually reads are pinned by a test.

The reference for what the client reads is
``growguide-android/src/knowledge.js`` -> ``catalogue()`` and
``installPackage()``.
"""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database.models import KnowledgePackage, PackageStatus, PackageVersion

# Exactly the keys growguide-android reads from each catalogue entry.
ANDROID_CATALOGUE_FIELDS = (
    "package_key",
    "display_name",
    "version",
    "language",
    "region",
    "byte_size",
    "record_count",
    "checksum_sha256",
    "schema_version",
    "download_url",
)


@pytest.fixture
def published_package(db: Session) -> KnowledgePackage:
    """A package with one published, current version."""
    package = KnowledgePackage(
        package_key="banana",
        display_name="Banana Knowledge",
        description="Musaceae cultivation knowledge.",
        language="en",
        region="Tamil Nadu, India",
        category="horticulture",
        is_active=True,
    )
    db.add(package)
    db.flush()
    db.add(
        PackageVersion(
            package_id=package.id,
            version="1.0.0",
            schema_version="1.0.0",
            status=PackageStatus.PUBLISHED,
            record_count=128,
            claim_count=512,
            byte_size=2_097_152,
            sqlite_storage_key="knowledge-packages/banana/1.0.0/banana.sqlite",
            checksum_sha256="a" * 64,
            signature="signature-placeholder",
            signature_algorithm="ed25519",
            signing_key_id="foundry-2026-01",
            compatibility={"min_app_version": "1.0.0", "schema_version": "1.0.0"},
            source_manifest={"sources": []},
            licence_manifest={"licences": []},
            built_at=datetime.now(UTC),
            published_at=datetime.now(UTC),
            is_current=True,
        )
    )
    db.commit()
    return package


class TestCatalogueContract:
    def test_catalogue_carries_every_field_the_client_reads(
        self, client: TestClient, published_package: KnowledgePackage
    ) -> None:
        body = client.get("/api/v1/packages").json()
        assert body["count"] == 1
        entry = body["packages"][0]
        missing = [f for f in ANDROID_CATALOGUE_FIELDS if f not in entry]
        assert not missing, f"Android would read undefined for: {missing}"

    def test_package_key_is_populated_and_addressable(
        self, client: TestClient, published_package: KnowledgePackage
    ) -> None:
        """The client builds a download URL from package_key.

        If it were absent the fallback URL becomes
        `/api/v1/packages/undefined/download`, which is how a silent rename
        turns into a broken install.
        """
        entry = client.get("/api/v1/packages").json()["packages"][0]
        assert entry["package_key"] == "banana"

        # The same value must address the manifest route.
        manifest = client.get(f"/api/v1/packages/{entry['package_key']}/manifest")
        assert manifest.status_code == 200
        assert manifest.json()["package_key"] == "banana"

    def test_package_id_alias_matches_package_key(
        self, client: TestClient, published_package: KnowledgePackage
    ) -> None:
        """Both names are served; they must never disagree."""
        entry = client.get("/api/v1/packages").json()["packages"][0]
        assert entry["package_id"] == entry["package_key"]

    def test_download_url_is_usable_as_given(
        self, client: TestClient, published_package: KnowledgePackage
    ) -> None:
        entry = client.get("/api/v1/packages").json()["packages"][0]
        assert entry["download_url"].endswith("/download")
        assert entry["package_key"] in entry["download_url"]

    def test_integrity_fields_are_present_before_any_download(
        self, client: TestClient, published_package: KnowledgePackage
    ) -> None:
        """The client verifies SHA-256 before swapping a package in."""
        entry = client.get("/api/v1/packages").json()["packages"][0]
        assert entry["checksum_sha256"]
        assert len(entry["checksum_sha256"]) == 64
        assert entry["byte_size"] > 0

    def test_schema_version_lets_the_client_refuse_incompatible_packages(
        self, client: TestClient, published_package: KnowledgePackage
    ) -> None:
        entry = client.get("/api/v1/packages").json()["packages"][0]
        major = entry["schema_version"].split(".")[0]
        assert major.isdigit()

    def test_catalogue_is_public_and_needs_no_credential(
        self, client: TestClient, published_package: KnowledgePackage
    ) -> None:
        """The APK must never carry an administrative key."""
        response = client.get("/api/v1/packages")
        assert response.status_code == 200
        assert "authorization" not in {k.lower() for k in response.request.headers}

    def test_empty_catalogue_is_well_formed_not_an_error(
        self, client: TestClient
    ) -> None:
        body = client.get("/api/v1/packages").json()
        assert body["packages"] == []
        assert body["count"] == 0
        # The client does `Array.isArray(body?.packages)`; the key must exist.
        assert isinstance(body["packages"], list)


class TestUnpublishedVersionsAreNotOffered:
    def test_draft_version_is_not_listed(
        self, client: TestClient, db: Session
    ) -> None:
        package = KnowledgePackage(
            package_key="draft-only",
            display_name="Draft Only",
            language="en",
            is_active=True,
        )
        db.add(package)
        db.flush()
        db.add(
            PackageVersion(
                package_id=package.id,
                version="0.1.0",
                schema_version="1.0.0",
                status=PackageStatus.DRAFT,
                is_current=True,
            )
        )
        db.commit()

        body = client.get("/api/v1/packages").json()
        assert body["count"] == 0, "an unvalidated package must never be offered"

    def test_manifest_for_unpublished_package_is_404(
        self, client: TestClient, db: Session
    ) -> None:
        package = KnowledgePackage(
            package_key="no-version", display_name="No Version", language="en", is_active=True
        )
        db.add(package)
        db.commit()
        assert client.get("/api/v1/packages/no-version/manifest").status_code == 404
