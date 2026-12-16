"""Dialect-aware column types.

PostgreSQL is the canonical database and uses native ``UUID`` and ``JSONB``.
The same models must also run on SQLite so the platform is testable and
locally runnable without a PostgreSQL server, so each type below degrades to
a portable representation outside PostgreSQL.
"""
from __future__ import annotations

import uuid

from sqlalchemy import CHAR, JSON, String, TypeDecorator
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID


class GUID(TypeDecorator):
    """Stable UUID primary/foreign key.

    Postgres: native ``uuid``. Elsewhere: 36-char canonical string.
    """

    impl = CHAR
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PGUUID(as_uuid=True))
        return dialect.type_descriptor(CHAR(36))

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if not isinstance(value, uuid.UUID):
            value = uuid.UUID(str(value))
        if dialect.name == "postgresql":
            return value
        return str(value)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, uuid.UUID):
            return value
        return uuid.UUID(str(value))


class JSONBType(TypeDecorator):
    """Extensible scientific metadata: ``jsonb`` on Postgres, ``json`` elsewhere."""

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(JSONB())
        return dialect.type_descriptor(JSON())


class StringArray(TypeDecorator):
    """Small string lists. Stored as JSON for cross-dialect portability."""

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(JSONB())
        return dialect.type_descriptor(JSON())


__all__ = ["GUID", "JSONBType", "String", "StringArray"]
