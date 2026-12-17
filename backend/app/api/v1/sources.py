"""Data-source registry and permission ledger endpoints."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    CapabilityState,
    IngestionPreviewResponse,
    PermissionCreate,
    PermissionRead,
    RegisterDocumentsRequest,
    RegisterDocumentsResponse,
    SourceCreate,
    SourceDetail,
    SourceRead,
    SourceUpdate,
    UrlIntakeRequest,
    UrlIntakeResponse,
)
from app.auth.dependencies import (
    client_fingerprint,
    require_any_user,
    require_collector,
    require_permission_officer,
)
from app.collectors.permissions import Capability, evaluate, permission_gaps
from app.collectors.urls import InvalidUrlError
from app.database.models import (
    DocumentStatus,
    IngestionJob,
    KnowledgeSource,
    PermissionStatus,
    SourceDocument,
    SourcePage,
    SourcePermission,
    User,
)
from app.database.session import get_db
from app.processing.documents import register_documents_from_pages
from app.services import audit
from app.services.ingestion_preview import build_preview
from app.services.sources import check_capability, record_permission, register_source
from app.services.url_intake import intake_urls, parse_url_text

router = APIRouter(prefix="/sources", tags=["sources"])


def _load_source(db: Session, source_id: uuid.UUID) -> KnowledgeSource:
    source = db.get(KnowledgeSource, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    return source


def _build_detail(db: Session, source: KnowledgeSource) -> SourceDetail:
    capabilities = [
        CapabilityState(
            capability=capability.value,
            allowed=(decision := check_capability(db, source, capability)).allowed,
            reason=decision.reason,
        )
        for capability in Capability
    ]
    history = db.scalars(
        select(SourcePermission)
        .where(SourcePermission.source_id == source.id)
        .order_by(SourcePermission.created_at.desc())
    ).all()
    current = next((p for p in history if p.is_current), None)
    url_count = db.scalar(
        select(func.count()).select_from(SourcePage).where(SourcePage.source_id == source.id)
    ) or 0
    job_count = db.scalar(
        select(func.count()).select_from(IngestionJob).where(IngestionJob.source_id == source.id)
    ) or 0

    detail = SourceDetail.model_validate(source)
    detail.capabilities = capabilities
    detail.permission_gaps = permission_gaps(source.permission_status)
    detail.current_permission = (
        PermissionRead.model_validate(current) if current else None
    )
    detail.permission_history = [PermissionRead.model_validate(p) for p in history]
    detail.discovered_url_count = url_count
    detail.job_count = job_count
    return detail


@router.get("", response_model=list[SourceRead])
def list_sources(
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    permission_status: PermissionStatus | None = Query(default=None),
    search: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[SourceRead]:
    stmt = select(KnowledgeSource).order_by(KnowledgeSource.created_at.desc())
    if permission_status is not None:
        stmt = stmt.where(KnowledgeSource.permission_status == permission_status)
    if search:
        pattern = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            func.lower(KnowledgeSource.name).like(pattern)
            | func.lower(KnowledgeSource.domain).like(pattern)
        )
    sources = db.scalars(stmt.limit(limit).offset(offset)).all()
    return [SourceRead.model_validate(s) for s in sources]


@router.post("", response_model=SourceDetail, status_code=status.HTTP_201_CREATED)
def create_source(
    payload: SourceCreate,
    request: Request,
    db: Session = Depends(get_db),
    # Registering a source is collection work, not administration. A new
    # source always starts with no grant, so this cannot confer any rights.
    current_user: User = Depends(require_collector),
) -> SourceDetail:
    existing = db.scalar(
        select(KnowledgeSource).where(KnowledgeSource.base_url == payload.base_url)
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"That URL is already registered as source {existing.slug!r}",
        )
    try:
        source = register_source(
            db,
            name=payload.name,
            base_url=payload.base_url,
            category=payload.category.value,
            created_by=current_user,
            organisation=payload.organisation,
            region=payload.region,
            country=payload.country,
            languages=payload.languages,
            collection_scope=payload.collection_scope.value,
            scope_paths=payload.scope_paths,
            crawl_depth=payload.crawl_depth,
            permitted_file_types=payload.permitted_file_types,
            collection_schedule=payload.collection_schedule,
            permission_status=payload.permission_status,
            licence=payload.licence,
            licence_url=payload.licence_url,
            attribution_text=payload.attribution_text,
            terms_url=payload.terms_url,
            notes=payload.notes,
            request_delay_seconds=payload.request_delay_seconds,
        )
    except InvalidUrlError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="source.registered",
        actor=audit.user_actor(current_user),
        entity_type="knowledge_source",
        entity_id=source.id,
        summary=f"Registered {source.name} ({source.domain})",
        payload={
            "base_url": source.base_url,
            "scope": source.collection_scope.value,
            "permission_status": source.permission_status.value,
        },
        ip_address=ip,
        user_agent=user_agent,
    )
    return _build_detail(db, source)


@router.get("/{source_id}", response_model=SourceDetail)
def get_source(
    source_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> SourceDetail:
    return _build_detail(db, _load_source(db, source_id))


@router.patch("/{source_id}", response_model=SourceDetail)
def update_source(
    source_id: uuid.UUID,
    payload: SourceUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_collector),
) -> SourceDetail:
    source = _load_source(db, source_id)
    changes = payload.model_dump(exclude_unset=True)
    # permission_status is deliberately not updatable here: it may only move
    # through the permission ledger so a legal basis is always recorded.
    changes.pop("permission_status", None)
    for key, value in changes.items():
        setattr(source, key, value.value if hasattr(value, "value") else value)
    db.flush()

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="source.updated",
        actor=audit.user_actor(current_user),
        entity_type="knowledge_source",
        entity_id=source.id,
        summary=f"Updated {source.name}",
        payload={"fields": sorted(changes)},
        ip_address=ip,
        user_agent=user_agent,
    )
    return _build_detail(db, source)


@router.get("/{source_id}/permissions", response_model=list[PermissionRead])
def list_permissions(
    source_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> list[PermissionRead]:
    _load_source(db, source_id)
    grants = db.scalars(
        select(SourcePermission)
        .where(SourcePermission.source_id == source_id)
        .order_by(SourcePermission.created_at.desc())
    ).all()
    return [PermissionRead.model_validate(g) for g in grants]


@router.post(
    "/{source_id}/permissions",
    response_model=SourceDetail,
    status_code=status.HTTP_201_CREATED,
)
def create_permission(
    source_id: uuid.UUID,
    payload: PermissionCreate,
    request: Request,
    db: Session = Depends(get_db),
    # Deliberately NOT require_collector: whoever wants the data must not be
    # the one recording that it may be taken.
    current_user: User = Depends(require_permission_officer),
) -> SourceDetail:
    """Record a permission grant.

    Grants beyond discovery REQUIRE a recorded legal basis or evidence. This
    is the control that stops a status being flipped in the UI from standing
    in for actual permission from the rights holder.
    """
    source = _load_source(db, source_id)
    elevated = {
        PermissionStatus.EXTRACTION_ALLOWED,
        PermissionStatus.DERIVATIVE_USE_ALLOWED,
        PermissionStatus.REDISTRIBUTION_ALLOWED,
    }
    has_evidence = bool(
        payload.basis or payload.evidence_url or payload.evidence_document_path
    )
    if payload.status in elevated and not has_evidence:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Recording {payload.status.value!r} requires a legal basis: supply "
                "'basis' describing the written permission, licence or statutory "
                "exception, and/or 'evidence_url'/'evidence_document_path'."
            ),
        )

    previous = source.permission_status
    grant = record_permission(
        db,
        source=source,
        status=payload.status.value,
        recorded_by=current_user,
        basis=payload.basis,
        evidence_url=payload.evidence_url,
        evidence_document_path=payload.evidence_document_path,
        contact_name=payload.contact_name,
        contact_email=str(payload.contact_email) if payload.contact_email else None,
        granted_on=payload.granted_on,
        expires_on=payload.expires_on,
        scope_notes=payload.scope_notes,
        image_level_permission=payload.image_level_permission,
    )

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="source.permission_recorded",
        actor=audit.user_actor(current_user),
        entity_type="source_permission",
        entity_id=grant.id,
        summary=(
            f"{source.name}: permission {previous.value} -> {payload.status.value}"
        ),
        payload={
            "source_id": str(source.id),
            "from": previous.value,
            "to": payload.status.value,
            "basis_recorded": has_evidence,
            "expires_on": payload.expires_on.isoformat() if payload.expires_on else None,
        },
        ip_address=ip,
        user_agent=user_agent,
    )
    return _build_detail(db, source)


@router.get("/{source_id}/capabilities", response_model=list[CapabilityState])
def get_capabilities(
    source_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> list[CapabilityState]:
    source = _load_source(db, source_id)
    states = []
    for capability in Capability:
        decision = check_capability(db, source, capability)
        states.append(
            CapabilityState(
                capability=capability.value, allowed=decision.allowed, reason=decision.reason
            )
        )
    return states


@router.get("/permission-model/reference", response_model=dict)
def permission_model_reference(_: User = Depends(require_any_user)) -> dict:
    """Explain the permission ladder to the dashboard, from the single source
    of truth in app.collectors.permissions."""
    from app.collectors.permissions import granted_capabilities

    return {
        "statuses": {
            status_value.value: {
                "grants": sorted(c.value for c in granted_capabilities(status_value)),
                "gaps": permission_gaps(status_value),
            }
            for status_value in PermissionStatus
        },
        "principles": [
            "Public accessibility is not permission to republish.",
            "robots.txt governs crawling, not copyright.",
            "Each permission is distinct; one never implies another.",
            "Image binaries always require a separate image-level grant.",
            "Grants beyond discovery require a recorded legal basis.",
        ],
        "evaluator_note": (
            "Capability decisions are computed by evaluate() and are not stored "
            "as booleans, so changing a status immediately re-derives what is "
            "permitted."
        ),
        "example": evaluate(
            PermissionStatus.DISCOVERY_ALLOWED, Capability.EXTRACT_CONTENT
        ).reason,
    }


@router.get("/section-rules/reference", response_model=dict)
def section_rule_reference(_: User = Depends(require_any_user)) -> dict:
    """The active URL section-classification rule table and its version.

    Served from the single source of truth in app.collectors.sections so the
    dashboard can explain why a URL landed in a given section, and so a stored
    classification can be compared against the rules that produced it.
    """
    from app.collectors.sections import (
        FALLBACK_CATEGORY,
        SECTION_RULE_VERSION,
        rule_table,
    )

    return {
        "version": SECTION_RULE_VERSION,
        "fallback_category": FALLBACK_CATEGORY,
        "rules": rule_table(),
        "matching": [
            "Classification uses the URL path only; it never reads page content.",
            "A rule matches a whole path segment or a whole token of one, never "
            "a bare substring.",
            "The winner is the lowest (segment index, rule priority, rule index), "
            "so the result never depends on crawl or iteration order.",
            "Unmatched paths fall back to the first path segment with category "
            f"{FALLBACK_CATEGORY!r}.",
        ],
    }


@router.post(
    "/{source_id}/urls",
    response_model=UrlIntakeResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_urls(
    source_id: uuid.UUID,
    payload: UrlIntakeRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_collector),
) -> UrlIntakeResponse:
    """Submit URLs for a source, individually or in bulk.

    Accepts a JSON list, newline-separated text, or CSV with a url column.
    Records URL metadata ONLY -- nothing is fetched, so this is safe to run
    against a source that has no permission yet. Each URL comes back with a
    verdict explaining whether it was accepted and, if not, why.
    """
    source = _load_source(db, source_id)

    urls = list(payload.urls or [])
    if payload.text:
        urls.extend(parse_url_text(payload.text))
    if not urls:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Supply at least one URL via 'urls' or 'text'.",
        )

    try:
        result = intake_urls(
            db,
            source=source,
            urls=urls,
            actor=audit.user_actor(current_user),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="source.url_intake",
        actor=audit.user_actor(current_user),
        entity_type="knowledge_source",
        entity_id=source.id,
        summary=(
            f"URL intake for {source.name}: {result.accepted} accepted of "
            f"{result.submitted_count} submitted"
        ),
        payload={"accepted": result.accepted, "submitted": result.submitted_count},
        ip_address=ip,
        user_agent=user_agent,
    )
    return UrlIntakeResponse(**result.as_dict())


@router.get("/{source_id}/preview", response_model=IngestionPreviewResponse)
def ingestion_preview(
    source_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
) -> IngestionPreviewResponse:
    """What would happen if collection were authorised for this source.

    Reports the known URLs, their apparent document types, which are supported,
    which may need OCR, which are duplicates, which failed, which are ready to
    process, and exactly what is blocking the rest. Fetches nothing.
    """
    source = _load_source(db, source_id)
    return IngestionPreviewResponse(**build_preview(db, source=source).as_dict())


@router.post(
    "/{source_id}/documents",
    response_model=RegisterDocumentsResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_documents(
    source_id: uuid.UUID,
    payload: RegisterDocumentsRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_collector),
) -> RegisterDocumentsResponse:
    """Create a document row for every known URL of this source.

    Retrieves nothing. On a source without extraction permission every row is
    created as ``permission_blocked``, which is the honest picture: we know
    what is there and we may not read it.
    """
    source = _load_source(db, source_id)
    before = db.scalar(
        select(func.count())
        .select_from(SourceDocument)
        .where(SourceDocument.source_id == source.id)
    ) or 0

    documents = register_documents_from_pages(
        db,
        source=source,
        limit=payload.limit,
        actor=audit.user_actor(current_user),
    )
    db.flush()
    after = db.scalar(
        select(func.count())
        .select_from(SourceDocument)
        .where(SourceDocument.source_id == source.id)
    ) or 0
    created = after - before
    blocked = sum(
        1 for d in documents if d.status is DocumentStatus.PERMISSION_BLOCKED
    )

    ip, user_agent = client_fingerprint(request)
    audit.record(
        db,
        action="source.documents_registered",
        actor=audit.user_actor(current_user),
        entity_type="knowledge_source",
        entity_id=source.id,
        summary=(
            f"Registered {created} document row(s) for {source.name}; "
            f"{blocked} blocked by permission"
        ),
        payload={"created": created, "blocked": blocked, "limit": payload.limit},
        ip_address=ip,
        user_agent=user_agent,
    )
    return RegisterDocumentsResponse(
        source_id=str(source.id),
        registered=created,
        already_present=len(documents) - created,
        blocked_by_permission=blocked,
        note=(
            "Document rows record that a URL exists. No content was retrieved. "
            "Blocked rows become fetchable once extraction permission with a "
            "legal basis is recorded."
        ),
    )
