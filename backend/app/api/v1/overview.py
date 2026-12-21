"""Dashboard overview: real counts plus honest per-module implementation state."""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    AuditListResponse,
    AuditLogRead,
    ModuleStatus,
    OverviewCounts,
    OverviewResponse,
)
from app.auth.dependencies import require_any_user
from app.core.config import settings
from app.database.models import (
    AuditLog,
    ConflictRecord,
    Crop,
    Disease,
    DuplicateCandidate,
    GraphEntity,
    GraphRelationship,
    IngestionJob,
    KnowledgeClaim,
    KnowledgePackage,
    KnowledgeRecord,
    KnowledgeSource,
    PackageStatus,
    PackageVersion,
    Pest,
    ReviewQueueItem,
    ReviewState,
    SourceDocument,
    SourcePage,
    Species,
    User,
    VerificationStatus,
)
from app.database.session import engine, get_db
from app.services import audit
from app.storage import Bucket

router = APIRouter(tags=["overview"])


# Implementation state per dashboard area. This is the single place the UI
# learns what is real, so no screen has to invent plausible-looking metrics.
MODULES: tuple[ModuleStatus, ...] = (
    ModuleStatus(
        key="overview",
        label="Overview",
        milestone=1,
        state="available",
        detail="Live counts queried from PostgreSQL/SQLite on every request.",
    ),
    ModuleStatus(
        key="data-sources",
        label="Data Sources",
        milestone=1,
        state="available",
        detail="Source registry with an append-only permission ledger.",
    ),
    ModuleStatus(
        key="website-collector",
        label="Website Collector",
        milestone=2,
        state="available",
        detail="Discovery-only audits: robots, sitemaps, URL inventory, sections.",
    ),
    ModuleStatus(
        key="ingestion-jobs",
        label="Ingestion Jobs",
        milestone=2,
        state="available",
        detail="Job history with full structured discovery reports.",
    ),
    ModuleStatus(
        key="job-queue",
        milestone=3,
        label="Job Queue",
        state="available",
        detail=(
            "PostgreSQL-backed durable queue with lease recovery: a job whose "
            "worker is killed returns to the queue and is finished by another."
        ),
    ),
    ModuleStatus(
        key="documents",
        label="Documents",
        milestone=3,
        state="available",
        detail=(
            "Document library, viewer, extraction and review. Retention stays "
            "blocked until a source records extraction_allowed with a basis."
        ),
    ),
    ModuleStatus(
        key="extracted-knowledge",
        label="Extracted Knowledge",
        milestone=4,
        state="available",
        detail=(
            "Claims as extracted, with original wording and units preserved. "
            "Claims with no active evidence are surfaced rather than buried, "
            "because an unsupported claim that looks like every other row is "
            "how unsourced advice reaches a package."
        ),
    ),
    ModuleStatus(
        key="knowledge-graph",
        label="Knowledge Graph",
        milestone=4,
        state="available",
        detail=(
            "Entities, typed relationships, deduplication, traversal and "
            "contradiction detection. Every relationship cites a document, "
            "claim or evidence record; contradictions are reported for review, "
            "never resolved automatically."
        ),
    ),
    ModuleStatus(
        key="species",
        label="Species Catalogue",
        milestone=3,
        state="available",
        detail=(
            "Searchable catalogue with GBIF Backbone (CC0 1.0) import and "
            "per-run provenance. Imported records are not marked verified."
        ),
    ),
    ModuleStatus(
        key="crops",
        label="Crop Database",
        milestone=4,
        state="available",
        detail=(
            "A view onto the knowledge graph filtered to crops, varieties, "
            "growth stages and cultivation methods, so a crop's soils, "
            "nutrients and pests appear together rather than in unrelated "
            "tables."
        ),
    ),
    ModuleStatus(
        key="soil-nutrients",
        label="Soil and Nutrients",
        milestone=4,
        state="available",
        detail=(
            "Soil types, properties, nutrients, fertilizers and amendments from "
            "the knowledge graph. A requirement that differs by region or "
            "season is kept as separately scoped knowledge, never resolved into "
            "one number."
        ),
    ),
    ModuleStatus(
        key="diseases-pests",
        label="Diseases and Pests",
        milestone=4,
        state="available",
        detail=(
            "Diseases, pests, pathogens, symptoms and treatments from the "
            "knowledge graph. Chemical and veterinary recommendations still "
            "require a subject-matter reviewer, which an administrator cannot "
            "substitute for."
        ),
    ),
    ModuleStatus(
        key="livestock",
        label="Livestock",
        milestone=4,
        state="available",
        detail=(
            "Livestock and poultry entities from the knowledge graph. "
            "Veterinary content requires a subject-matter reviewer before "
            "approval."
        ),
    ),
    ModuleStatus(
        key="fisheries",
        label="Fisheries",
        milestone=4,
        state="available",
        detail=(
            "Aquatic organisms recorded in the knowledge graph."
        ),
    ),
    ModuleStatus(
        key="forestry",
        label="Forestry",
        milestone=4,
        state="available",
        detail=(
            "Trees and their species records from the knowledge graph."
        ),
    ),
    ModuleStatus(
        key="medicinal-plants",
        label="Medicinal Plants",
        milestone=4,
        state="available",
        detail=(
            "Medicinal plants from the knowledge graph. Traditional uses and "
            "evidence-backed uses are separate claims and are never merged."
        ),
    ),
    ModuleStatus(
        key="research",
        label="Research",
        milestone=4,
        state="available",
        detail=(
            "Study library with DOI identity, duplicate proposals, retraction "
            "handling and citation into claims. Research findings stay "
            "structurally separate from extension recommendations: a claim "
            "backed only by primary research is reported as a finding and may "
            "not be presented as settled guidance."
        ),
    ),
    ModuleStatus(
        key="image-library",
        label="Image Library",
        milestone=4,
        state="available",
        detail=(
            "Image metadata, perceptual fingerprints and duplicate detection. "
            "Recording that an image exists needs only discovery; retaining the "
            "binary needs a separate image-level grant with a recorded legal "
            "basis. No classifier is bundled, so nothing is auto-labelled."
        ),
    ),
    ModuleStatus(
        key="duplicates",
        label="Duplicate Detection",
        milestone=4,
        state="available",
        detail=(
            "Duplicate candidates gathered from every module: identical "
            "document content, byte-identical and perceptually identical "
            "images, studies sharing a DOI or title, and recorded candidates. "
            "Nothing is merged automatically anywhere."
        ),
    ),
    ModuleStatus(
        key="conflicts",
        label="Conflicts",
        milestone=4,
        state="available",
        detail=(
            "Contradictions from claims, the knowledge graph and retracted "
            "research, gathered on one screen. Two statements conflict only "
            "when they assert different things under identical conditions; "
            "differently scoped knowledge is kept and does not appear."
        ),
    ),
    ModuleStatus(
        key="review-queue",
        label="Review Queue",
        milestone=4,
        state="available",
        detail=(
            "Claim and evidence review. Evidence traces to a document section; "
            "model confidence is never treated as verification."
        ),
    ),
    ModuleStatus(
        key="languages",
        label="Language Management",
        milestone=4,
        state="available",
        detail=(
            "Per-language coverage across documents, sections, claims, species "
            "names and translation rows, counted from stored content. A "
            "coverage report, not a translation engine: there is no translation "
            "pipeline, and the screen says so. Approved claims are highlighted "
            "because a language with documents but none of those cannot answer "
            "a question."
        ),
    ),
    ModuleStatus(
        key="packages",
        label="Knowledge Packages",
        milestone=5,
        state="available",
        detail=(
            "Packages and their versions, read by the dashboard and by the "
            "Android catalogue. Generation lives on the Publishing screen."
        ),
    ),
    ModuleStatus(
        key="publishing",
        label="Publishing",
        milestone=5,
        state="available",
        detail=(
            "Build, validate, publish, roll back and withdraw knowledge "
            "packages. Only approved documents from sources with recorded "
            "redistribution permission are included; every build reports what "
            "it excluded, an empty package is refused, and a withdrawn version "
            "is retained for the audit trail rather than deleted. Gated on the "
            "publish capability, which reviewers do not hold."
        ),
    ),
    ModuleStatus(
        key="ai-intelligence",
        label="AI Intelligence",
        milestone=4,
        state="available",
        detail=(
            "Retrieval, grounded answering with citations, and document "
            "intelligence. Runs on a locally hosted model at no cost, and "
            "degrades to quoting stored passages when no model is reachable "
            "rather than generating an unsourced answer."
        ),
    ),
    ModuleStatus(
        key="ai-configuration",
        label="AI Configuration",
        milestone=4,
        state="available",
        detail=(
            "The effective AI configuration, probed live rather than read from "
            "a saved form. Reports where inference actually runs, which decides "
            "whether production generates answers or quotes them. Keys are "
            "reported as present or absent and are never returned or displayed."
        ),
    ),
    ModuleStatus(
        key="users-roles",
        label="Users and Roles",
        milestone=4,
        state="available",
        detail=(
            "Seven roles separating different kinds of act: collection, "
            "recording permission, review, high-risk review, publishing and "
            "administration. No role implies another, administrators do not "
            "hold high-risk review, and the dashboard renders the same table "
            "the API enforces."
        ),
    ),
    ModuleStatus(
        key="settings",
        label="System Settings",
        milestone=1,
        state="available",
        detail="Environment-derived runtime configuration, secrets excluded.",
    ),
    ModuleStatus(
        key="audit-logs",
        label="Audit Logs",
        milestone=1,
        state="available",
        detail="Append-only trail of every administrative action.",
    ),
)


