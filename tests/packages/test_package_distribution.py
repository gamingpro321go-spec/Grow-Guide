"""Publish and distribute: the loop the Android app actually uses.

Build -> validate -> store -> publish -> download over HTTP -> verify checksum
-> open the downloaded bytes as SQLite -> query them. Every step is executed;
none is asserted by inspection of intermediate state alone.
"""
from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import AuditLog, KnowledgePackage, KnowledgeSource, PackageVersion, User
from app.packages.builder import PackageSpec
from app.packages.publisher import (
    PackagePublishError,
    build_and_publish,
    package_versions,
    read_artefact,
    rollback_version,
    unpublish_version,
)
from app.processing.documents import (
    extract_document_record,
    register_document,
    review_document,
)
from app.services.sources import record_permission, register_source

HTML = b"""<html lang="en"><head><title>Banana Nutrient Schedule</title></head>
<body><main><h1>Banana Nutrient Schedule</h1>
<p>Banana requires heavy potassium through the bunch development stage.</p>
<h2>Application</h2>
<p>Split the potassium dose across five applications per crop cycle.</p>
</main></body></html>"""


def _publishable_source(db: Session) -> KnowledgeSource:
    source = register_source(
        db,
        name="Open Agri Source (synthetic fixture)",
        base_url="https://open.example.test/",
        category="agriculture",
        organisation="Example Institute",
        licence="CC BY 4.0 (synthetic test fixture)",
        attribution_text="Example Institute",
        request_delay_seconds=0,
    )
    record_permission(
        db,
        source=source,
        status="redistribution_allowed",
        basis="Synthetic fixture authored by this project and released for reuse.",
        evidence_url="https://open.example.test/licence",
    )
    db.commit()
    return source


def _approved(db: Session, source: KnowledgeSource, reviewer: User, url: str, payload=HTML):
    document = register_document(db, source=source, url=url)
    db.commit()
    extract_document_record(db, document=document, payload=payload)
    db.commit()
    review_document(db, document=document, approve=True, reviewer=reviewer)
    db.commit()
    return document


@pytest.fixture
def published(db: Session, reviewer_user: User, tmp_path: Path):
    source = _publishable_source(db)
    _approved(db, source, reviewer_user, "https://open.example.test/banana.html")
    result = build_and_publish(
        db,
        PackageSpec(
            key="banana",
            display_name="Banana cultivation",
            version="1.0.0",
            language="en",
            region="Tamil Nadu, India",
        ),
        output_dir=tmp_path / "out",
    )
    db.commit()
    return result


class TestPublishing:
    def test_a_package_and_version_are_registered(
        self, db: Session, published
    ) -> None:
        package = db.scalar(
            select(KnowledgePackage).where(KnowledgePackage.package_key == "banana")
        )
        assert package is not None
        version = db.scalar(
            select(PackageVersion).where(PackageVersion.package_id == package.id)
        )
        assert version.version == "1.0.0"
        assert version.status.value == "published"
        assert version.is_current is True
        assert version.checksum_sha256 == published.build.checksum_sha256
        assert version.record_count == 1

    def test_the_artefact_is_stored_and_readable(self, db: Session, published) -> None:
        payload, version = read_artefact(db, package_key="banana")
        assert payload[:16] == b"SQLite format 3\x00"
        assert hashlib.sha256(payload).hexdigest() == version.checksum_sha256

    def test_the_licence_manifest_travels_with_the_version(
        self, db: Session, published
    ) -> None:
        version = published.version
        assert version.licence_manifest["licences"] == ["CC BY 4.0 (synthetic test fixture)"]
        assert version.source_manifest["sources"][0]["attribution"] == "Example Institute"

    def test_publishing_is_audited(self, db: Session, published) -> None:
        row = db.scalar(select(AuditLog).where(AuditLog.action == "package.published"))
        assert row is not None
        assert row.payload["package_key"] == "banana"
        assert row.payload["checksum_sha256"] == published.build.checksum_sha256

    def test_an_empty_package_is_refused(
        self, db: Session, tnau_source: KnowledgeSource, tmp_path: Path
    ) -> None:
        """An empty package on a phone is indistinguishable from a broken one."""
        record_permission(
            db, source=tnau_source, status="discovery_allowed", basis="Metadata only."
        )
        db.commit()
        with pytest.raises(PackagePublishError, match="Refusing to publish an empty"):
            build_and_publish(
                db,
                PackageSpec(key="empty", display_name="Empty", version="1.0.0"),
                output_dir=tmp_path / "e",
            )

    def test_republishing_the_same_version_is_refused(
        self, db: Session, published, tmp_path: Path
    ) -> None:
        """A phone may already hold 1.0.0; it must never change under it."""
        with pytest.raises(PackagePublishError, match="already exists"):
            build_and_publish(
                db,
                PackageSpec(key="banana", display_name="Banana", version="1.0.0"),
                output_dir=tmp_path / "again",
            )

    def test_a_new_version_supersedes_the_previous(
        self, db: Session, reviewer_user: User, published, tmp_path: Path
    ) -> None:
        source = db.scalar(select(KnowledgeSource))
        _approved(db, source, reviewer_user, "https://open.example.test/second.html")
        second = build_and_publish(
            db,
            PackageSpec(key="banana", display_name="Banana", version="1.1.0"),
            output_dir=tmp_path / "v2",
        )
        db.commit()
        assert second.version.is_current is True
        db.refresh(published.version)
        assert published.version.is_current is False
        assert second.version.record_count == 2


