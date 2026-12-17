"""Logical database backup and restore.

``pg_dump`` is not available in every environment this platform runs in, and a
row-count snapshot is not a backup. This module produces a genuinely
restorable dump using PostgreSQL's own ``COPY ... TO STDOUT`` / ``COPY ...
FROM STDIN`` protocol through psycopg, which is the same wire mechanism
``pg_dump``'s data section uses.

What it does cover: every table's full contents, in foreign-key-safe order,
with the Alembic revision recorded so a restore can be matched to the schema
that produced it.

What it does NOT cover, stated plainly because the difference matters: schema
DDL, sequences owned outside the ORM, roles, grants, extensions and storage
objects. The schema is reproducible from the Alembic migrations, so a restore
is "migrate to the recorded revision, then load the data". A backup taken at
one revision must not be loaded into a database at a different revision, and
:func:`restore_dump` refuses to do so unless explicitly forced.

Verification is part of the contract: :func:`verify_dump` re-reads a dump and
compares its per-table row counts against the live database, so a backup is
never *claimed* to be restorable without being checked.
"""
from __future__ import annotations

import csv
import gzip
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.database.models import Base

#: Dump format version. Bumped if the on-disk layout changes.
DUMP_FORMAT_VERSION = "1"

#: Tables excluded from the data dump. ``alembic_version`` is recorded in the
#: manifest instead, because the restore procedure sets it via migration.
EXCLUDED_TABLES: frozenset[str] = frozenset({"alembic_version"})


@dataclass
class TableDump:
    name: str
    row_count: int
    columns: list[str] = field(default_factory=list)


@dataclass
class DumpManifest:
    created_at: str
    alembic_revision: str | None
    dialect: str
    server_version: str | None
    format_version: str
    tables: list[TableDump] = field(default_factory=list)
    total_rows: int = 0
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "created_at": self.created_at,
            "alembic_revision": self.alembic_revision,
            "dialect": self.dialect,
            "server_version": self.server_version,
            "format_version": self.format_version,
            "total_rows": self.total_rows,
            "tables": [
                {"name": t.name, "row_count": t.row_count, "columns": t.columns}
                for t in self.tables
            ],
            "notes": self.notes,
        }


def ordered_tables(engine: Engine) -> list[str]:
    """Tables in foreign-key-safe insertion order."""
    present = set(inspect(engine).get_table_names())
    return [
        table.name
        for table in Base.metadata.sorted_tables
        if table.name in present and table.name not in EXCLUDED_TABLES
    ]


def _alembic_revision(engine: Engine) -> str | None:
    try:
        with engine.connect() as connection:
            return connection.execute(
                text("select version_num from alembic_version")
            ).scalar()
    except Exception:
        return None


def _server_version(engine: Engine) -> str | None:
    if engine.dialect.name != "postgresql":
        return None
    try:
        with engine.connect() as connection:
            return connection.execute(text("show server_version")).scalar()
    except Exception:
        return None


def create_dump(engine: Engine, destination: Path, *, compress: bool = True) -> DumpManifest:
    """Write a restorable logical dump to ``destination``.

    The dump is a directory containing ``manifest.json`` and one CSV per table
    (gzip-compressed by default). CSV is used because PostgreSQL can both emit
    and ingest it natively via COPY, so a restore needs no bespoke parser.
    """
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)

    manifest = DumpManifest(
        created_at=datetime.now(UTC).isoformat(),
        alembic_revision=_alembic_revision(engine),
        dialect=engine.dialect.name,
        server_version=_server_version(engine),
        format_version=DUMP_FORMAT_VERSION,
    )
    manifest.notes.append(
        "Data-only dump. Restore procedure: create an empty database, run "
        "`alembic upgrade` to the recorded revision, then load this dump."
    )
    if engine.dialect.name != "postgresql":
        manifest.notes.append(
            f"Taken from a {engine.dialect.name} database; column types are the "
            "portable forms, so restoring into PostgreSQL relies on its input "
            "parsing."
        )

    inspector = inspect(engine)
    suffix = ".csv.gz" if compress else ".csv"

    for table_name in ordered_tables(engine):
        columns = [c["name"] for c in inspector.get_columns(table_name)]
        path = destination / f"{table_name}{suffix}"
        row_count = _dump_table(engine, table_name, columns, path, compress=compress)
        manifest.tables.append(
            TableDump(name=table_name, row_count=row_count, columns=columns)
        )
        manifest.total_rows += row_count

    (destination / "manifest.json").write_text(
        json.dumps(manifest.as_dict(), indent=2), encoding="utf-8"
    )
    return manifest


