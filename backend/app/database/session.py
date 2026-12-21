"""Engine and session management."""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings


def _build_engine(url: str) -> Engine:
    kwargs: dict = {"echo": settings.database_echo, "future": True}
    if url.startswith("sqlite"):
        # A discovery crawl holds a write transaction while it works, and the
        # API serves reads concurrently. WAL plus a busy timeout (applied in
        # _sqlite_pragmas below) lets those coexist instead of raising
        # "database is locked". PostgreSQL needs none of this.
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30.0}
    else:
        kwargs["pool_pre_ping"] = True
        kwargs["pool_size"] = 10
        kwargs["max_overflow"] = 20
        # A connect timeout is not optional on a hosted deployment.
        #
        # Without it psycopg blocks for ever on a socket that accepts TCP but
        # never completes the PostgreSQL handshake -- which is exactly what a
        # paused or overloaded managed database looks like. That is not a
        # hypothetical: it took the production API down. The container's start
        # command ran `alembic upgrade head` before binding the port, the
        # migration hung on connect with no timeout, uvicorn never started,
        # and the host's edge returned zero bytes for every request. A dead
        # database must surface as a fast, legible error, never as a hang.
        kwargs["connect_args"] = {
            "connect_timeout": settings.database_connect_timeout_seconds,
        }
    return create_engine(url, **kwargs)


engine = _build_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_connection, connection_record):
    """SQLite needs foreign keys, WAL and a busy timeout switched on per
    connection; none of these are defaults."""
    if type(dbapi_connection).__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        # WAL lets a reader proceed while a long crawl transaction writes.
        cursor.execute("PRAGMA journal_mode=WAL")
        # Wait rather than failing immediately when a write lock is held.
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a request-scoped session."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
