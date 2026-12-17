"""Retrieval, permission enforcement and grounded answering.

The central property: the platform never answers from a model's own knowledge.
It quotes retrieved, permitted, stored text or it says it cannot answer.
"""
from __future__ import annotations

import urllib.error

import pytest
from sqlalchemy.orm import Session

from app.ai import answers, providers, retrieval
from app.database.models import (
    KnowledgeSource,
    PermissionStatus,
    SourceDocument,
)


@pytest.fixture(autouse=True)
def _clear_probe_cache():
    providers.reset_probe_cache()
    yield
    providers.reset_probe_cache()


@pytest.fixture
def no_model(monkeypatch):
    """Simulate production: the API host cannot reach a local model."""
    def boom(*_args, **_kwargs):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(providers, "_request", boom)


def fake_model(monkeypatch, response: str):
    monkeypatch.setattr(
        providers,
        "_request",
        lambda *a, **k: {"response": response, "model": "llama3.2"},
    )


# --- tokenisation ---------------------------------------------------------


def test_tokenise_drops_stopwords_and_single_characters():
    assert retrieval.tokenise("The nitrogen is in a field") == ["nitrogen", "field"]


def test_tokenise_keeps_tamil_words():
    assert retrieval.tokenise("நெல் nitrogen") == ["நெல்", "nitrogen"]


# --- retrieval ------------------------------------------------------------


def test_retrieval_finds_the_relevant_section(
    db: Session, sectioned_document: SourceDocument
):
    passages = retrieval.search_sections(db, query="nitrogen split doses")
    assert passages
    assert "120 kg/ha of nitrogen" in passages[0].text
    assert passages[0].section_path == "Nutrient management"


def test_a_retrieved_passage_carries_everything_needed_to_cite_it(
    db: Session, sectioned_document: SourceDocument
):
    passage = retrieval.search_sections(db, query="standing water dough stage")[0]
    assert passage.document_title == "Paddy Cultivation Guide"
    assert passage.url == "https://permitted.example.org/paddy.html"
    assert passage.page_number == 2
    assert "Paddy Cultivation Guide" in passage.citation()
    assert "page 2" in passage.citation()


def test_retrieval_refuses_a_source_without_extraction_permission(
    db: Session, tnau_source: KnowledgeSource
):
    """Discovery-only means its text must never reach an answer."""
    doc = SourceDocument(
        source_id=tnau_source.id,
        url="https://agritech.tnau.ac.in/agriculture/paddy.html",
        title="Pending Document",
        document_type="html",
        language="en",
    )
    db.add(doc)
    db.commit()

    assert tnau_source.permission_status is PermissionStatus.PENDING
    assert retrieval.search_sections(db, query="nitrogen") == []


def test_permission_is_applied_before_scoring_not_after(
    db: Session, sectioned_document: SourceDocument, permitted_source: KnowledgeSource
):
    """Revoking permission removes the passage, however relevant it is."""
    assert retrieval.search_sections(db, query="nitrogen")

    permitted_source.permission_status = PermissionStatus.RESTRICTED
    db.commit()

    assert retrieval.search_sections(db, query="nitrogen") == []


def test_an_irrelevant_query_retrieves_nothing(
    db: Session, sectioned_document: SourceDocument
):
    assert retrieval.search_sections(db, query="poultry vaccination schedule") == []


def test_a_single_incidental_word_match_is_not_returned_as_evidence(
    db: Session, sectioned_document: SourceDocument
):
    """One shared word does not make a passage an answer.

    "water" appears in the irrigation paragraph, but a question about poultry
    housing is not answered by it, and returning it would dress noise up as
    evidence.
    """
    assert retrieval.search_sections(db, query="poultry housing water") == []


def test_a_long_passage_matching_several_terms_is_still_returned(
    db: Session, sectioned_document: SourceDocument
):
    """Pins the relative floor.

    An absolute score cutoff was tried first and silently dropped this exact
    case: the nutrient paragraph is long, so length normalisation pushes its
    score well below a short passage's, even though it matches three query
    terms and is the right answer.
    """
    passages = retrieval.search_sections(db, query="nitrogen split doses")
    assert passages
    assert len(passages[0].matched_terms) >= 2
    assert "120 kg/ha" in passages[0].text


def test_an_empty_query_retrieves_nothing(db: Session, sectioned_document):
    assert retrieval.search_sections(db, query="   ") == []
    assert retrieval.search_sections(db, query="the and of") == []


# --- answers: the no-answer path -----------------------------------------


def test_with_nothing_retrieved_the_platform_declines_rather_than_generating(
    db: Session, monkeypatch
):
    """The most important test here.

    A model is reachable and would happily answer from its training data. It
    must never be asked.
    """
    calls = {"n": 0}

    def must_not_be_called(*_a, **_k):
        calls["n"] += 1
        return {"response": "Apply 150 kg/ha of nitrogen.", "model": "llama3.2"}

    monkeypatch.setattr(providers, "_request", must_not_be_called)

    answer = answers.answer_question(db, question="How much nitrogen does paddy need?")

    assert answer.mode == "no_answer"
    assert calls["n"] == 0
    assert "150" not in answer.text
    assert answer.degraded_reason == "no_matching_passages"


