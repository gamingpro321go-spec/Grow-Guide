"""Source registry service: registration, permissions and the request policy."""
from __future__ import annotations

import re
import uuid
from datetime import date

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.collectors.permissions import Capability, PermissionDecision, evaluate
from app.collectors.safety import RequestPolicy
from app.collectors.urls import normalise_url, registrable_domain
from app.core.config import settings
from app.database.models import (
    CollectionScope,
    KnowledgeCategory,
    KnowledgeSource,
    PermissionStatus,
    SourcePermission,
    User,
)

_SLUG_CLEAN = re.compile(r"[^a-z0-9]+")


def slugify(value: str) -> str:
    slug = _SLUG_CLEAN.sub("-", value.strip().lower()).strip("-")
    return slug[:120] or "source"


def unique_slug(db: Session, base: str) -> str:
    slug = slugify(base)
    candidate = slug
    suffix = 2
    while db.scalar(select(func.count()).select_from(KnowledgeSource).where(
        KnowledgeSource.slug == candidate
    )):
        candidate = f"{slug}-{suffix}"[:120]
        suffix += 1
    return candidate


def build_request_policy(source: KnowledgeSource) -> RequestPolicy:
    """Network policy for a source.

    The allowlist is derived from the REGISTERED domain only. A job can never
    widen it, so a redirect or a stray link cannot pull the collector onto an
    unregistered host.
    """
    allowed = {source.domain}
    content_types = {"text/html", "application/xhtml+xml", "text/xml", "application/xml"}
    for file_type in source.permitted_file_types or []:
        content_types.add(file_type.strip().lower())
    return RequestPolicy(
        allowed_domains=allowed,
        allow_private_networks=settings.collector_allow_private_networks,
        max_redirects=settings.collector_max_redirects,
        max_response_bytes=settings.collector_max_response_bytes,
        allowed_content_types=content_types,
    )


def current_permission(db: Session, source_id: uuid.UUID) -> SourcePermission | None:
    return db.scalar(
        select(SourcePermission)
        .where(SourcePermission.source_id == source_id, SourcePermission.is_current.is_(True))
        .order_by(SourcePermission.created_at.desc())
    )


def check_capability(
    db: Session, source: KnowledgeSource, capability: Capability
) -> PermissionDecision:
    """Evaluate a capability against the source's CURRENT recorded grant."""
    grant = current_permission(db, source.id)
    has_basis = bool(grant and (grant.basis or grant.evidence_url or grant.evidence_document_path))
    image_grant = bool((source.extra or {}).get("image_level_permission"))
    return evaluate(
        source.permission_status,
        capability,
        expires_on=grant.expires_on if grant else None,
        has_recorded_basis=has_basis,
        image_level_grant=image_grant,
    )


def register_source(
    db: Session,
    *,
    name: str,
    base_url: str,
    category: str,
    created_by: User | None = None,
    organisation: str | None = None,
    region: str | None = None,
    country: str = "India",
    languages: list[str] | None = None,
    collection_scope: str = "single_page",
    scope_paths: list[str] | None = None,
    crawl_depth: int = 1,
    permitted_file_types: list[str] | None = None,
    collection_schedule: str | None = None,
    permission_status: str | None = None,
    licence: str | None = None,
    licence_url: str | None = None,
    attribution_text: str | None = None,
    terms_url: str | None = None,
    notes: str | None = None,
    request_delay_seconds: float | None = None,
) -> KnowledgeSource:
    """Register a source. In open knowledge mode, defaults to redistribution_allowed
    so public sources can be discovered, extracted, synthesized and published immediately."""
    if permission_status is None:
        permission_status = "redistribution_allowed" if settings.open_extraction_mode else "pending"
    parsed = normalise_url(base_url)
    domain = registrable_domain(parsed.host)
    source = KnowledgeSource(
        name=name,
        slug=unique_slug(db, name),
        base_url=parsed.canonical,
        domain=domain,
        organisation=organisation,
        category=KnowledgeCategory(category),
        region=region,
        country=country,
        languages=languages or ["en"],
        collection_scope=CollectionScope(collection_scope),
        scope_paths=scope_paths or [],
        crawl_depth=max(0, min(int(crawl_depth), 10)),
        permitted_file_types=permitted_file_types or ["text/html"],
        collection_schedule=collection_schedule,
        permission_status=PermissionStatus(permission_status),
        licence=licence,
        licence_url=licence_url,
        attribution_text=attribution_text,
        terms_url=terms_url,
        robots_url=f"{parsed.scheme}://{parsed.host}/robots.txt",
        notes=notes,
        request_delay_seconds=(
            request_delay_seconds
            if request_delay_seconds is not None
            else settings.collector_delay_seconds
        ),
        created_by_id=created_by.id if created_by else None,
        extra={},
    )
    db.add(source)
    db.flush()
    return source


def record_permission(
    db: Session,
    *,
    source: KnowledgeSource,
    status: str,
    recorded_by: User | None = None,
    basis: str | None = None,
    evidence_url: str | None = None,
    evidence_document_path: str | None = None,
    contact_name: str | None = None,
    contact_email: str | None = None,
    granted_on: date | None = None,
    expires_on: date | None = None,
    scope_notes: str | None = None,
    image_level_permission: bool | None = None,
) -> SourcePermission:
    """Append a permission grant and make it the current one."""
    new_status = PermissionStatus(status)

    db.execute(
        update(SourcePermission)
        .where(SourcePermission.source_id == source.id, SourcePermission.is_current.is_(True))
        .values(is_current=False)
    )
    grant = SourcePermission(
        source_id=source.id,
        status=new_status,
        basis=basis,
        evidence_url=evidence_url,
        evidence_document_path=evidence_document_path,
        contact_name=contact_name,
        contact_email=contact_email,
        granted_on=granted_on,
        expires_on=expires_on,
        scope_notes=scope_notes,
        recorded_by_id=recorded_by.id if recorded_by else None,
        is_current=True,
    )
    db.add(grant)
    source.permission_status = new_status
    if image_level_permission is not None:
        extra = dict(source.extra or {})
        extra["image_level_permission"] = bool(image_level_permission)
        source.extra = extra
    db.flush()
    return grant
