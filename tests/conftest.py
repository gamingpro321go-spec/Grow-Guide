"""Shared pytest fixtures.

Tests run against a file-backed SQLite database created from the ORM
metadata. The schema itself is also verified against Alembic in
tests/integration/test_migrations.py.
"""
from __future__ import annotations

import os
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))
sys.path.insert(0, str(REPO_ROOT))

# Configure the environment BEFORE app.core.config is imported.
# A per-process filename keeps concurrent or interrupted runs from locking
# each other's database on Windows, and guarantees a clean starting schema.
TEST_DB = REPO_ROOT / "storage" / "temporary" / f"test_foundry_{os.getpid()}.db"
TEST_DB.parent.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("DATABASE_URL", f"sqlite:///{TEST_DB.as_posix()}")
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-production")
os.environ.setdefault("JOBS_RUN_INLINE", "true")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.auth.security import hash_password  # noqa: E402
from app.database.models import (  # noqa: E402
    Base,
    DocumentSection,
    KnowledgeCategory,
    KnowledgeClaim,
    KnowledgeRecord,
    KnowledgeSource,
    SourceDocument,
    User,
    UserRole,
)
from app.database.session import SessionLocal, engine  # noqa: E402
from app.main import _hits as _rate_limit_hits  # noqa: E402
from app.main import app  # noqa: E402
from app.services.sources import register_source  # noqa: E402

ADMIN_PASSWORD = "Foundry-Test-1234!"


@pytest.fixture(scope="session", autouse=True)
def _create_schema() -> Iterator[None]:
    Base.metadata.create_all(bind=engine)
    yield
    engine.dispose()
    TEST_DB.unlink(missing_ok=True)


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> Iterator[None]:
    """Clear the API rate limiter between tests.

    The limiter is real and shared process-wide, so without this the login
    cap (10/60s) would reject fixtures partway through a run. Its behaviour
    is asserted directly in tests/security/test_api_hardening.py.
    """
    _rate_limit_hits.clear()
    yield
    _rate_limit_hits.clear()


