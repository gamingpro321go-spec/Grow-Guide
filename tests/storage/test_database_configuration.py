"""Database configuration: both dialects stay supported.

The ORM must run unchanged on SQLite (local development, tests) and on
PostgreSQL (Supabase, production). These tests pin the dialect-aware pieces
and the engine options each dialect needs, without requiring a live
PostgreSQL server.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from app.database.models import Base
from app.database.session import _build_engine
from app.database.types import GUID, JSONBType, StringArray

POOLER = (
    "postgresql+psycopg://postgres.abcdefghijkl:pa55word@"
    "aws-0-ap-south-1.pooler.supabase.com:5432/postgres"
)


class TestDialectAwareTypes:
    def test_guid_is_native_uuid_on_postgresql(self) -> None:
        compiled = GUID().load_dialect_impl(postgresql.dialect())
        assert "UUID" in str(compiled.compile(dialect=postgresql.dialect()))

    def test_guid_is_a_char_column_on_sqlite(self) -> None:
        compiled = GUID().load_dialect_impl(sqlite.dialect())
        assert "CHAR(36)" in str(compiled.compile(dialect=sqlite.dialect()))

    def test_guid_round_trips_a_uuid_on_both_dialects(self) -> None:
        value = uuid.uuid4()
        for dialect in (postgresql.dialect(), sqlite.dialect()):
            bound = GUID().process_bind_param(value, dialect)
            assert GUID().process_result_value(
                bound if dialect.name != "postgresql" else str(bound), dialect
            ) == value

    def test_json_columns_use_jsonb_on_postgresql(self) -> None:
        # Asserted on the compiled DDL rather than the Python class, because
        # SQLAlchemy wraps the type in a private dialect-specific subclass.
        dialect = postgresql.dialect()
        for column_type in (JSONBType(), StringArray()):
            compiled = column_type.load_dialect_impl(dialect)
            assert "JSONB" in str(compiled.compile(dialect=dialect))

    def test_json_columns_degrade_to_json_elsewhere(self) -> None:
        dialect = sqlite.dialect()
        compiled = JSONBType().load_dialect_impl(dialect)
        rendered = str(compiled.compile(dialect=dialect))
        assert "JSON" in rendered and "JSONB" not in rendered


class TestEngineConfiguration:
    def test_postgresql_gets_a_pre_pinged_pool(self) -> None:
        """A pooled Supabase connection can be closed by the server."""
        engine = _build_engine(POOLER)
        try:
            assert engine.pool._pre_ping is True
            assert engine.dialect.name == "postgresql"
        finally:
            engine.dispose()

    def test_the_pooler_credential_is_not_in_the_engine_repr(self) -> None:
        engine = _build_engine(POOLER)
        try:
            assert "pa55word" not in repr(engine)
            assert "pa55word" not in str(engine.url)
        finally:
            engine.dispose()

    def test_sqlite_keeps_its_local_development_options(self) -> None:
        engine = _build_engine("sqlite:///:memory:")
        try:
            assert engine.dialect.name == "sqlite"
        finally:
            engine.dispose()

    def test_the_session_pooler_port_is_used(self) -> None:
        """Port 5432 is the session pooler; 6543 is the transaction pooler.

        Alembic and SQLAlchemy's pool both need session-level state, which the
        transaction pooler does not keep, so the documented URL uses 5432.
        """
        engine = _build_engine(POOLER)
        try:
            assert engine.url.port == 5432
        finally:
            engine.dispose()


class TestSchemaPortability:
    def test_every_model_table_builds_on_sqlite(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        try:
            Base.metadata.create_all(bind=engine)
            created = set(inspect(engine).get_table_names())
            assert set(Base.metadata.tables) <= created
        finally:
            engine.dispose()

    def test_every_model_table_compiles_for_postgresql(self) -> None:
        """DDL must be valid for PostgreSQL without a server to try it on."""
        from sqlalchemy.schema import CreateTable

        dialect = postgresql.dialect()
        for table in Base.metadata.sorted_tables:
            statement = str(CreateTable(table).compile(dialect=dialect))
            assert statement.startswith("\nCREATE TABLE") or statement.startswith(
                "CREATE TABLE"
            )

    def test_the_new_observation_table_is_portable(self) -> None:
        from sqlalchemy.schema import CreateTable

        table = Base.metadata.tables["source_page_observations"]
        for dialect in (postgresql.dialect(), sqlite.dialect()):
            assert "source_page_observations" in str(
                CreateTable(table).compile(dialect=dialect)
            )


class TestLiveConnection:
    def test_the_configured_database_answers_a_query(self, db: Session) -> None:
        assert db.execute(text("SELECT 1")).scalar_one() == 1

    def test_writes_are_visible_within_the_session(self, db: Session) -> None:
        from app.database.models import KnowledgeSource
        from app.services.sources import register_source

        source = register_source(
            db,
            name="Connection Probe",
            base_url="https://agritech.tnau.ac.in/",
            category="agriculture",
        )
        db.commit()
        assert db.get(KnowledgeSource, source.id) is not None


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://u:p@aws-0-ap-south-1.pooler.supabase.com:5432/postgres",
        "sqlite:///./storage/foundry.db",
    ],
)
def test_both_documented_url_forms_are_accepted(url: str) -> None:
    engine = _build_engine(url)
    try:
        assert engine.dialect.name in ("postgresql", "sqlite")
    finally:
        engine.dispose()
