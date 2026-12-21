"""Grounded question answering.

The rule this module exists to enforce: **an answer is composed only from
retrieved, permitted, stored text, and it always carries its citations.**

Three outcomes, and only three:

* ``grounded`` -- passages were retrieved and a local model rephrased them,
  with every sentence traceable to a cited passage.
* ``extractive`` -- passages were retrieved but no model is reachable, so the
  passages are returned verbatim with their citations. This is the production
  behaviour on a host that cannot see a local model, and it is a perfectly
  good answer: a quoted extension recommendation is more use to a farmer than
  a paraphrase of one.
* ``no_answer`` -- nothing relevant was retrieved. The platform says so.

What never happens is a fourth outcome where the model fills the gap from its
own training. A plausible-sounding fertiliser rate with no source behind it is
the single most dangerous thing this system could emit, so the generation path
is only ever reached when passages already exist, and the prompt forbids
adding anything they do not contain.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.ai import retrieval
from app.ai.providers import AiProviderError, AiUnavailable, build_provider
from app.ai.retrieval import Passage
from app.database.models import KnowledgeClaim

SYSTEM_PROMPT = (
    "You are a careful agricultural reference assistant. You answer ONLY from "
    "the numbered source passages given to you.\n"
    "Rules you must not break:\n"
    "1. Use no fact that is not in the passages. If they do not answer the "
    "question, reply exactly: INSUFFICIENT_EVIDENCE\n"
    "2. Never invent or adjust a quantity, dose, concentration, spacing or "
    "date. Copy numbers and units exactly as written.\n"
    "3. Cite the passage number in square brackets after each statement, "
    "like [1].\n"
    "4. If passages disagree, report both and say they disagree. Do not "
    "choose between them.\n"
    "5. Be concise and practical. No preamble."
)

#: The sentinel the model is told to emit when the passages do not answer the
#: question. Treated as a refusal, not as an answer.
INSUFFICIENT = "INSUFFICIENT_EVIDENCE"

#: Keeps the prompt inside a small local model's context window.
MAX_PASSAGE_CHARS = 1200
MAX_PASSAGES = 6


@dataclass
class Answer:
    question: str
    mode: str  # grounded | extractive | no_answer
    text: str
    passages: list[Passage] = field(default_factory=list)
    claims: list[dict] = field(default_factory=list)
    model: str | None = None
    provider: str | None = None
    duration_ms: int | None = None
    #: Why generation was not used, when it was not. Shown to the operator so
    #: a degraded answer is never mistaken for a generated one.
    degraded_reason: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def is_generated(self) -> bool:
        return self.mode == "grounded"

    def as_dict(self) -> dict:
        return {
            "question": self.question,
            "mode": self.mode,
            "answer": self.text,
            "passages": [p.as_dict() for p in self.passages],
            "claims": self.claims,
            "model": self.model,
            "provider": self.provider,
            "duration_ms": self.duration_ms,
            "degraded_reason": self.degraded_reason,
            "warnings": self.warnings,
            "generated": self.is_generated,
            # Stated on every response so a consumer cannot treat an answer as
            # approved knowledge by omission.
            "verification_notice": (
                "This answer is assembled from source material and has not been "
                "verified by a reviewer. It is not approved agricultural advice."
            ),
        }


def _claim_summary(claim: KnowledgeClaim) -> dict:
    return {
        "id": str(claim.id),
        "statement": claim.statement,
        "crop_name": claim.crop_name,
        "region": claim.region,
        "season": claim.season,
        "original_value_text": claim.original_value_text,
        "original_unit": claim.original_unit,
        "verification_status": claim.verification_status.value,
        "source_url": claim.source_url,
    }


def build_prompt(question: str, passages: list[Passage]) -> str:
    blocks = []
    for index, passage in enumerate(passages[:MAX_PASSAGES], start=1):
        text = passage.text.strip()
        if len(text) > MAX_PASSAGE_CHARS:
            text = f"{text[:MAX_PASSAGE_CHARS]}…"
        blocks.append(f"[{index}] Source: {passage.citation()}\n{text}")
    joined = "\n\n".join(blocks)
    return (
        f"Question: {question.strip()}\n\n"
        f"Source passages:\n{joined}\n\n"
        "Answer using only these passages, citing each statement."
    )


def _extractive_answer(question: str, passages: list[Passage]) -> str:
    """Quote the retrieved passages, in order, with their citations.

    This is not a fallback apology -- it is a legitimate answer made of real
    source text. It simply does not pretend to be a synthesis.
    """
    lines = [
        "No language model is reachable from this host, so the relevant source "
        "passages are quoted directly rather than summarised:",
        "",
    ]
    for index, passage in enumerate(passages[:MAX_PASSAGES], start=1):
        text = re.sub(r"\s+", " ", passage.text).strip()
        if len(text) > MAX_PASSAGE_CHARS:
            text = f"{text[:MAX_PASSAGE_CHARS]}…"
        lines.append(f"[{index}] {passage.citation()}")
        lines.append(text)
        lines.append("")
    return "\n".join(lines).strip()


def _cited_indices(text: str) -> set[int]:
    return {int(n) for n in re.findall(r"\[(\d{1,2})\]", text)}


def _is_refusal(text: str) -> bool:
    """Whether the model declined because the passages did not answer.

    A plain substring test is wrong, and testing against a real model showed
    why: a correct, well-cited answer can legitimately contain the words
    "insufficient evidence" about one detail while answering the rest. The
    sentinel only counts as a refusal when the model cited nothing, or when
    the reply is essentially nothing but the sentinel.
    """
    upper = text.upper()
    if INSUFFICIENT not in upper:
        return False
    stripped = re.sub(r"[^A-Z_]", "", upper)
    if stripped == INSUFFICIENT.replace(" ", ""):
        return True
    return not _cited_indices(text)


def answer_question(
    db: Session,
    *,
    question: str,
    limit: int = MAX_PASSAGES,
    document_id=None,
    source_id=None,
    allow_generation: bool = True,
    redistributable_only: bool = False,
    verified_claims_only: bool = False,
) -> Answer:
    """Answer from stored, permitted material only.

    ``redistributable_only`` narrows the source gate from "may be processed
    internally" to "may be sent to someone else's device". The mobile API sets
    it, because serving extracted text to an installed app is redistribution
    and needs its own recorded grant.
    """
    question = (question or "").strip()
    if not question:
        return Answer(
            question=question,
            mode="no_answer",
            text="Ask a question first.",
            degraded_reason="empty_question",
        )

    passages = retrieval.search_sections(
        db,
        query=question,
        limit=limit,
        document_id=document_id,
        source_id=source_id,
        redistributable_only=redistributable_only,
    )
    claims = [
        _claim_summary(c)
        for c in retrieval.search_claims(
            db, query=question, limit=5, verified_only=verified_claims_only
        )
    ]

    if not passages:
        return Answer(
            question=question,
            mode="no_answer",
            text=(
                "Nothing in the collected material answers this. No answer is "
                "generated from general knowledge, because an unsourced "
                "agricultural recommendation is worse than none. Ingest a "
                "permitted source covering this topic, then ask again."
            ),
            claims=claims,
            degraded_reason="no_matching_passages",
        )

    if not allow_generation:
        return Answer(
            question=question,
            mode="extractive",
            text=_extractive_answer(question, passages),
            passages=passages,
            claims=claims,
            degraded_reason="generation_disabled_by_request",
        )

    provider = build_provider()
    try:
        completion = provider.complete(
            prompt=build_prompt(question, passages), system=SYSTEM_PROMPT
        )
    except (AiUnavailable, AiProviderError) as exc:
        return Answer(
            question=question,
            mode="extractive",
            text=_extractive_answer(question, passages),
            passages=passages,
            claims=claims,
            degraded_reason=str(exc),
        )

    body = completion.text.strip()
    if _is_refusal(body):
        return Answer(
            question=question,
            mode="no_answer",
            text=(
                "The retrieved passages do not actually answer this question. "
                "They are listed below so the gap can be judged directly."
            ),
            passages=passages,
            claims=claims,
            model=completion.model,
            provider=completion.provider,
            duration_ms=completion.duration_ms,
            degraded_reason="model_reported_insufficient_evidence",
        )

    warnings: list[str] = []
    cited = _cited_indices(body)
    if not cited:
        # A grounded answer that cites nothing cannot be checked, so it is
        # downgraded rather than shown as a synthesis.
        return Answer(
            question=question,
            mode="extractive",
            text=_extractive_answer(question, passages),
            passages=passages,
            claims=claims,
            model=completion.model,
            provider=completion.provider,
            duration_ms=completion.duration_ms,
            degraded_reason=(
                "The model produced an answer with no citations, so it could not "
                "be traced back to a passage. The passages are quoted instead."
            ),
        )
    out_of_range = {n for n in cited if n < 1 or n > len(passages[:MAX_PASSAGES])}
    if out_of_range:
        warnings.append(
            f"The model cited passage(s) {sorted(out_of_range)}, which were not "
            "supplied. Treat those statements as unsupported."
        )

    return Answer(
        question=question,
        mode="grounded",
        text=body,
        passages=passages,
        claims=claims,
        model=completion.model,
        provider=completion.provider,
        duration_ms=completion.duration_ms,
        warnings=warnings,
    )