@pytest.fixture(autouse=True)
def _isolated_storage(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Point object storage at a throwaway directory for every test.

    Without this the local storage backend would write into the developer's
    real ``storage/`` tree. The backend is cached process-wide, so the cache is
    cleared on the way in and out.

    Real Supabase credentials in a developer's ``.env`` must not change how the
    suite behaves, so they are cleared for the duration of each test. Tests that
    need the Supabase backend set it up explicitly and mock the transport.
    """
    from app.core.config import settings as app_settings
    from app.storage import reset_storage_cache

    saved = {
        "storage_local_root": app_settings.storage_local_root,
        "storage_backend": app_settings.storage_backend,
        "supabase_url": app_settings.supabase_url,
        "supabase_secret_key": app_settings.supabase_secret_key,
    }
    app_settings.storage_local_root = tmp_path_factory.mktemp("object-storage")
    app_settings.storage_backend = "local"
    app_settings.supabase_url = None
    app_settings.supabase_secret_key = None
    reset_storage_cache()
    yield
    for name, value in saved.items():
        setattr(app_settings, name, value)
    reset_storage_cache()


@pytest.fixture(autouse=True)
def _clean_tables() -> Iterator[None]:
    """Truncate between tests so each one starts from a known state."""
    yield
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.exec_driver_sql(f'DELETE FROM "{table.name}"')


@pytest.fixture
def db() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    finally:
        session.close()


def _make_user(db: Session, role: UserRole, email: str | None = None) -> User:
    user = User(
        email=email or f"{role.value}-{uuid.uuid4().hex[:8]}@foundry.test",
        full_name=f"Test {role.value}",
        hashed_password=hash_password(ADMIN_PASSWORD),
        role=role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    return user


@pytest.fixture
def admin_user(db: Session) -> User:
    return _make_user(db, UserRole.ADMIN, "admin@foundry.test")


@pytest.fixture
def viewer_user(db: Session) -> User:
    return _make_user(db, UserRole.VIEWER, "viewer@foundry.test")


@pytest.fixture
def reviewer_user(db: Session) -> User:
    return _make_user(db, UserRole.REVIEWER, "reviewer@foundry.test")


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def auth_headers(client: TestClient, email: str, password: str = ADMIN_PASSWORD) -> dict:
    response = client.post(
        "/api/v1/auth/login", data={"username": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def admin_headers(client: TestClient, admin_user: User) -> dict:
    return auth_headers(client, admin_user.email)


@pytest.fixture
def viewer_headers(client: TestClient, viewer_user: User) -> dict:
    return auth_headers(client, viewer_user.email)


@pytest.fixture
def tnau_source(db: Session, admin_user: User) -> KnowledgeSource:
    source = register_source(
        db,
        name="TNAU Agritech Portal",
        base_url="https://agritech.tnau.ac.in/",
        category="agriculture",
        created_by=admin_user,
        organisation="Tamil Nadu Agricultural University",
        region="Tamil Nadu, India",
        languages=["en", "ta"],
        collection_scope="domain_discovery",
        crawl_depth=1,
        permitted_file_types=["text/html", "application/pdf"],
        permission_status="pending",
        # Tests talk to a mocked site, so the politeness delay would only
        # slow the suite down. Production sources keep their real delay.
        request_delay_seconds=0,
    )
    db.commit()
    return source


# --- provenance fixtures --------------------------------------------------
#
# Real rows, not stubs: anything that claims provenance must point at a record
# that actually exists, so the tests build the same chain production does.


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
def second_document(db: Session, tnau_source: KnowledgeSource) -> SourceDocument:
    doc = SourceDocument(
        source_id=tnau_source.id,
        url="https://agritech.tnau.ac.in/agriculture/paddy_nutrients.html",
        title="Paddy Nutrient Management",
        document_type="html",
        language="en",
    )
    db.add(doc)
    db.commit()
    return doc


@pytest.fixture
def claim(db: Session, tnau_source: KnowledgeSource) -> KnowledgeClaim:
    record = KnowledgeRecord(
        title="Paddy nitrogen requirement",
        category=KnowledgeCategory.AGRICULTURE,
        source_id=tnau_source.id,
        language="en",
    )
    db.add(record)
    db.flush()
    row = KnowledgeClaim(
        record_id=record.id,
        claim_type="nutrient_requirement",
        statement="Transplanted paddy requires 120 kg N per hectare.",
        crop_name="Paddy",
        region="Tamil Nadu",
        season="kharif",
        original_value_text="120 kg/ha",
        original_unit="kg/ha",
        source_id=tnau_source.id,
        source_url="https://agritech.tnau.ac.in/agriculture/paddy.html",
        language="en",
    )
    db.add(row)
    db.commit()
    return row


@pytest.fixture
def permitted_source(db: Session, admin_user: User) -> KnowledgeSource:
    """A source that has recorded permission to use its extracted content.

    Separate from ``tnau_source``, which is deliberately left pending: TNAU is
    discovery-only, and tests must not quietly grant it rights it does not
    have.
    """
    source = register_source(
        db,
        name="Permitted Extension Portal",
        base_url="https://permitted.example.org/",
        category="agriculture",
        created_by=admin_user,
        organisation="Example Agricultural Department",
        region="Tamil Nadu, India",
        languages=["en"],
        collection_scope="domain_discovery",
        crawl_depth=1,
        permitted_file_types=["text/html"],
        permission_status="extraction_allowed",
        request_delay_seconds=0,
    )
    db.commit()
    return source


@pytest.fixture
def sectioned_document(db: Session, permitted_source: KnowledgeSource) -> SourceDocument:
    """A document with real prose sections, for retrieval and extraction.

    The text is written here rather than copied from any real site, so no
    source's content is reproduced in the test suite.
    """
    doc = SourceDocument(
        source_id=permitted_source.id,
        url="https://permitted.example.org/paddy.html",
        title="Paddy Cultivation Guide",
        document_type="html",
        language="en",
    )
    db.add(doc)
    db.flush()

    blocks = [
        ("heading", "Nutrient management", "Nutrient management", 1),
        (
            "paragraph",
            "For transplanted paddy, apply 120 kg/ha of nitrogen in three split "
            "doses: half as a basal dressing, one quarter at tillering and one "
            "quarter at panicle initiation. Phosphorus is applied entirely as a "
            "basal dose.",
            "Nutrient management",
            1,
        ),
        ("heading", "Water management", "Water management", 2),
        (
            "paragraph",
            "Maintain two to five cm of standing water from transplanting until "
            "the dough stage. Drain the field ten days before harvest to help "
            "grain hardening and machine access.",
            "Water management",
            2,
        ),
        (
            "paragraph",
            "Clay loam retains moisture well and suits transplanted paddy. "
            "Sandy loam needs more frequent irrigation during the vegetative "
            "stage.",
            "Soil suitability",
            3,
        ),
    ]
    for ordinal, (kind, text, path, page) in enumerate(blocks):
        db.add(
            DocumentSection(
                document_id=doc.id,
                ordinal=ordinal,
                kind=kind,
                text=text,
                section_path=path,
                page_number=page,
                language="en",
                character_count=len(text),
            )
        )
    db.commit()
    return doc
