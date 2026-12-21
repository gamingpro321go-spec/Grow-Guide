"""DOI parsing, normalisation and validation.

Pure functions, no network. A DOI is the one reliable identity a paper has, so
getting its normalisation right is what makes duplicate detection work: the
same paper arrives as ``https://doi.org/10.1234/ABC.5``, ``doi:10.1234/abc.5``
and ``10.1234/abc.5`` from three different pages, and all three must resolve
to one study.

The rules follow the DOI handbook: a DOI is a prefix beginning ``10.`` and a
registrant code, a slash, then a suffix. **The suffix is case-insensitive for
matching purposes but case-preserving for display**, which is why normalisation
and the stored form are kept apart -- the same split the knowledge graph makes
between a normalised name and a display name.
"""
from __future__ import annotations

import re

#: A DOI prefix is "10." followed by a registrant code of at least four
#: digits; the suffix is everything after the first slash and may contain
#: almost anything, so it is deliberately permissive.
_DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>]+)", flags=re.IGNORECASE)

#: Prefixes a DOI arrives wrapped in, longest first so "https://dx.doi.org/"
#: is stripped before "doi.org/" can match part of it.
_PREFIXES = (
    "https://doi.org/",
    "http://doi.org/",
    "https://dx.doi.org/",
    "http://dx.doi.org/",
    "https://www.doi.org/",
    "doi.org/",
    "dx.doi.org/",
    "doi:",
    "DOI:",
)

#: Characters that come from the surrounding prose rather than the DOI. A
#: trailing full stop is the common one ("...see 10.1234/abc.5."), and both
#: brackets matter because DOIs are routinely cited parenthetically.
_TRAILING = ".,;:)]}>\"'"
_LEADING = "([{<\"'"


class InvalidDoiError(ValueError):
    """The string is not a DOI.

    Raised rather than returning None so a caller cannot store a malformed
    identifier and have duplicate detection silently stop working for it.
    """


def normalise_doi(value: str) -> str:
    """The canonical, comparable form: lowercased, bare, no URL wrapper.

    Used as the dedupe key only. The display form keeps the registrant's own
    capitalisation, because some suffixes are meaningfully cased.
    """
    cleaned = clean_doi(value)
    return cleaned.lower()


def clean_doi(value: str) -> str:
    """The display form: URL wrapper and stray punctuation removed, case kept."""
    if not value or not value.strip():
        raise InvalidDoiError("No DOI was supplied.")

    text = value.strip().lstrip(_LEADING)
    lowered = text.lower()
    for prefix in _PREFIXES:
        if lowered.startswith(prefix.lower()):
            text = text[len(prefix) :]
            break
    text = text.strip().lstrip(_LEADING).rstrip(_TRAILING)

    if not text.lower().startswith("10."):
        raise InvalidDoiError(
            f"{value!r} is not a DOI. A DOI starts with '10.' followed by a "
            "registrant code and a slash, for example 10.1234/abc.5"
        )
    if "/" not in text:
        raise InvalidDoiError(
            f"{value!r} has no suffix. A DOI needs a slash after the prefix."
        )

    prefix, _, suffix = text.partition("/")
    if not re.fullmatch(r"10\.\d{4,9}", prefix):
        raise InvalidDoiError(
            f"{prefix!r} is not a valid DOI prefix; it must be '10.' followed "
            "by four to nine digits."
        )
    if not suffix:
        raise InvalidDoiError(f"{value!r} has an empty suffix.")
    return text


def is_doi(value: str) -> bool:
    try:
        clean_doi(value)
    except InvalidDoiError:
        return False
    return True


def extract_dois(text: str) -> list[str]:
    """Every DOI mentioned in a block of text, de-duplicated, in order.

    Used to pull citations out of an extracted document. Returns display form;
    compare with :func:`normalise_doi`.
    """
    if not text:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for match in _DOI.finditer(text):
        try:
            cleaned = clean_doi(match.group(1))
        except InvalidDoiError:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            found.append(cleaned)
    return found


def doi_url(value: str) -> str:
    """The resolvable URL for a DOI."""
    return f"https://doi.org/{clean_doi(value)}"
