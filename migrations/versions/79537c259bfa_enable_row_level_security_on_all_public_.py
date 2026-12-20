"""Enable row level security on all public tables

Revision ID: 79537c259bfa
Revises: b4800af4a58c
Create Date: 2026-12-20

A security audit found row level security **disabled on all 54 tables**.

Why that matters on this deployment specifically: the database is a Supabase
project, and Supabase exposes every table through PostgREST at `/rest/v1`
using the project's publishable "anon" key. That key is not a secret -- it is
designed to be embedded in client applications -- and **RLS is the only thing
standing between it and the data**. With RLS off, anyone holding it could read
users, audit logs, source documents and every agricultural claim.

No client of ours uses that key today, so this was not an active breach. It was
a missing control, which is worse to leave in place than to find: the day
somebody adds a direct-from-browser Supabase call, the exposure arrives
silently and complete.

Enabling RLS with **no policies** denies all access by default. That is the
correct posture here because nothing is supposed to reach these tables except
the API:

* The application connects as `postgres`, which owns the tables and has
  `rolbypassrls = true`. It is unaffected -- verified against the live
  database before writing this migration, not assumed.
* `anon` and `authenticated` get nothing, which is exactly right: all
  authorisation lives in the API's seven-role model, and a second, divergent
  copy of those rules expressed as SQL policies would be a liability rather
  than defence in depth.

PostgreSQL only. SQLite has no equivalent, so the test database skips it.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '79537c259bfa'
down_revision = 'b4800af4a58c'
branch_labels = None
depends_on = None


def _public_tables(connection) -> list[str]:
    """Every ordinary table in `public`, read at migration time.

    Deliberately not a hard-coded list: a table added later must not quietly
    miss out on the control because someone forgot to extend an array here.
    """
    rows = connection.execute(
        sa.text(
            """
            SELECT c.relname
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relkind = 'r'
            ORDER BY c.relname
            """
        )
    ).fetchall()
    return [row[0] for row in rows]


def upgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name != "postgresql":
        # SQLite has no row level security; the test database relies on the
        # API's own authorisation, which is what the suite exercises.
        return

    for table in _public_tables(connection):
        # alembic_version is managed by the migration tool itself and is read
        # with the owning role; locking it adds nothing and risks confusing a
        # future upgrade.
        if table == "alembic_version":
            continue
        connection.execute(
            sa.text(f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY')
        )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name != "postgresql":
        return

    for table in _public_tables(connection):
        if table == "alembic_version":
            continue
        connection.execute(
            sa.text(f'ALTER TABLE public."{table}" DISABLE ROW LEVEL SECURITY')
        )