def _dump_table(
    engine: Engine, table_name: str, columns: list[str], path: Path, *, compress: bool
) -> int:
    """Write one table. Uses server-side COPY on PostgreSQL."""
    quoted = ", ".join(f'"{c}"' for c in columns)
    opener = gzip.open if compress else open

    if engine.dialect.name == "postgresql":
        raw = engine.raw_connection()
        try:
            # COPY streams server-side; the whole table is never held in memory.
            with (
                raw.cursor() as cursor,
                opener(path, "wt", encoding="utf-8", newline="") as fh,
                cursor.copy(
                    f'COPY (SELECT {quoted} FROM "{table_name}") TO STDOUT '
                    "WITH (FORMAT csv, HEADER true)"
                ) as copy,
            ):
                for chunk in copy:
                    fh.write(bytes(chunk).decode("utf-8"))
            with raw.cursor() as cursor:
                cursor.execute(f'SELECT count(*) FROM "{table_name}"')
                return int(cursor.fetchone()[0])
        finally:
            raw.close()

    # Portable fallback (SQLite and others): stream rows through csv.
    with engine.connect() as connection, opener(
        path, "wt", encoding="utf-8", newline=""
    ) as fh:
        writer = csv.writer(fh)
        writer.writerow(columns)
        count = 0
        result = connection.execution_options(stream_results=True).execute(
            text(f'SELECT {quoted} FROM "{table_name}"')
        )
        for row in result:
            writer.writerow(["" if v is None else v for v in row])
            count += 1
        return count


def read_manifest(source: Path) -> DumpManifest:
    data = json.loads((Path(source) / "manifest.json").read_text(encoding="utf-8"))
    return DumpManifest(
        created_at=data["created_at"],
        alembic_revision=data.get("alembic_revision"),
        dialect=data.get("dialect", "unknown"),
        server_version=data.get("server_version"),
        format_version=data.get("format_version", "unknown"),
        tables=[
            TableDump(name=t["name"], row_count=t["row_count"], columns=t.get("columns", []))
            for t in data.get("tables", [])
        ],
        total_rows=data.get("total_rows", 0),
        notes=data.get("notes", []),
    )


def verify_dump(engine: Engine, source: Path) -> dict:
    """Check a dump against the live database.

    Confirms the manifest parses, every table file exists and is readable, the
    row count in each file matches the manifest, and the manifest matches the
    database it was taken from. This is what lets a backup be called verified
    rather than merely written.
    """
    source = Path(source)
    report: dict = {
        "source": str(source),
        "ok": True,
        "manifest_revision": None,
        "database_revision": _alembic_revision(engine),
        "revision_matches": False,
        "tables_checked": 0,
        "total_rows_in_dump": 0,
        "problems": [],
    }

    if not (source / "manifest.json").exists():
        report["ok"] = False
        report["problems"].append("manifest.json is missing; this is not a dump directory.")
        return report

    try:
        manifest = read_manifest(source)
    except (json.JSONDecodeError, KeyError) as exc:
        report["ok"] = False
        report["problems"].append(f"manifest.json is unreadable: {exc}")
        return report

    report["manifest_revision"] = manifest.alembic_revision
    report["revision_matches"] = manifest.alembic_revision == report["database_revision"]
    if not report["revision_matches"]:
        report["problems"].append(
            f"Dump was taken at revision {manifest.alembic_revision} but the database "
            f"is at {report['database_revision']}. Restore into a database migrated "
            "to the dump's revision."
        )

    live_counts: dict[str, int] = {}
    with engine.connect() as connection:
        for table in manifest.tables:
            try:
                live_counts[table.name] = int(
                    connection.execute(
                        text(f'SELECT count(*) FROM "{table.name}"')
                    ).scalar()
                    or 0
                )
            except Exception as exc:
                live_counts[table.name] = -1
                report["problems"].append(f"{table.name}: not readable live ({exc})")

    for table in manifest.tables:
        path_gz = source / f"{table.name}.csv.gz"
        path_plain = source / f"{table.name}.csv"
        path = path_gz if path_gz.exists() else path_plain
        if not path.exists():
            report["ok"] = False
            report["problems"].append(f"{table.name}: data file is missing.")
            continue

        try:
            opener = gzip.open if path.suffix == ".gz" else open
            with opener(path, "rt", encoding="utf-8", newline="") as fh:
                reader = csv.reader(fh)
                header = next(reader, None)
                rows = sum(1 for _ in reader)
        except (OSError, csv.Error, UnicodeDecodeError) as exc:
            report["ok"] = False
            report["problems"].append(f"{table.name}: data file is unreadable ({exc}).")
            continue

        report["tables_checked"] += 1
        report["total_rows_in_dump"] += rows

        if header is None:
            report["ok"] = False
            report["problems"].append(f"{table.name}: file has no header row.")
        elif table.columns and header != table.columns:
            report["ok"] = False
            report["problems"].append(
                f"{table.name}: header does not match the manifest column list."
            )
        if rows != table.row_count:
            report["ok"] = False
            report["problems"].append(
                f"{table.name}: file holds {rows} rows but the manifest claims "
                f"{table.row_count}."
            )
        live = live_counts.get(table.name)
        if live is not None and live >= 0 and live != table.row_count:
            report["problems"].append(
                f"{table.name}: database now holds {live} rows against {table.row_count} "
                "in the dump (expected if the database changed after the dump)."
            )

    if report["problems"] and report["ok"]:
        # Drift notes alone do not invalidate the dump.
        report["note"] = (
            "Dump is internally consistent. Differences against the live database "
            "are listed; they are expected when rows changed after the dump."
        )
    return report


