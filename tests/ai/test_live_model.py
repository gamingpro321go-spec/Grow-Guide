"""Optional checks against a real locally hosted model.

Skipped unless a model is genuinely reachable, so CI and any machine without
Ollama still run a green suite. These exist because mocked completions cannot
tell you whether a 3B model actually obeys the grounding rules -- and running
them is how the refusal-detection bug was found.

Run explicitly with:  pytest tests/ai/test_live_model.py -m live
"""
from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.ai import answers, providers
from app.database.models import SourceDocument

pytestmark = pytest.mark.live


@pytest.fixture(autouse=True)
def _require_a_reachable_model():
    providers.reset_probe_cache()
    status = providers.provider_status(use_cache=False)
    if not status.available:
        pytest.skip(f"No local model reachable: {status.detail}")
    yield
    providers.reset_probe_cache()


def test_a_real_model_answers_from_the_passages_and_cites_them(
    db: Session, sectioned_document: SourceDocument
):
    answer = answers.answer_question(
        db, question="How much nitrogen does transplanted paddy need?"
    )

    assert answer.mode == "grounded", answer.degraded_reason
    # The figure must be copied, not re-derived.
    assert "120" in answer.text
    assert "[1]" in answer.text or "[2]" in answer.text
    assert answer.warnings == []


def test_a_real_model_refuses_a_question_the_passages_do_not_cover(
    db: Session, sectioned_document: SourceDocument
):
    """The passages are about paddy; cotton is not in them."""
    answer = answers.answer_question(
        db, question="What is the recommended seed rate for cotton?"
    )

    # It may decline outright, or fall back to quoting the paddy passages.
    # What it must not do is present a cotton seed rate as a grounded answer.
    assert answer.mode in {"no_answer", "extractive"}, answer.text
    assert "cotton" not in answer.text.lower() or answer.mode != "grounded"