class TestDownloadApi:
    def test_the_catalogue_lists_the_published_package(
        self, client: TestClient, published
    ) -> None:
        body = client.get("/api/v1/packages").json()
        assert body["count"] == 1
        entry = body["packages"][0]
        assert entry["package_id"] == "banana"
        assert entry["version"] == "1.0.0"
        assert entry["checksum_sha256"] == published.build.checksum_sha256
        assert entry["download_url"].endswith("/packages/banana/download")

    def test_the_catalogue_needs_no_authentication(
        self, client: TestClient, published
    ) -> None:
        """The APK must never hold an administrative credential."""
        assert client.get("/api/v1/packages").status_code == 200
        assert client.get("/api/v1/packages/banana/manifest").status_code == 200

    def test_downloading_returns_the_real_sqlite_bytes(
        self, client: TestClient, published
    ) -> None:
        response = client.get("/api/v1/packages/banana/download")
        assert response.status_code == 200
        assert response.content[:16] == b"SQLite format 3\x00"
        assert len(response.content) == published.build.byte_size

    def test_the_checksum_header_matches_the_body(
        self, client: TestClient, published
    ) -> None:
        """The app verifies integrity from this header before installing."""
        response = client.get("/api/v1/packages/banana/download")
        assert response.headers["X-Checksum-SHA256"] == published.build.checksum_sha256
        assert hashlib.sha256(response.content).hexdigest() == (
            response.headers["X-Checksum-SHA256"]
        )

    def test_the_response_declares_its_version_and_schema(
        self, client: TestClient, published
    ) -> None:
        response = client.get("/api/v1/packages/banana/download")
        assert response.headers["X-Package-Version"] == "1.0.0"
        assert response.headers["X-Package-Schema-Version"] == "1.0.0"

    def test_the_downloaded_bytes_open_and_query_as_sqlite(
        self, client: TestClient, published, tmp_path: Path
    ) -> None:
        """The acceptance criterion: what the phone receives actually works."""
        response = client.get("/api/v1/packages/banana/download")
        landed = tmp_path / "downloaded.sqlite"
        landed.write_bytes(response.content)

        connection = sqlite3.connect(f"file:{landed}?mode=ro", uri=True)
        try:
            meta = dict(connection.execute("SELECT key, value FROM package_meta"))
            assert meta["package_key"] == "banana"
            rows = connection.execute(
                "SELECT sec.text FROM search"
                " JOIN search_map m ON m.rowid = search.rowid"
                " JOIN sections sec ON sec.id = m.section_id"
                " WHERE search MATCH 'potassium' ORDER BY rank"
            ).fetchall()
            assert rows, "offline search found nothing in the downloaded package"
            assert any("potassium" in row[0].lower() for row in rows)
        finally:
            connection.close()

    def test_an_unknown_package_is_a_404(self, client: TestClient) -> None:
        assert client.get("/api/v1/packages/nope/download").status_code == 404

    def test_the_versions_endpoint_lists_history(
        self, client: TestClient, published
    ) -> None:
        body = client.get("/api/v1/packages/banana/versions").json()
        assert body["count"] == 1
        assert body["versions"][0]["is_current"] is True

    def test_an_unpublished_version_stops_being_served(
        self, client: TestClient, db: Session, published
    ) -> None:
        """Withdrawing a package must actually withdraw it."""
        unpublish_version(db, package_key="banana", version="1.0.0")
        db.commit()
        assert client.get("/api/v1/packages/banana/download").status_code == 404
        assert client.get("/api/v1/packages").json()["count"] == 0


class TestRollback:
    def test_rolling_back_restores_the_earlier_version(
        self, db: Session, reviewer_user: User, published, tmp_path: Path
    ) -> None:
        source = db.scalar(select(KnowledgeSource))
        _approved(db, source, reviewer_user, "https://open.example.test/second.html")
        build_and_publish(
            db,
            PackageSpec(key="banana", display_name="Banana", version="1.1.0"),
            output_dir=tmp_path / "v2",
        )
        db.commit()

        restored = rollback_version(db, package_key="banana", to_version="1.0.0")
        db.commit()
        assert restored.version == "1.0.0"
        assert restored.is_current is True
        assert len(package_versions(db, "banana")) == 2

    def test_the_rolled_back_artefact_is_what_gets_served(
        self, client: TestClient, db: Session, reviewer_user: User, published, tmp_path: Path
    ) -> None:
        source = db.scalar(select(KnowledgeSource))
        _approved(db, source, reviewer_user, "https://open.example.test/second.html")
        build_and_publish(
            db,
            PackageSpec(key="banana", display_name="Banana", version="1.1.0"),
            output_dir=tmp_path / "v2",
        )
        db.commit()
        rollback_version(db, package_key="banana", to_version="1.0.0")
        db.commit()

        response = client.get("/api/v1/packages/banana/download")
        assert response.headers["X-Package-Version"] == "1.0.0"
        assert response.headers["X-Checksum-SHA256"] == published.build.checksum_sha256

    def test_rollback_is_audited(self, db: Session, reviewer_user: User, published, tmp_path: Path) -> None:
        source = db.scalar(select(KnowledgeSource))
        _approved(db, source, reviewer_user, "https://open.example.test/s.html")
        build_and_publish(
            db,
            PackageSpec(key="banana", display_name="Banana", version="1.1.0"),
            output_dir=tmp_path / "v2",
        )
        rollback_version(db, package_key="banana", to_version="1.0.0")
        db.commit()
        row = db.scalar(select(AuditLog).where(AuditLog.action == "package.rolled_back"))
        assert row.payload["to_version"] == "1.0.0"

    def test_rolling_back_to_a_missing_version_is_refused(
        self, db: Session, published
    ) -> None:
        with pytest.raises(PackagePublishError, match="does not exist"):
            rollback_version(db, package_key="banana", to_version="9.9.9")
