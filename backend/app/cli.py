"""Operational CLI.

    python -m app.cli init-db                 # run migrations
    python -m app.cli create-admin ...        # bootstrap an administrator
    python -m app.cli register-tnau           # register the TNAU source (pending)
    python -m app.cli discover <source-slug>  # run a discovery-only audit
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import select

from app.auth.security import WeakPasswordError, hash_password
from app.core.config import REPO_ROOT, settings
from app.database.models import (
    IngestionJob,
    KnowledgeSource,
    PermissionStatus,
    User,
    UserRole,
)
from app.database.session import SessionLocal, engine
from app.services import audit
from app.services.discovery_jobs import create_discovery_job, execute_discovery_job
from app.services.sources import record_permission, register_source


def cmd_init_db(_: argparse.Namespace) -> int:
    """Apply Alembic migrations to the configured database."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", settings.database_url)
    Path(REPO_ROOT / "storage").mkdir(parents=True, exist_ok=True)
    command.upgrade(cfg, "head")
    print(f"Migrations applied to {engine.dialect.name} database.")
    return 0


def cmd_create_admin(args: argparse.Namespace) -> int:
    email = args.email.strip().lower()
    with SessionLocal() as db:
        if db.scalar(select(User).where(User.email == email)):
            print(f"User {email} already exists.", file=sys.stderr)
            return 1
        try:
            hashed = hash_password(args.password)
        except WeakPasswordError as exc:
            print(f"Rejected: {exc}", file=sys.stderr)
            return 1
        user = User(
            email=email,
            full_name=args.name,
            hashed_password=hashed,
            role=UserRole(args.role),
            is_active=True,
        )
        db.add(user)
        db.flush()
        audit.record(
            db,
            action="user.created",
            actor=user,
            entity_type="user",
            entity_id=user.id,
            summary=f"Bootstrap {user.role.value} account created via CLI",
        )
        db.commit()
        print(f"Created {user.role.value}: {user.email}")
    return 0


def cmd_register_tnau(_: argparse.Namespace) -> int:
    from connectors.tnau import TEMPLATE

    payload = TEMPLATE.as_registration_payload()
    with SessionLocal() as db:
        existing = db.scalar(
            select(KnowledgeSource).where(KnowledgeSource.base_url == payload["base_url"])
        )
        if existing is not None:
            print(f"Already registered as {existing.slug} (id={existing.id}).")
            return 0
        source = register_source(db, **payload)
        audit.record(
            db,
            action="source.registered",
            entity_type="knowledge_source",
            entity_id=source.id,
            summary=f"Registered {source.name} via CLI (permission: pending)",
        )
        db.commit()
        print(f"Registered {source.name} as {source.slug} (id={source.id}).")
        print(f"Permission status: {source.permission_status.value} -- extraction is BLOCKED.")
    return 0


def cmd_record_permission(args: argparse.Namespace) -> int:
    """Record a permission grant against a source.

    Statuses beyond discovery require --basis or --evidence-url, mirroring the
    API rule: a status with no recorded legal basis grants nothing.
    """
    elevated = {"extraction_allowed", "derivative_use_allowed", "redistribution_allowed"}
    if args.status in elevated and not (args.basis or args.evidence_url):
        print(
            f"Recording {args.status!r} requires --basis and/or --evidence-url "
            "describing the written permission, licence or statutory exception.",
            file=sys.stderr,
        )
        return 1

    with SessionLocal() as db:
        source = db.scalar(select(KnowledgeSource).where(KnowledgeSource.slug == args.slug))
        if source is None:
            print(f"No source with slug {args.slug!r}.", file=sys.stderr)
            return 1
        previous = source.permission_status.value
        grant = record_permission(
            db,
            source=source,
            status=args.status,
            basis=args.basis,
            evidence_url=args.evidence_url,
            image_level_permission=args.image_permission,
        )
        audit.record(
            db,
            action="source.permission_recorded",
            entity_type="source_permission",
            entity_id=grant.id,
            summary=f"{source.name}: permission {previous} -> {args.status} (via CLI)",
            payload={"from": previous, "to": args.status},
        )
        db.commit()
        print(f"{source.name}: {previous} -> {args.status}")
    return 0


def cmd_discover(args: argparse.Namespace) -> int:
    with SessionLocal() as db:
        source = db.scalar(select(KnowledgeSource).where(KnowledgeSource.slug == args.slug))
        if source is None:
            print(f"No source with slug {args.slug!r}.", file=sys.stderr)
            return 1
        job = create_discovery_job(
            db,
            source=source,
            reference=args.reference,
            max_depth=args.depth,
            max_urls=args.max_urls,
        )
        db.commit()
        print(f"Job {job.reference} created with status {job.status.value}.")
        if job.status.value == "blocked_by_permission":
            print(f"BLOCKED: {job.failure_reason}", file=sys.stderr)
            return 2
        execute_discovery_job(db, job)
        db.commit()
        summary = (job.report or {}).get("summary", {})
        print(f"Status: {job.status.value}")
        for key, value in summary.items():
            print(f"  {key}: {value}")
    return 0


def cmd_jobs(_: argparse.Namespace) -> int:
    with SessionLocal() as db:
        jobs = db.scalars(
            select(IngestionJob).order_by(IngestionJob.created_at.desc()).limit(20)
        ).all()
        if not jobs:
            print("No ingestion jobs recorded.")
            return 0
        for job in jobs:
            print(
                f"{job.reference:<28} {job.status.value:<22} "
                f"urls={job.urls_discovered:<5} errors={job.error_count}"
            )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="foundry", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="apply database migrations").set_defaults(func=cmd_init_db)

    admin = sub.add_parser("create-admin", help="create an administrator or reviewer")
    admin.add_argument("--email", required=True)
    admin.add_argument("--password", required=True)
    admin.add_argument("--name", default=None)
    admin.add_argument(
        "--role", default="admin", choices=[r.value for r in UserRole]
    )
    admin.set_defaults(func=cmd_create_admin)

    sub.add_parser(
        "register-tnau", help="register the TNAU Agritech portal (permission: pending)"
    ).set_defaults(func=cmd_register_tnau)

    discover = sub.add_parser("discover", help="run a discovery-only audit")
    discover.add_argument("slug")
    discover.add_argument("--reference", default=None)
    discover.add_argument("--depth", type=int, default=None)
    discover.add_argument("--max-urls", dest="max_urls", type=int, default=None)
    discover.set_defaults(func=cmd_discover)

    permission = sub.add_parser("record-permission", help="record a permission grant")
    permission.add_argument("slug")
    permission.add_argument(
        "--status",
        required=True,
        choices=[s.value for s in PermissionStatus],
    )
    permission.add_argument("--basis", default=None)
    permission.add_argument("--evidence-url", dest="evidence_url", default=None)
    permission.add_argument(
        "--image-permission", dest="image_permission", action="store_true", default=None
    )
    permission.set_defaults(func=cmd_record_permission)

    sub.add_parser("jobs", help="list recent ingestion jobs").set_defaults(func=cmd_jobs)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
