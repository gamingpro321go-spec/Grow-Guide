"""Operational CLI.

    python -m app.cli init-db                 # run migrations
    python -m app.cli create-admin ...        # bootstrap an administrator
    python -m app.cli reset-password ...      # set a new password on an account
    python -m app.cli list-users              # list accounts (no credentials shown)
    python -m app.cli register-tnau           # register the TNAU source (pending)
    python -m app.cli discover <source-slug>  # run a discovery-only audit
    python -m app.cli check-cloud             # verify DB + storage + config
    python -m app.cli verify-taxa             # re-check the hardcoded GBIF keys
    python -m app.cli import-species ...      # import species from GBIF (CC0)
    python -m app.cli catalogue               # species catalogue statistics

Audit attribution
-----------------
Commands that change state accept ``--actor-email``. When it names an existing
account the audit row is attributed to that user; without it the row is
attributed to an explicit ``cli:<command>`` actor. A human identity is never
invented for a command nobody signed in for.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import select

from app.auth.security import WeakPasswordError, hash_password
from app.core.config import REPO_ROOT, settings
from app.database.models import (
    AuditLog,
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


def _resolve_actor(
    db, command: str, email: str | None
) -> tuple[audit.Actor | None, str | None]:
    """Return ``(actor, error)`` for a CLI command.

    ``--actor-email`` must name an EXISTING account; an unknown address is an
    error rather than a silently invented identity. Without the flag the action
    is attributed to an explicit ``cli:<command>`` actor.
    """
    if not email:
        return audit.cli_actor(command), None
    normalised = email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalised))
    if user is None:
        return None, f"No user with email {normalised!r}; cannot attribute this action."
    return audit.user_actor(user), None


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
        # The operator at the terminal is the actor, not the account that was
        # just created: attributing this row to the new user would say it
        # created itself.
        audit.record(
            db,
            action="user.created",
            actor=audit.cli_actor("create-admin"),
            entity_type="user",
            entity_id=user.id,
            summary=f"Bootstrap {user.role.value} account created via CLI",
            payload={"email": user.email, "role": user.role.value},
        )
        db.commit()
        print(f"Created {user.role.value}: {user.email}")
    return 0


def cmd_reset_password(args: argparse.Namespace) -> int:
    """Set a new password on an EXISTING account.

    Deliberately distinct from ``create-admin``, which refuses to touch an
    account that already exists. This command is the supported way to recover
    a locked-out administrator without deleting and recreating the account,
    which would lose its id and therefore orphan every audit row that points
    at it.

    Only ``hashed_password`` is written. The role, name, active flag,
    qualification, last-login timestamp, id and creation time are all left
    exactly as they were.

    The plaintext is passed to the project's existing
    :func:`app.auth.security.hash_password` (bcrypt, cost 12, with the same
    strength rules the API enforces) and is never stored, printed or audited.
    """
    email = args.email.strip().lower()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            # A clear, actionable failure. The message names the address that
            # was looked up so a typo is obvious, and says nothing about
            # whether any other account exists.
            print(
                f"No account with email {email!r}. "
                "Use 'create-admin' to create one, or 'list-users' to see "
                "which accounts exist.",
                file=sys.stderr,
            )
            return 1

        actor, error = _resolve_actor(db, "reset-password", args.actor_email)
        if error:
            print(error, file=sys.stderr)
            return 1

        try:
            hashed = hash_password(args.password)
        except WeakPasswordError as exc:
            # The rule that was broken is reported; the password is not.
            print(f"Rejected: {exc}", file=sys.stderr)
            return 1

        # Snapshot the fields that must survive, so the audit entry can state
        # that they were preserved rather than merely imply it.
        preserved = {
            "role": user.role.value,
            "is_active": user.is_active,
            "full_name": user.full_name,
            "qualification": user.qualification,
        }

        # The ONLY mutation. Everything else on the row is untouched.
        user.hashed_password = hashed
        db.flush()

        audit.record(
            db,
            action="user.password_reset",
            actor=actor,
            entity_type="user",
            entity_id=user.id,
            summary=f"Password reset for {user.email} via CLI",
            # Neither the password nor its hash is recorded: an audit trail
            # proves WHO changed WHAT and WHEN, and a stored hash would be a
            # credential sitting in an append-only table forever.
            payload={"email": user.email, "preserved": preserved},
        )
        db.commit()

        # Output names the account, never the credential.
        print(f"Password updated for {user.email} ({user.role.value}).")
        print("Role, name, status and account history are unchanged.")
        print(
            "Existing sessions are not revoked: tokens issued before this "
            "reset remain valid until they expire."
        )
    return 0


def cmd_list_users(_: argparse.Namespace) -> int:
    """List accounts so an operator can confirm an address before resetting.

    Shows no credential material of any kind.
    """
    with SessionLocal() as db:
        users = db.scalars(select(User).order_by(User.email)).all()
        if not users:
            print("No accounts exist. Create one with 'create-admin'.")
            return 0
        print(f"{'EMAIL':<36} {'ROLE':<26} {'ACTIVE':<7} LAST LOGIN")
        for user in users:
            last = (
                f"{user.last_login_at:%Y-%m-%d %H:%M:%S}"
                if user.last_login_at
                else "never"
            )
            print(
                f"{user.email:<36} {user.role.value:<26} "
                f"{user.is_active!s:<7} {last}"
            )
    return 0


def cmd_register_tnau(args: argparse.Namespace) -> int:
    from connectors.tnau import TEMPLATE

    payload = TEMPLATE.as_registration_payload()
    with SessionLocal() as db:
        actor, error = _resolve_actor(db, "register-tnau", getattr(args, "actor_email", None))
        if error:
            print(error, file=sys.stderr)
            return 1
        existing = db.scalar(
            select(KnowledgeSource).where(KnowledgeSource.base_url == payload["base_url"])
        )
        if existing is not None:
            print(f"Already registered as {existing.slug} (id={existing.id}).")
            return 0
        source = register_source(db, created_by=actor.user, **payload)
        audit.record(
            db,
            action="source.registered",
            actor=actor,
            entity_type="knowledge_source",
            entity_id=source.id,
            summary=f"Registered {source.name} via CLI (permission: pending)",
            payload={"slug": source.slug, "base_url": source.base_url},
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
        actor, error = _resolve_actor(db, "record-permission", args.actor_email)
        if error:
            print(error, file=sys.stderr)
            return 1
        previous = source.permission_status.value
        grant = record_permission(
            db,
            source=source,
            status=args.status,
            recorded_by=actor.user,
            basis=args.basis,
            evidence_url=args.evidence_url,
            image_level_permission=args.image_permission,
        )
        # The evidence is copied into the audit payload as well as onto the
        # grant, so the trail still shows WHY a status changed even after the
        # grant row is superseded by a later one.
        audit.record(
            db,
            action="source.permission_recorded",
            actor=actor,
            entity_type="source_permission",
            entity_id=grant.id,
            summary=f"{source.name}: permission {previous} -> {args.status} (via CLI)",
            payload={
                "from": previous,
                "to": args.status,
                "basis": args.basis,
                "evidence_url": args.evidence_url,
                "image_level_permission": args.image_permission,
                "source_id": str(source.id),
            },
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
        actor, error = _resolve_actor(db, "discover", args.actor_email)
        if error:
            print(error, file=sys.stderr)
            return 1
        job = create_discovery_job(
            db,
            source=source,
            triggered_by=actor.user,
            reference=args.reference,
            max_depth=args.depth,
            max_urls=args.max_urls,
        )
        # Requested and completed are separate events: a job that is asked for
        # and then blocked or failed still leaves a record that someone asked.
        audit.record(
            db,
            action="discovery.requested",
            actor=actor,
            entity_type="ingestion_job",
            entity_id=job.id,
            summary=f"Discovery audit {job.reference} requested for {source.name} via CLI",
            payload={
                "scope": str(getattr(job.scope, "value", job.scope)),
                "max_depth": job.max_depth,
                "max_urls": job.max_urls,
                "status": job.status.value,
            },
        )
        db.commit()
        print(f"Job {job.reference} created with status {job.status.value}.")
        if job.status.value == "blocked_by_permission":
            print(f"BLOCKED: {job.failure_reason}", file=sys.stderr)
            return 2
        execute_discovery_job(db, job, actor=actor)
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


def cmd_check_cloud(_: argparse.Namespace) -> int:
    """Verify database and storage connectivity and the configuration.

    Exits non-zero when something is wrong, so it can gate a deployment. No
    secret is printed: a credential is shown only as configured yes/no.
    """
    from app.services.health import configuration_report, database_health, storage_health

    config = configuration_report()
    print(f"Environment      : {config['environment']}")
    print(f"Storage backend  : {config['storage_backend']}")
    print()

    print("Configuration")
    for entry in config["variables"]:
        mark = "set" if entry["configured"] else ("MISSING" if entry["required"] else "unset")
        shown = f"  ({entry['value']})" if entry["value"] else ""
        requirement = "required" if entry["required"] else "optional"
        print(f"  {entry['name']:<24} {mark:<8} {requirement}{shown}")
    for warning in config["warnings"]:
        print(f"  WARNING: {warning}")
    print()

    with SessionLocal() as db:
        database = database_health(db)
    print(f"Database         : {'OK' if database.ok else 'FAILED'} -- {database.detail}")
    for key, value in database.info.items():
        print(f"  {key}: {value}")
    print()

    storage = storage_health()
    print(f"Storage          : {'OK' if storage.ok else 'FAILED'} -- {storage.detail}")
    for name, info in (storage.info.get("buckets") or {}).items():
        state = "exists" if info.get("exists") else "MISSING"
        visibility = "PUBLIC" if info.get("public") else "private"
        print(f"  {name:<22} {state:<8} {visibility}")
        if info.get("error"):
            print(f"      {info['error']}")

    ok = database.ok and storage.ok and config["ok"]
    print()
    print("RESULT: " + ("all checks passed" if ok else "one or more checks FAILED"))
    return 0 if ok else 1


def cmd_audit_log(args: argparse.Namespace) -> int:
    """Print recent audit rows with their resolved actor."""
    with SessionLocal() as db:
        rows = db.scalars(
            select(AuditLog).order_by(AuditLog.created_at.desc()).limit(args.limit)
        ).all()
        if not rows:
            print("No audit entries recorded.")
            return 0
        for row in rows:
            print(
                f"{row.created_at:%Y-%m-%d %H:%M:%S}  {row.action:<30} "
                f"{row.actor_type:<7} {audit.actor_display(row):<34} {row.outcome}"
            )
    return 0


def cmd_verify_taxa(args: argparse.Namespace) -> int:
    """Re-check every hardcoded GBIF family key against the live API.

    ``AGRICULTURAL_TAXA`` maps a family name to a numeric GBIF key. A wrong key
    does not fail loudly -- it silently imports the wrong organisms, and five of
    these were wrong when first written (7652 is Chthoniidae, a pseudoscorpion
    family, not Zingiberaceae). This command is the guard: it asks GBIF what each
    key actually is and reports every mismatch.

    Read-only. It writes nothing to the database.
    """
    from app.taxonomy.gbif import AGRICULTURAL_TAXA, GbifClient

    names = sorted(AGRICULTURAL_TAXA) if not args.family else [args.family]
    mismatches: list[str] = []
    unreachable: list[str] = []

    with GbifClient() as client:
        for name in names:
            declared = AGRICULTURAL_TAXA.get(name)
            if declared is None:
                print(f"  {name:<22} NOT DECLARED")
                mismatches.append(name)
                continue
            try:
                taxon = client.match_name(name)
            except Exception as error:  # reported, never swallowed
                print(f"  {name:<22} {declared:<9} UNREACHABLE ({error})")
                unreachable.append(name)
                continue

            if taxon is None:
                print(f"  {name:<22} {declared:<9} MISMATCH -- GBIF knows no such name")
                mismatches.append(name)
                continue

            rank = (taxon.rank or "").upper()
            if taxon.key == declared and rank == "FAMILY":
                print(f"  {name:<22} {declared:<9} ok")
            else:
                print(
                    f"  {name:<22} {declared:<9} MISMATCH -- GBIF resolves "
                    f"{name!r} to key {taxon.key} "
                    f"({taxon.scientific_name}, rank {rank or 'unknown'})"
                )
                mismatches.append(name)

    print()
    print(
        f"Checked {len(names)} families: {len(mismatches)} mismatched, "
        f"{len(unreachable)} unreachable"
    )
    if mismatches:
        print("Fix app/taxonomy/gbif.py before importing; a wrong key imports the wrong organisms.")
    # Unreachable is not a failure of the data -- the network may simply be down.
    return 1 if mismatches else 0


def cmd_import_species(args: argparse.Namespace) -> int:
    """Import accepted species from the GBIF Backbone Taxonomy (CC0 1.0).

    Nomenclature only. Every record is stored as machine-extracted, never as
    verified, because GBIF settles what an organism is called and nothing about
    the agricultural guidance attached to it.
    """
    from app.taxonomy.importer import import_species

    last: dict[str, int] = {}

    def progress(family: str, done: int, total: int) -> None:
        # One line per thousand; a per-record meter buries the real output.
        if done - last.get(family, 0) >= 1000 or done == total:
            last[family] = done
            print(f"   {family:<20}{done:>7,} / {total:,}", flush=True)

    with SessionLocal() as db:
        actor, error = _resolve_actor(db, "import-species", args.actor_email)
        if error:
            print(error, file=sys.stderr)
            return 1
        result = import_species(
            db,
            families=args.families or None,
            groups=args.groups or None,
            max_species=args.max_species,
            per_family_limit=args.per_family_limit,
            vernacular_limit=args.vernacular_limit,
            include_synonyms=args.include_synonyms,
            actor=actor,
            progress=progress,
        )
        db.commit()

    print()
    for label, value in result.as_dict().items():
        print(f"  {label:<20} {value}")
    # Partial success is still a failure to report: a run that silently dropped
    # records must not look identical to a clean one.
    return 0 if not result.counters.errors else 1


def cmd_catalogue(_: argparse.Namespace) -> int:
    """Print real species catalogue counts. Never estimates."""
    from app.taxonomy.importer import catalogue_statistics

    with SessionLocal() as db:
        stats = catalogue_statistics(db)

    def show(value, indent: int = 2) -> None:
        pad = " " * indent
        if isinstance(value, dict):
            for key, item in value.items():
                if isinstance(item, dict):
                    print(f"{pad}{key}:")
                    show(item, indent + 2)
                else:
                    print(f"{pad}{key:<24} {item}")
        else:
            print(f"{pad}{value}")

    show(stats)
    return 0



def cmd_backup(args: argparse.Namespace) -> int:
    """Write a restorable logical dump of the configured database."""
    from app.services.backup import create_dump

    destination = Path(args.destination)
    manifest = create_dump(engine, destination, compress=not args.no_compress)
    print(f"Dump written to {destination}")
    print(f"  revision : {manifest.alembic_revision}")
    print(f"  dialect  : {manifest.dialect} {manifest.server_version or ''}".rstrip())
    print(f"  tables   : {len(manifest.tables)}")
    print(f"  rows     : {manifest.total_rows}")
    for note in manifest.notes:
        print(f"  note     : {note}")
    return 0


def cmd_verify_backup(args: argparse.Namespace) -> int:
    """Check a dump's integrity against the live database."""
    from app.services.backup import verify_dump

    report = verify_dump(engine, Path(args.source))
    print(f"Dump            : {report['source']}")
    print(f"Dump revision   : {report['manifest_revision']}")
    print(f"DB revision     : {report['database_revision']}")
    print(f"Revision match  : {report['revision_matches']}")
    print(f"Tables checked  : {report['tables_checked']}")
    print(f"Rows in dump    : {report['total_rows_in_dump']}")
    for problem in report["problems"]:
        print(f"  - {problem}")
    print(f"RESULT: {'verified' if report['ok'] else 'FAILED'}")
    return 0 if report["ok"] else 1


