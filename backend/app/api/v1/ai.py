"""AI intelligence API: availability, retrieval, grounded answers, extraction.

No endpoint here can emit an unsourced claim. Answers carry their passages and
a verification notice; extraction returns candidates and only writes when the
caller asks for it explicitly, and only for a source that has recorded
``extract_content``.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.ai import answers as ai_answers
from app.ai import extraction as ai_extraction
from app.ai import providers as ai_providers
from app.ai import retrieval as ai_retrieval
from app.api.schemas import (
    AiAnswerResponse,
    AiConfigurationResponse,
    AiExtractionRequest,
    AiExtractionResponse,
    AiProviderStatusResponse,
    AiQuestionRequest,
    AiSearchResponse,
)
from app.auth.dependencies import (
    client_fingerprint,
    require_any_user,
    require_reviewer,
)
from app.core.config import settings
from app.database.models import SourceDocument, User
from app.database.session import get_db
from app.services import audit

router = APIRouter(prefix="/ai", tags=["ai"])


@router.get("/status", response_model=AiProviderStatusResponse)
def get_status(
    _: User = Depends(require_any_user),
    refresh: bool = Query(
        default=False, description="Re-probe the model host instead of using the cache."
    ),
) -> AiProviderStatusResponse:
    """Whether a model can actually be reached from this host, right now."""
    probe = ai_providers.provider_status(use_cache=not refresh)
    return AiProviderStatusResponse(
        **probe.as_dict(),
        paid_api_configured=bool(settings.anthropic_api_key or settings.google_api_key),
    )


@router.get("/search", response_model=AiSearchResponse)
def search(
    q: str = Query(min_length=2, max_length=500),
    db: Session = Depends(get_db),
    _: User = Depends(require_any_user),
    limit: int = Query(default=10, ge=1, le=50),
    document_id: uuid.UUID | None = Query(default=None),
    source_id: uuid.UUID | None = Query(default=None),
) -> AiSearchResponse:
    """Retrieval on its own, with no generation.

    Useful for checking what an answer would actually be built from, and it
    works identically whether or not a model is reachable.
    """
    passages = ai_retrieval.search_sections(
        db, query=q, limit=limit, document_id=document_id, source_id=source_id
    )
    return AiSearchResponse(
        query=q, passages=[p.as_dict() for p in passages], total=len(passages)
    )


@router.post("/ask", response_model=AiAnswerResponse)
def ask(
    payload: AiQuestionRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_user),
) -> AiAnswerResponse:
    """Answer a question from stored, permitted material only.

    Returns one of three honest outcomes; it never fills a gap from a model's
    own training.
    """
    answer = ai_answers.answer_question(
        db,
        question=payload.question,
        limit=payload.limit,
        document_id=payload.document_id,
        source_id=payload.source_id,
        allow_generation=payload.allow_generation,
    )

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="ai.question_answered",
        actor=current_user,
        summary=f"[{answer.mode}] {payload.question[:160]}",
        payload={
            "mode": answer.mode,
            "passages": len(answer.passages),
            "model": answer.model,
            "degraded_reason": answer.degraded_reason,
        },
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    return AiAnswerResponse(**answer.as_dict())


@router.post("/documents/{document_id}/extract", response_model=AiExtractionResponse)
def extract_document(
    document_id: uuid.UUID,
    payload: AiExtractionRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_reviewer),
) -> AiExtractionResponse:
    """Propose graph facts from a document, and optionally write them.

    Proposing and writing are separate so a reviewer can look first. Written
    rows land machine-extracted and unverified, with this document as their
    provenance.
    """
    document = db.get(SourceDocument, document_id)
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Document not found"
        )

    try:
        result = ai_extraction.extract_document(
            db,
            document=document,
            use_model=payload.use_model,
            max_model_sections=payload.max_model_sections,
        )
        if payload.write and result.candidates:
            written = ai_extraction.write_candidates(
                db,
                document=document,
                candidates=result.candidates,
                actor=current_user,
            )
            result.written_entities, result.written_relationships = written
    except ai_extraction.ExtractionNotPermitted as exc:
        # 403, not 400: this is a permission decision, and the message says
        # exactly what must be recorded before it can proceed.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc

    ip, agent = client_fingerprint(request)
    audit.record(
        db,
        action="ai.document_extracted" if not payload.write else "ai.candidates_written",
        actor=current_user,
        entity_type="source_document",
        entity_id=document.id,
        summary=(
            f"{len(result.candidates)} candidate(s); "
            f"wrote {result.written_entities} entit(ies) and "
            f"{result.written_relationships} relationship(s)"
        ),
        payload={
            "model_used": result.model_used,
            "model": result.model,
            "degraded_reason": result.degraded_reason,
        },
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    return AiExtractionResponse(**result.as_dict())


@router.get("/configuration", response_model=AiConfigurationResponse)
def get_configuration(
    _: User = Depends(require_any_user),
    refresh: bool = Query(default=False),
) -> AiConfigurationResponse:
    """The effective AI configuration, with no credential in it.

    Reports booleans for configured keys, never the keys themselves. The field
    worth reading carefully is ``inference_location``: a model reachable from a
    developer's machine is not reachable from a hosted web service, and that
    single fact decides whether production generates answers or quotes them.
    """
    probe = ai_providers.provider_status(use_cache=not refresh)

    local = probe.endpoint is not None and (
        "localhost" in probe.endpoint or "127.0.0.1" in probe.endpoint
    )
    if probe.available and local:
        location = "This machine, via a locally hosted model."
        production = (
            "A hosted API server cannot reach localhost, so the deployed "
            "service does NOT generate. It answers extractively: real stored "
            "passages, quoted with citations."
        )
    elif probe.available:
        location = f"A reachable host at {probe.endpoint}."
        production = "Generation is available wherever that host is reachable."
    else:
        location = "Nowhere. No model answered."
        production = (
            "Answers come from stored passages with citations. Nothing is "
            "generated, which is a supported state rather than a fault."
        )

    return AiConfigurationResponse(
        provider=probe.name,
        model=probe.model,
        endpoint=probe.endpoint,
        available=probe.available,
        degraded=probe.degraded,
        detail=probe.detail,
        models_installed=list(probe.models_installed),
        anthropic_key_configured=bool(settings.anthropic_api_key),
        google_key_configured=bool(settings.google_api_key),
        timeout_seconds=settings.ollama_timeout_seconds,
        probe_cache_seconds=settings.ai_probe_cache_seconds,
        inference_location=location,
        production_behaviour=production,
        notices=[
            "No API key is required to run this platform, and none is "
            "configured by default. With no key set the hosted providers "
            "never attempt a request, so nothing can be billed.",
            "A model's confidence is recorded but is never treated as "
            "verification. Only a recorded human decision marks knowledge "
            "verified.",
            "An answer is never generated without retrieved source passages "
            "behind it. If nothing relevant was collected, the platform says "
            "so rather than filling the gap.",
        ],
    )
