"""Fetch a permitted document, store the original, extract it.

This closes the source-to-document path. Everything upstream (discovery) records
only URLs; everything downstream (classification, claims, packages) needs
content. This module is the single place content enters the system, and it is
therefore the single place the permission gate must hold.

Order of operations, and why
----------------------------
1. **Permission first, before any network call.** A refused document never has
   a request issued for it. Checking after fetching would already have copied
   the bytes onto our infrastructure.
2. **Fetch through** :class:`~app.collectors.http_client.SafeHttpClient`. It is
   the only outbound HTTP path in the platform: SSRF guard, per-source domain
   allowlist, per-hop redirect revalidation, size cap and politeness delay.
3. **Validate what came back** -- status, declared content type against the
   source's permitted file types, and size -- before anything is retained.
4. **Store the original**, unmodified, in the private ``source-documents``
   bucket. The original is the evidence; the extraction is an interpretation of
   it and can be redone.
5. **Extract and persist.**

Idempotency
-----------
A re-run computes the content hash and, when it matches what is already
stored, skips both the storage write and the re-extraction. That makes a
retried job safe: the same document is not stored twice and its sections are
not rebuilt for no reason. ``force`` overrides it for a deliberate reprocess.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.collectors.http_client import FetchResult, SafeHttpClient
from app.collectors.permissions import Capability
from app.collectors.safety import SSRFError
from app.core.config import settings
from app.database.models import (
    DocumentStatus,
    IngestionJob,
    KnowledgeSource,
    SourceDocument,
    User,
)
from app.processing.documents import (
    DocumentPermissionError,
    extract_document_record,
)
from app.services import audit
from app.services.sources import build_request_policy, check_capability
from app.storage import Bucket, StorageError, get_storage, source_object_key

# A fetched document larger than this is refused outright rather than streamed
# into storage. Mirrors the extraction bucket ceiling so a document can never be
# fetched that could not then be stored.
MAX_DOCUMENT_BYTES = 50 * 1024 * 1024


class DocumentFetchError(RuntimeError):
    """The document could not be retrieved."""


@dataclass
class IngestOutcome:
    """Result of fetching and ingesting one document."""

    document: SourceDocument
    fetched: bool
    stored: bool
    extracted: bool
    status: DocumentStatus
    byte_size: int | None = None
    content_sha256: str | None = None
    storage_key: str | None = None
    unchanged: bool = False
    message: str | None = None

    def as_dict(self) -> dict:
        return {
            "document_id": str(self.document.id),
            "url": self.document.url,
            "fetched": self.fetched,
            "stored": self.stored,
            "extracted": self.extracted,
            "unchanged": self.unchanged,
            "status": self.status.value,
            "byte_size": self.byte_size,
            "content_sha256": self.content_sha256,
            "storage_key": self.storage_key,
            "message": self.message,
        }


def ingest_document(
    db: Session,
    *,
    document: SourceDocument,
    job: IngestionJob | None = None,
    actor: audit.Actor | User | None = None,
    client: SafeHttpClient | None = None,
    force: bool = False,
    store_original: bool = True,
) -> IngestOutcome:
    """Fetch, store and extract one registered document.

    Args:
        force: Re-fetch and re-extract even when the content is unchanged.
        store_original: Keep the original bytes. Only ever disabled by tests
            that are exercising extraction rather than retention.

    Raises:
        DocumentPermissionError: the owning source lacks extraction permission.
            Raised BEFORE any network request is made.
        DocumentFetchError: the document could not be retrieved or was refused
            by the content-type or size policy.
    """
    source = db.get(KnowledgeSource, document.source_id)
    if source is None:
        raise ValueError(f"Document {document.id} has no source")

    # --- 1. permission, before the network ------------------------------
    decision = check_capability(db, source, Capability.EXTRACT_CONTENT)
    if not decision.allowed:
        document.status = DocumentStatus.PERMISSION_BLOCKED
        document.status_reason = decision.reason
        db.flush()
        audit.record(
            db,
            action="document.fetch_blocked",
            actor=actor,
            actor_default=audit.system_actor("document-ingest"),
            entity_type="source_document",
            entity_id=document.id,
            summary=f"Refused to fetch {document.url}: {decision.reason}",
            payload={
                "source_id": str(source.id),
                "url": document.url,
                "required_capability": decision.capability.value,
                "permission_status": decision.status.value,
                "network_request_made": False,
            },
            outcome="blocked",
        )
        raise DocumentPermissionError(source, decision)

    # Captured BEFORE the status is moved to QUEUED: the idempotency check
    # below asks "was this already extracted?", and overwriting the status
    # first would make that question unanswerable.
    previous_status = document.status
    previous_hash = (document.extra or {}).get("original_sha256")

    document.status = DocumentStatus.QUEUED
    db.flush()

    # --- 2. fetch through the only safe outbound path -------------------
    owned_client = client is None
    if client is None:
        client = SafeHttpClient(
            build_request_policy(source),
            delay_seconds=source.request_delay_seconds,
        )
    try:
        result = client.fetch(document.url, retain_content=True)
    except SSRFError as exc:
        # The guard refused the host outright. Recorded as a fetch failure, not
        # a parser failure, so a misconfigured source is diagnosable.
        return _fail(
            db,
            document,
            actor,
            stage="fetch",
            message=f"Blocked by the network safety policy: {exc}",
        )
    finally:
        if owned_client:
            client.close()

    if result.error:
        return _fail(db, document, actor, stage="fetch", message=result.error)
    if result.status_code is None or result.status_code >= 400:
        return _fail(
            db,
            document,
            actor,
            stage="fetch",
            message=f"Server returned HTTP {result.status_code}",
        )

    payload = result.content
    if not payload:
        return _fail(
            db, document, actor, stage="fetch", message="The response body was empty"
        )

    # --- 3. validate before retaining ------------------------------------
    problem = _validate_response(source, result, payload)
    if problem:
        return _fail(db, document, actor, stage="policy", message=problem)

    content_hash = hashlib.sha256(payload).hexdigest()
    unchanged = (
        not force
        and previous_hash == content_hash
        and previous_status
        in (DocumentStatus.EXTRACTED, DocumentStatus.APPROVED, DocumentStatus.NEEDS_REVIEW)
    )
    if unchanged:
        # Restore the status the short-circuit is about to report.
        document.status = previous_status
    if unchanged:
        # Idempotent re-run: nothing changed upstream, so nothing is rewritten.
        document.extra = {
            **(document.extra or {}),
            "last_checked_at": datetime.now(UTC).isoformat(),
        }
        db.flush()
        audit.record(
            db,
            action="document.unchanged",
            actor=actor,
            actor_default=audit.system_actor("document-ingest"),
            entity_type="source_document",
            entity_id=document.id,
            summary=f"{document.url} is unchanged; storage and extraction skipped",
            payload={"content_sha256": content_hash},
        )
        return IngestOutcome(
            document=document,
            fetched=True,
            stored=False,
            extracted=False,
            status=document.status,
            byte_size=len(payload),
            content_sha256=content_hash,
            unchanged=True,
            message="Content unchanged since the last ingest.",
        )

    # --- 4. store the original -------------------------------------------
    storage_key: str | None = None
    if store_original:
        try:
            storage_key = _store_original(
                db, source=source, document=document, payload=payload, result=result,
                actor=actor,
            )
        except StorageError as exc:
            return _fail(
                db, document, actor, stage="storage", message=f"Could not store: {exc}"
            )

    document.raw_storage_key = storage_key
    document.byte_size = len(payload)
    document.mime_type = result.content_type or document.mime_type
    document.extra = {
        **(document.extra or {}),
        "original_sha256": content_hash,
        "http": {
            "status": result.status_code,
            "content_type": result.content_type,
            "etag": result.headers.get("etag"),
            "last_modified": result.headers.get("last-modified"),
            "redirect_chain": result.redirect_chain,
            "final_url": result.final_url,
            "elapsed_ms": result.elapsed_ms,
        },
        "fetched_at": datetime.now(UTC).isoformat(),
        "last_checked_at": datetime.now(UTC).isoformat(),
    }
    db.flush()

    audit.record(
        db,
        action="document.fetched",
        actor=actor,
        actor_default=audit.system_actor("document-ingest"),
        entity_type="source_document",
        entity_id=document.id,
        summary=(
            f"Fetched {document.url} ({len(payload)} bytes, "
            f"{result.content_type or 'unknown type'})"
        ),
        payload={
            "byte_size": len(payload),
            "content_type": result.content_type,
            "content_sha256": content_hash,
            "storage_key": storage_key,
            "permission_status": decision.status.value,
            "redirects": len(result.redirect_chain),
        },
    )

    # --- 5. extract --------------------------------------------------------
    extraction = extract_document_record(
        db, document=document, payload=payload, job=job, actor=actor, reprocess=force
    )

    return IngestOutcome(
        document=extraction.document,
        fetched=True,
        stored=storage_key is not None,
        extracted=extraction.extracted is not None,
        status=extraction.status,
        byte_size=len(payload),
        content_sha256=content_hash,
        storage_key=storage_key,
        message=extraction.message,
    )


def _validate_response(
    source: KnowledgeSource, result: FetchResult, payload: bytes
) -> str | None:
    """Policy checks applied before a single byte is retained."""
    if len(payload) > MAX_DOCUMENT_BYTES:
        return (
            f"{len(payload)} bytes exceeds the {MAX_DOCUMENT_BYTES} byte document limit"
        )
    if result.truncated:
        # A truncated body would be extracted as if complete, producing a
        # document that silently omits its tail.
        return "The response exceeded the size cap and was truncated"

    declared = (result.content_type or "").lower()
    permitted = {t.strip().lower() for t in (source.permitted_file_types or []) if t.strip()}
    if declared and permitted and declared not in permitted:
        return (
            f"Content type {declared!r} is not in the source's permitted file "
            f"types {sorted(permitted)}"
        )
    return None


def _store_original(
    db: Session,
    *,
    source: KnowledgeSource,
    document: SourceDocument,
    payload: bytes,
    result: FetchResult,
    actor: audit.Actor | User | None,
) -> str:
    """Put the unmodified original into the private documents bucket.

    Routed through the permission-gated storage service, so the bucket's own
    ``extract_content`` requirement is enforced a second time at the moment of
    writing -- defence in depth against a caller that reached here another way.
    """
    name = document.url.rstrip("/").rsplit("/", 1)[-1] or "document"
    # Prefix with the revision so re-extraction never overwrites the original
    # a previous revision was derived from.
    safe_name = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name)[:120]
    key = source_object_key(
        source, kind="documents", name=f"r{document.revision}-{safe_name}"
    )
    write = get_storage().put_source_object(
        db,
        bucket=Bucket.SOURCE_DOCUMENTS,
        source=source,
        key=key,
        data=payload,
        content_type=result.content_type or "application/octet-stream",
        actor=actor,
        upsert=True,
    )
    return write.object.key


def _fail(
    db: Session,
    document: SourceDocument,
    actor: audit.Actor | User | None,
    *,
    stage: str,
    message: str,
) -> IngestOutcome:
    """Record a retrieval failure without losing the document row."""
    document.status = DocumentStatus.EXTRACTION_FAILED
    document.extraction_error = f"[{stage}] {message}"
    document.status_reason = message
    document.extraction_attempts = (document.extraction_attempts or 0) + 1
    db.flush()
    audit.record(
        db,
        action="document.fetch_failed",
        actor=actor,
        actor_default=audit.system_actor("document-ingest"),
        entity_type="source_document",
        entity_id=document.id,
        summary=f"Could not ingest {document.url}: {message}",
        payload={"stage": stage, "attempts": document.extraction_attempts},
        outcome="failure",
    )
    return IngestOutcome(
        document=document,
        fetched=stage != "fetch",
        stored=False,
        extracted=False,
        status=document.status,
        message=message,
    )


def read_original(db: Session, document: SourceDocument) -> bytes:
    """Read back a stored original, for re-extraction without re-fetching.

    Re-extracting from the retained original is preferable to fetching again:
    it is faster, it places no further load on the source, and it reproduces
    exactly what the earlier extraction saw.
    """
    if not document.raw_storage_key:
        raise DocumentFetchError(
            f"Document {document.id} has no stored original to re-read"
        )
    return get_storage().backend.download(
        Bucket.SOURCE_DOCUMENTS, document.raw_storage_key
    )


def reprocess_document(
    db: Session,
    *,
    document: SourceDocument,
    job: IngestionJob | None = None,
    actor: audit.Actor | User | None = None,
) -> IngestOutcome:
    """Re-extract from the retained original, creating a new revision.

    Used after an extractor improvement. Falls back to a fresh fetch only when
    no original was retained.
    """
    source = db.get(KnowledgeSource, document.source_id)
    if source is None:
        raise ValueError(f"Document {document.id} has no source")

    decision = check_capability(db, source, Capability.EXTRACT_CONTENT)
    if not decision.allowed:
        raise DocumentPermissionError(source, decision)

    if not document.raw_storage_key:
        return ingest_document(db, document=document, job=job, actor=actor, force=True)

    payload = read_original(db, document)
    extraction = extract_document_record(
        db, document=document, payload=payload, job=job, actor=actor, reprocess=True
    )
    audit.record(
        db,
        action="document.reprocessed",
        actor=actor,
        actor_default=audit.system_actor("document-ingest"),
        entity_type="source_document",
        entity_id=extraction.document.id,
        summary=(
            f"Re-extracted {document.url} from the stored original "
            f"(revision {extraction.document.revision})"
        ),
        payload={
            "revision": extraction.document.revision,
            "quality": extraction.quality,
            "refetched": False,
        },
    )
    return IngestOutcome(
        document=extraction.document,
        fetched=False,
        stored=False,
        extracted=extraction.extracted is not None,
        status=extraction.status,
        byte_size=len(payload),
        storage_key=document.raw_storage_key,
        message=extraction.message,
    )


def ingest_source_documents(
    db: Session,
    *,
    source: KnowledgeSource,
    limit: int = 50,
    job: IngestionJob | None = None,
    actor: audit.Actor | User | None = None,
) -> list[IngestOutcome]:
    """Ingest a source's pending documents, sharing one HTTP client.

    Sharing the client is what keeps the politeness delay meaningful: a new
    client per document would reset the throttle and hammer the server.
    """
    from sqlalchemy import select

    decision = check_capability(db, source, Capability.EXTRACT_CONTENT)
    if not decision.allowed:
        raise DocumentPermissionError(source, decision)

    pending = db.scalars(
        select(SourceDocument)
        .where(
            SourceDocument.source_id == source.id,
            SourceDocument.is_current.is_(True),
            SourceDocument.status.in_(
                [
                    DocumentStatus.DISCOVERED,
                    DocumentStatus.QUEUED,
                    DocumentStatus.EXTRACTION_FAILED,
                ]
            ),
        )
        .limit(limit)
    ).all()

    client = SafeHttpClient(
        build_request_policy(source), delay_seconds=source.request_delay_seconds
    )
    outcomes: list[IngestOutcome] = []
    try:
        for document in pending:
            if (document.extraction_attempts or 0) >= settings.ingest_max_attempts:
                continue
            try:
                outcomes.append(
                    ingest_document(
                        db, document=document, job=job, actor=actor, client=client
                    )
                )
            except (DocumentFetchError, DocumentPermissionError) as exc:
                outcomes.append(
                    IngestOutcome(
                        document=document,
                        fetched=False,
                        stored=False,
                        extracted=False,
                        status=document.status,
                        message=str(exc),
                    )
                )
    finally:
        client.close()
    return outcomes


__all__ = [
    "MAX_DOCUMENT_BYTES",
    "DocumentFetchError",
    "IngestOutcome",
    "ingest_document",
    "ingest_source_documents",
    "read_original",
    "reprocess_document",
]