def cmd_restore(args: argparse.Namespace) -> int:
    """Load a dump into an empty, already-migrated database."""
    from app.services.backup import restore_dump

    if not args.i_understand_this_overwrites:
        print(
            "Refusing to restore without --i-understand-this-overwrites. The target "
            "must be an empty database already migrated to the dump's revision.",
            file=sys.stderr,
        )
        return 1
    try:
        report = restore_dump(
            engine, Path(args.source), force_revision_mismatch=args.force_revision_mismatch
        )
    except ValueError as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 1
    print(f"Restored {report['total_rows']} row(s) across {len(report['restored'])} table(s)")
    for problem in report["problems"]:
        print(f"  - {problem}")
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

    # Attribution flag shared by every state-changing command.
    def _add_actor_flag(subparser: argparse.ArgumentParser) -> None:
        subparser.add_argument(
            "--actor-email",
            dest="actor_email",
            default=None,
            help=(
                "attribute the audit entry to this existing account; "
                "omit to attribute it to an explicit cli: actor"
            ),
        )

    reset = sub.add_parser(
        "reset-password",
        help="set a new password on an existing account",
        description=(
            "Update only the password hash of an existing account. The role, "
            "name, active flag and account history are preserved. The password "
            "is never stored, printed or written to the audit trail."
        ),
    )
    reset.add_argument("--email", required=True)
    reset.add_argument(
        "--password",
        required=True,
        help=(
            "new password; must satisfy the same strength rules as the API "
            "(12+ characters, at least three of lower/upper/digit/symbol)"
        ),
    )
    _add_actor_flag(reset)
    reset.set_defaults(func=cmd_reset_password)

    sub.add_parser(
        "list-users", help="list accounts (no credential material is shown)"
    ).set_defaults(func=cmd_list_users)

    register = sub.add_parser(
        "register-tnau", help="register the TNAU Agritech portal (permission: pending)"
    )
    _add_actor_flag(register)
    register.set_defaults(func=cmd_register_tnau)

    discover = sub.add_parser("discover", help="run a discovery-only audit")
    discover.add_argument("slug")
    discover.add_argument("--reference", default=None)
    discover.add_argument("--depth", type=int, default=None)
    discover.add_argument("--max-urls", dest="max_urls", type=int, default=None)
    _add_actor_flag(discover)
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
    _add_actor_flag(permission)
    permission.set_defaults(func=cmd_record_permission)

    backup = sub.add_parser("backup", help="write a restorable logical database dump")
    backup.add_argument("destination")
    backup.add_argument("--no-compress", action="store_true")
    backup.set_defaults(func=cmd_backup)

    verify = sub.add_parser("verify-backup", help="check a dump against the database")
    verify.add_argument("source")
    verify.set_defaults(func=cmd_verify_backup)

    restore = sub.add_parser("restore", help="load a dump into an empty migrated database")
    restore.add_argument("source")
    restore.add_argument(
        "--i-understand-this-overwrites",
        dest="i_understand_this_overwrites",
        action="store_true",
    )
    restore.add_argument(
        "--force-revision-mismatch", dest="force_revision_mismatch", action="store_true"
    )
    restore.set_defaults(func=cmd_restore)

    sub.add_parser("jobs", help="list recent ingestion jobs").set_defaults(func=cmd_jobs)

    sub.add_parser(
        "check-cloud",
        help="verify database and storage connectivity plus configuration",
    ).set_defaults(func=cmd_check_cloud)

    audit_log = sub.add_parser("audit-log", help="show the most recent audit entries")
    audit_log.add_argument("--limit", type=int, default=20)
    audit_log.set_defaults(func=cmd_audit_log)

    verify = sub.add_parser(
        "verify-taxa",
        help="re-check the hardcoded GBIF family keys against the live API",
        description=(
            "A wrong family key imports the wrong organisms silently. This "
            "command asks GBIF what each declared key actually is. Read-only."
        ),
    )
    verify.add_argument(
        "--family", default=None, help="check one family instead of all of them"
    )
    verify.set_defaults(func=cmd_verify_taxa)

    importer = sub.add_parser(
        "import-species",
        help="import accepted species from the GBIF Backbone Taxonomy (CC0 1.0)",
        description=(
            "Imports nomenclature only, recorded as machine-extracted. Run "
            "verify-taxa first if the family keys have been edited."
        ),
    )
    importer.add_argument(
        "--family",
        dest="families",
        action="append",
        default=[],
        help="family name; repeatable",
    )
    importer.add_argument(
        "--group",
        dest="groups",
        action="append",
        default=[],
        help="named group of families; repeatable",
    )
    importer.add_argument(
        "--max-species", dest="max_species", type=int, default=None
    )
    importer.add_argument(
        "--per-family-limit", dest="per_family_limit", type=int, default=None
    )
    importer.add_argument(
        "--vernacular-limit", dest="vernacular_limit", type=int, default=200,
        help="fetch vernacular names for the first N species of each family",
    )
    importer.add_argument(
        "--include-synonyms", dest="include_synonyms", action="store_true"
    )
    _add_actor_flag(importer)
    importer.set_defaults(func=cmd_import_species)

    sub.add_parser(
        "catalogue", help="print real species catalogue counts"
    ).set_defaults(func=cmd_catalogue)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
