"""DOI parsing and normalisation.

Getting this right is what makes study deduplication work: the same paper
arrives wrapped three different ways from three different pages.
"""
from __future__ import annotations

import pytest

from app.research.doi import (
    InvalidDoiError,
    clean_doi,
    doi_url,
    extract_dois,
    is_doi,
    normalise_doi,
)


@pytest.mark.parametrize(
    "raw",
    [
        "10.1016/j.fcr.2020.107890",
        "doi:10.1016/j.fcr.2020.107890",
        "DOI:10.1016/j.fcr.2020.107890",
        "https://doi.org/10.1016/j.fcr.2020.107890",
        "http://dx.doi.org/10.1016/j.fcr.2020.107890",
        "  10.1016/j.fcr.2020.107890  ",
        # Cited parenthetically, which is how it usually appears in prose.
        "(10.1016/j.fcr.2020.107890)",
        "[doi:10.1016/j.fcr.2020.107890]",
        # Trailing full stop from the end of a sentence.
        "10.1016/j.fcr.2020.107890.",
    ],
)
def test_every_wrapping_resolves_to_one_doi(raw):
    assert clean_doi(raw) == "10.1016/j.fcr.2020.107890"


def test_case_is_preserved_for_display_but_not_for_matching():
    """Some DOI suffixes are meaningfully cased, so the forms are kept apart."""
    assert clean_doi("10.1234/ABC.5") == "10.1234/ABC.5"
    assert normalise_doi("10.1234/ABC.5") == "10.1234/abc.5"
    assert normalise_doi("10.1234/abc.5") == normalise_doi("https://doi.org/10.1234/ABC.5")


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "not a doi",
        # Prefix too short: a registrant code is at least four digits.
        "10.123/abc",
        # No suffix.
        "10.1234",
        "10.1234/",
        "https://example.com/paper.pdf",
        "11.1234/abc",
    ],
)
def test_malformed_identifiers_are_refused(raw):
    """Raised, not returned as None.

    Storing a malformed identifier would silently stop duplicate detection
    working for that study.
    """
    assert is_doi(raw) is False
    with pytest.raises(InvalidDoiError):
        clean_doi(raw)


def test_extract_dois_finds_every_distinct_doi_in_prose():
    text = (
        "The trial is reported in 10.1016/j.fcr.2020.107890 (see also "
        "https://doi.org/10.1234/x.1), and 10.1016/J.FCR.2020.107890 repeats it."
    )
    assert extract_dois(text) == ["10.1016/j.fcr.2020.107890", "10.1234/x.1"]


def test_extract_dois_is_case_insensitive_when_deduplicating():
    assert len(extract_dois("10.1234/ABC and 10.1234/abc")) == 1


def test_extract_dois_on_empty_text():
    assert extract_dois("") == []
    assert extract_dois("no identifiers here at all") == []


def test_doi_url_is_resolvable():
    assert doi_url("doi:10.1234/abc.5") == "https://doi.org/10.1234/abc.5"