def restore_dump(
    engine: Engine, source: Path, *, force_revision_mismatch: bool = False
) -> dict:
    """Load a dump into an EMPTY, already-migrated database.

    Refuses to run when a target table already holds rows: overwriting live
    data silently is never the right default. Tables load in foreign-key-safe
    order, inside one transaction, so a partial restore cannot be left behind.
    """
    source = Path(source)
    manifest = read_manifest(source)
    report: dict = {"source": str(source), "restored": {}, "total_rows": 0, "problems": []}

    database_revision = _alembic_revision(engine)
    if manifest.alembic_revision != database_revision and not force_revision_mismatch:
        raise ValueError(
            f"Dump revision {manifest.alembic_revision} does not match the database "
            f"revision {database_revision}. Migrate the target to the dump's "
            "revision, or pass force_revision_mismatch=True deliberately."
        )

    order = {name: i for i, name in enumerate(ordered_tables(engine))}
    tables = sorted(manifest.tables, key=lambda t: order.get(t.name, 10_000))

    with engine.connect() as connection:
        for table in tables:
            existing = connection.execute(
                text(f'SELECT count(*) FROM "{table.name}"')
            ).scalar()
            if existing:
                raise ValueError(
                    f"Table {table.name} already holds {existing} row(s). Restore "
                    "into an empty database."
                )

    if engine.dialect.name == "postgresql":
        raw = engine.raw_connection()
        try:
            with raw.cursor() as cursor:
                for table in tables:
                    path_gz = source / f"{table.name}.csv.gz"
                    path = path_gz if path_gz.exists() else source / f"{table.name}.csv"
                    if not path.exists():
                        report["problems"].append(f"{table.name}: data file missing; skipped.")
                        continue
                    quoted = ", ".join(f'"{c}"' for c in table.columns)
                    opener = gzip.open if path.suffix == ".gz" else open
                    with opener(path, "rt", encoding="utf-8", newline="") as fh, cursor.copy(
                        f'COPY "{table.name}" ({quoted}) FROM STDIN '
                        "WITH (FORMAT csv, HEADER true)"
                    ) as copy:
                        for line in fh:
                            copy.write(line.encode("utf-8"))
                    report["restored"][table.name] = table.row_count
                    report["total_rows"] += table.row_count
            raw.commit()
        except Exception:
            raw.rollback()
            raise
        finally:
            raw.close()
        return report

    # Portable fallback.
    with engine.begin() as connection:
        for table in tables:
            path_gz = source / f"{table.name}.csv.gz"
            path = path_gz if path_gz.exists() else source / f"{table.name}.csv"
            if not path.exists():
                report["problems"].append(f"{table.name}: data file missing; skipped.")
                continue
            opener = gzip.open if path.suffix == ".gz" else open
            with opener(path, "rt", encoding="utf-8", newline="") as fh:
                reader = csv.reader(fh)
                header = next(reader, None) or table.columns
                placeholders = ", ".join(f":{c}" for c in header)
                quoted = ", ".join(f'"{c}"' for c in header)
                statement = text(
                    f'INSERT INTO "{table.name}" ({quoted}) VALUES ({placeholders})'
                )
                batch: list[dict] = []
                loaded = 0
                for row in reader:
                    batch.append(
                        {c: (None if v == "" else v) for c, v in zip(header, row, strict=False)}
                    )
                    if len(batch) >= 500:
                        connection.execute(statement, batch)
                        loaded += len(batch)
                        batch = []
                if batch:
                    connection.execute(statement, batch)
                    loaded += len(batch)
            report["restored"][table.name] = loaded
            report["total_rows"] += loaded
    return report
