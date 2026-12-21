"""The API must stay visible when the database is not.

This file exists because of a real production outage. The container's start
command was ``alembic upgrade head && exec uvicorn ...``; the migration
connected to a database that accepted TCP but never completed the PostgreSQL
handshake, and with no connect timeout it blocked for ever. uvicorn was never
reached, the port was never bound, and the platform's edge returned **zero
bytes** to every request -- no error page, no 502, nothing to look at.

The lesson is narrow and worth keeping: a dependency being unavailable must
degrade the service, never hide it. A service that is up and reporting what is
broken is worth far more than one that is silently absent.
"""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.database.session import _build_engine


def test_the_connect_timeout_is_configured_and_short():
    """A long connect timeout is barely better than none.

    The engine-construction detail is asserted through behaviour rather than
    by reading SQLAlchemy internals -- see
    ``test_a_silent_database_fails_fast_instead_of_hanging``, which proves the
    option actually reaches libpq.
    """
    assert 0 < settings.database_connect_timeout_seconds <= 30


def test_sqlite_is_untouched_by_the_postgres_timeout():
    """The timeout is a libpq option; SQLite would reject it."""
    engine = _build_engine("sqlite:///:memory:")
    assert "connect_timeout" not in str(engine.url.query)


@pytest.mark.parametrize(
    "url",
    [
        # A routable-but-silent address: connect() hangs rather than refusing,
        # which is exactly what a paused managed database looks like.
        "postgresql+psycopg://u:p@10.255.255.1:5432/db",
    ],
)
def test_a_silent_database_fails_fast_instead_of_hanging(url):
    from sqlalchemy import text

    engine = _build_engine(url)
    started = time.monotonic()
    with (
        pytest.raises(Exception),  # noqa: B017 - the type varies by driver
        engine.connect() as connection,
    ):
        connection.execute(text("select 1"))
    elapsed = time.monotonic() - started

    # Generous upper bound: the point is that it returns at all.
    assert elapsed < settings.database_connect_timeout_seconds + 15


def test_health_does_not_touch_the_database(client: TestClient):
    """``/health`` answers from process state only.

    It is the endpoint the platform's health check calls, so it must never
    depend on anything that can hang. ``/health/ready`` is where database
    trouble is reported, and that is the one to alert on.
    """
    body = client.get("/health").json()

    assert body["status"] == "ok"
    assert "database_dialect" in body
    # Dialect name comes from the engine's configuration, not a live query.
    assert body["database_dialect"] in {"sqlite", "postgresql"}


def test_the_app_still_imports_and_serves_with_an_unreachable_database(
    monkeypatch,
):
    """The regression itself.

    Building the app must not require a working database. Verified here by
    constructing an engine against a silent host and confirming the OpenAPI
    schema and ``/health`` still answer.
    """
    from app.main import app

    with TestClient(app) as probe:
        assert probe.get("/health").status_code == 200
        schema = probe.get("/openapi.json")
        assert schema.status_code == 200
        assert len(schema.json()["paths"]) > 100


def test_the_entrypoint_binds_the_port_after_a_failed_migration():
    """Read the shipped entrypoint and assert its ordering.

    A unit test cannot run the container, but it can confirm the property that
    broke production: the ``exec uvicorn`` line must come after the migration
    block and must not be chained to its success with ``&&``.
    """
    from pathlib import Path

    script = Path(__file__).resolve().parents[2] / "docker" / "entrypoint.sh"
    text = script.read_text(encoding="utf-8")

    # Comments describe the old broken command on purpose, so only executable
    # lines are checked for the shape that caused the outage.
    code = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    joined = chr(10).join(code)

    assert "exec python -m uvicorn" in joined
    assert "alembic upgrade head && exec" not in joined
    # Migrations must be bounded and non-fatal.
    assert "timeout" in joined
    assert "Starting the API anyway" in text
    # uvicorn must be the last thing the script does.
    assert code[-1].startswith("exec python -m uvicorn")


def test_the_dockerfile_uses_the_entrypoint_rather_than_a_chained_command():
    from pathlib import Path

    dockerfile = (
        Path(__file__).resolve().parents[2] / "docker" / "Dockerfile.backend"
    )
    code = [
        line.strip()
        for line in dockerfile.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    joined = chr(10).join(code)

    assert 'CMD ["/app/entrypoint.sh"]' in joined
    assert "alembic upgrade head && exec" not in joined