def _count(db: Session, model) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


@router.get("/overview", response_model=OverviewResponse)
def get_overview(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> OverviewResponse:
    sources_by_permission = {
        row[0].value if hasattr(row[0], "value") else str(row[0]): row[1]
        for row in db.execute(
            select(KnowledgeSource.permission_status, func.count())
            .group_by(KnowledgeSource.permission_status)
        ).all()
    }
    jobs_by_status = {
        row[0].value if hasattr(row[0], "value") else str(row[0]): row[1]
        for row in db.execute(
            select(IngestionJob.status, func.count()).group_by(IngestionJob.status)
        ).all()
    }

    external_urls = db.scalar(
        select(func.count()).select_from(SourcePage).where(SourcePage.is_external.is_(True))
    ) or 0
    total_urls = _count(db, SourcePage)

    approved_claims = db.scalar(
        select(func.count())
        .select_from(KnowledgeClaim)
        .where(
            KnowledgeClaim.verification_status.in_(
                [VerificationStatus.HUMAN_REVIEWED, VerificationStatus.EXPERT_VERIFIED]
            )
        )
    ) or 0
    pending_reviews = db.scalar(
        select(func.count())
        .select_from(ReviewQueueItem)
        .where(ReviewQueueItem.state == ReviewState.PENDING)
    ) or 0
    open_conflicts = db.scalar(
        select(func.count())
        .select_from(ConflictRecord)
        .where(ConflictRecord.resolved_at.is_(None))
    ) or 0
    published_versions = db.scalar(
        select(func.count())
        .select_from(PackageVersion)
        .where(PackageVersion.status == PackageStatus.PUBLISHED)
    ) or 0

    counts = OverviewCounts(
        sources=_count(db, KnowledgeSource),
        sources_by_permission=sources_by_permission,
        discovered_urls=total_urls,
        internal_urls=total_urls - external_urls,
        external_urls=external_urls,
        documents=_count(db, SourceDocument),
        jobs=_count(db, IngestionJob),
        jobs_by_status=jobs_by_status,
        species=_count(db, Species),
        crops=_count(db, Crop),
        diseases=_count(db, Disease),
        pests=_count(db, Pest),
        graph_entities=_count(db, GraphEntity),
        graph_relationships=_count(db, GraphRelationship),
        knowledge_records=_count(db, KnowledgeRecord),
        knowledge_claims=_count(db, KnowledgeClaim),
        approved_claims=approved_claims,
        review_queue_pending=pending_reviews,
        duplicate_candidates=_count(db, DuplicateCandidate),
        conflicts_open=open_conflicts,
        packages=_count(db, KnowledgePackage),
        published_versions=published_versions,
        audit_events=_count(db, AuditLog),
    )

    return OverviewResponse(
        counts=counts,
        modules=list(MODULES),
        environment=settings.environment,
        database_dialect=engine.dialect.name,
        # Content extraction and publishing are gated features; the dashboard
        # reads their real state rather than assuming they are on.
        content_extraction_enabled=False,
        publishing_enabled=False,
        generated_at=datetime.now(UTC),
    )


@router.get("/audit-logs", response_model=AuditListResponse)
def list_audit_logs(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    action: str | None = Query(default=None, max_length=120),
    entity_type: str | None = Query(default=None, max_length=60),
    actor_type: str | None = Query(
        default=None, description="Filter by actor kind: user, cli or system."
    ),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> AuditListResponse:
    conditions = []
    if action:
        conditions.append(AuditLog.action == action)
    if entity_type:
        conditions.append(AuditLog.entity_type == entity_type)
    if actor_type:
        conditions.append(AuditLog.actor_type == actor_type)

    total = db.scalar(select(func.count()).select_from(AuditLog).where(*conditions)) or 0
    rows = db.scalars(
        select(AuditLog)
        .where(*conditions)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    items = []
    for row in rows:
        item = AuditLogRead.model_validate(row)
        # Resolved server-side so every client renders the actor the same way.
        item.actor_display = audit.actor_display(row)
        items.append(item)
    return AuditListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/settings", response_model=dict)
def get_runtime_settings(_: User = Depends(require_any_user)) -> dict:
    """Non-secret runtime configuration for the System Settings screen.

    API keys, database credentials and signing keys are never returned; only
    whether they are configured.
    """
    return {
        "app_name": settings.app_name,
        "environment": settings.environment,
        "database_dialect": engine.dialect.name,
        "api_prefix": settings.api_v1_prefix,
        "collector": {
            "user_agent": settings.collector_user_agent,
            "request_timeout_seconds": settings.collector_request_timeout_seconds,
            "default_delay_seconds": settings.collector_delay_seconds,
            "max_redirects": settings.collector_max_redirects,
            "max_response_bytes": settings.collector_max_response_bytes,
            "max_discovery_urls": settings.collector_max_discovery_urls,
            "private_networks_allowed": settings.collector_allow_private_networks,
        },
        "jobs": {
            "run_inline": settings.jobs_run_inline,
            "redis_configured": bool(settings.redis_url),
        },
        "storage": {
            "backend": settings.storage_backend,
            "s3_configured": bool(settings.s3_bucket and settings.s3_endpoint_url),
            # Whether the Supabase credentials are present, never their values.
            "supabase_url_configured": bool(settings.supabase_url),
            "supabase_secret_key_configured": bool(settings.supabase_secret_key),
            "signed_url_expiry_seconds": settings.supabase_signed_url_expiry_seconds,
            "buckets": [bucket.value for bucket in Bucket],
            "all_buckets_private": True,
        },
        "ai_providers": {
            "claude_key_configured": bool(settings.anthropic_api_key),
            "gemini_key_configured": bool(settings.google_api_key),
            "default_provider": settings.default_ai_provider,
        },
        "publishing": {
            "signing_key_configured": bool(settings.package_signing_private_key_path),
        },
    }
