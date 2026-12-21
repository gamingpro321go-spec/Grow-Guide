#!/bin/sh
# Container start-up for the Foundry API.
#
# The previous start command was:
#
#     alembic upgrade head && exec uvicorn ...
#
# which took the production service down. `alembic upgrade head` connected to
# the database with no connect timeout, the connection accepted TCP but never
# completed the PostgreSQL handshake, and the migration blocked for ever.
# uvicorn was never reached, the port was never bound, and the platform's edge
# returned zero bytes to every request. There was nothing to look at: no error
# page, no 502, no log line after the migration started -- just a hang.
#
# Two things were wrong with that, and both are fixed here.
#
# 1. **Migrations gated the port.** A schema step that cannot complete should
#    not be able to make the service invisible. Here migrations run with a hard
#    timeout and a failure is logged loudly but does NOT stop the server: the
#    API comes up, `/health` answers, and `/health/ready` reports the database
#    as unusable. A service that is up and telling you what is broken is worth
#    far more than one that is silently absent.
#
# 2. **No timeout anywhere.** `timeout` bounds the migration here, and
#    DATABASE_CONNECT_TIMEOUT_SECONDS bounds the connect inside the
#    application, so neither layer can hang indefinitely.
#
# The trade-off is deliberate and worth stating: a failed migration now means
# the service runs against an out-of-date schema rather than not running at
# all. Requests that need the new schema will fail with a real error, which is
# diagnosable. `/health/ready` is the thing to alert on, not `/health`.
set -u

MIGRATION_TIMEOUT="${MIGRATION_TIMEOUT_SECONDS:-120}"
PORT="${PORT:-8000}"

echo "[entrypoint] starting; migration timeout ${MIGRATION_TIMEOUT}s, port ${PORT}"

if [ "${RUN_MIGRATIONS_ON_BOOT:-true}" = "true" ]; then
    echo "[entrypoint] running database migrations"
    # `timeout` returns 124 when it had to kill the command.
    if timeout "${MIGRATION_TIMEOUT}" python -m alembic upgrade head; then
        echo "[entrypoint] migrations complete"
    else
        code=$?
        if [ "${code}" = "124" ]; then
            echo "[entrypoint] ERROR: migrations timed out after ${MIGRATION_TIMEOUT}s." >&2
            echo "[entrypoint] The database accepted a connection but did not" >&2
            echo "[entrypoint] answer. Check that it is awake and reachable." >&2
        else
            echo "[entrypoint] ERROR: migrations failed with exit code ${code}." >&2
        fi
        echo "[entrypoint] Starting the API anyway so the failure is visible" >&2
        echo "[entrypoint] at /health/ready instead of the service vanishing." >&2
    fi
else
    echo "[entrypoint] RUN_MIGRATIONS_ON_BOOT is not 'true'; skipping migrations"
fi

echo "[entrypoint] binding 0.0.0.0:${PORT}"
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT}"