def test_an_empty_question_is_refused(db: Session):
    assert answers.answer_question(db, question="  ").mode == "no_answer"


# --- answers: the extractive path ----------------------------------------


def test_with_no_model_the_answer_quotes_the_sources_verbatim(
    db: Session, sectioned_document: SourceDocument, no_model
):
    answer = answers.answer_question(db, question="nitrogen split doses")

    assert answer.mode == "extractive"
    assert answer.is_generated is False
    assert "120 kg/ha of nitrogen" in answer.text
    assert "Paddy Cultivation Guide" in answer.text
    assert answer.passages
    assert "could not be reached" in (answer.degraded_reason or "")


def test_generation_can_be_declined_by_the_caller(
    db: Session, sectioned_document: SourceDocument, monkeypatch
):
    fake_model(monkeypatch, "Anything at all [1]")
    answer = answers.answer_question(
        db, question="nitrogen split doses", allow_generation=False
    )

    assert answer.mode == "extractive"
    assert "Anything at all" not in answer.text


# --- answers: the grounded path ------------------------------------------


def test_a_cited_model_answer_is_returned_as_grounded(
    db: Session, sectioned_document: SourceDocument, monkeypatch
):
    fake_model(
        monkeypatch, "Apply 120 kg/ha of nitrogen in three split doses. [1]"
    )
    answer = answers.answer_question(db, question="nitrogen split doses")

    assert answer.mode == "grounded"
    assert answer.is_generated is True
    assert "120 kg/ha" in answer.text
    assert answer.model == "llama3.2"


def test_an_uncited_model_answer_is_downgraded_to_quoting_the_sources(
    db: Session, sectioned_document: SourceDocument, monkeypatch
):
    """An answer that cites nothing cannot be checked, so it is not shown."""
    fake_model(monkeypatch, "Apply plenty of nitrogen, it will be fine.")
    answer = answers.answer_question(db, question="nitrogen split doses")

    assert answer.mode == "extractive"
    assert "it will be fine" not in answer.text
    assert "no citations" in (answer.degraded_reason or "")


def test_the_insufficient_evidence_sentinel_is_treated_as_a_refusal(
    db: Session, sectioned_document: SourceDocument, monkeypatch
):
    fake_model(monkeypatch, "INSUFFICIENT_EVIDENCE")
    answer = answers.answer_question(db, question="nitrogen split doses")

    assert answer.mode == "no_answer"
    assert answer.degraded_reason == "model_reported_insufficient_evidence"
    # The passages are still returned so the gap can be judged directly.
    assert answer.passages


def test_a_good_answer_mentioning_insufficient_evidence_is_not_discarded(
    db: Session, sectioned_document: SourceDocument, monkeypatch
):
    """A real llama3.2 response caught this.

    A correctly cited answer can legitimately note that one detail is not
    covered. A plain substring test for the sentinel threw the whole answer
    away.
    """
    fake_model(
        monkeypatch,
        "Apply 120 kg/ha of nitrogen in three split doses. [1]\n\n"
        "Insufficient evidence for the exact calendar dates. [1]",
    )
    answer = answers.answer_question(db, question="nitrogen split doses")

    assert answer.mode == "grounded"
    assert "120 kg/ha" in answer.text


def test_a_citation_to_a_passage_that_was_never_supplied_is_flagged(
    db: Session, sectioned_document: SourceDocument, monkeypatch
):
    fake_model(monkeypatch, "Apply 120 kg/ha of nitrogen. [9]")
    answer = answers.answer_question(db, question="nitrogen split doses")

    assert answer.mode == "grounded"
    assert any("[9]" in w or "9" in w for w in answer.warnings)
    assert "unsupported" in " ".join(answer.warnings)


def test_every_answer_states_that_it_is_unverified(
    db: Session, sectioned_document: SourceDocument, monkeypatch
):
    fake_model(monkeypatch, "Apply 120 kg/ha of nitrogen. [1]")
    for question in ("nitrogen split doses", "poultry vaccination schedule"):
        body = answers.answer_question(db, question=question).as_dict()
        assert "not approved agricultural advice" in body["verification_notice"]


def test_the_prompt_forbids_inventing_or_adjusting_quantities():
    assert "Never invent or adjust a quantity" in answers.SYSTEM_PROMPT
    assert "INSUFFICIENT_EVIDENCE" in answers.SYSTEM_PROMPT


def test_the_prompt_tells_the_model_not_to_resolve_disagreements():
    """Matches the graph and evidence modules: conflicts go to a person."""
    assert "Do not" in answers.SYSTEM_PROMPT
    assert "choose between them" in answers.SYSTEM_PROMPT
