"""Small, dependency-light helpers: DOI handling and abstract text cleaning."""
from __future__ import annotations

import html
import re
from typing import Mapping, Optional, Sequence

# Old Wiley (SICI-style) DOIs legitimately contain "<" and ">", so only whitespace and quotes end a match.
_DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"]+", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
# Crossref abstracts usually begin with a heading element such as <jats:title>Abstract</jats:title>.
_LEADING_LABEL_RE = re.compile(r"^\s*(abstract|summary)\s*[:.\-]?\s*", re.IGNORECASE)


def normalise_doi(value: object) -> Optional[str]:
    """Return a bare, lower-case DOI (``10.xxxx/yyyy``) from a DOI string or a doi.org URL, else ``None``.

    DOIs are case-insensitive, so lower-casing makes them safe to use as cache keys.
    """
    if value is None:
        return None
    text = html.unescape(str(value)).strip()
    if not text or text.lower() in {"nan", "none", "null"}:
        return None
    match = _DOI_RE.search(text)
    if not match:
        return None
    doi = match.group(0).rstrip(".,;:)]}>'\"")
    return doi.lower()


def extract_doi(row: Mapping, doi_column: Optional[str] = "DOI", url_columns: Sequence[str] = ()) -> Optional[str]:
    """Take the DOI from ``doi_column`` if it holds one, otherwise look inside the URL columns."""
    if doi_column and doi_column in row:
        doi = normalise_doi(row[doi_column])
        if doi:
            return doi
    for col in url_columns:
        if col in row:
            doi = normalise_doi(row[col])
            if doi:
                return doi
    return None


def strip_markup(text: str) -> str:
    """Remove JATS/HTML tags and entities and collapse whitespace.

    Block-level tags become spaces so that paragraphs do not run together.
    """
    if not text:
        return ""
    no_tags = _TAG_RE.sub(" ", text)
    return _WS_RE.sub(" ", html.unescape(no_tags)).strip()


def clean_abstract(text: Optional[str], max_chars: int = 5000, min_chars: int = 40) -> Optional[str]:
    """Clean a raw abstract. Returns ``None`` if what remains is too short to be a real abstract.

    The length floor guards against placeholders such as "N/A" or a bare title being stored as an abstract.
    """
    if not text:
        return None
    cleaned = strip_markup(text)
    cleaned = _LEADING_LABEL_RE.sub("", cleaned)
    if len(cleaned) < min_chars:
        return None
    return cleaned[:max_chars]


def rebuild_inverted_index(index: Optional[Mapping[str, Sequence[int]]]) -> str:
    """Rebuild running text from an OpenAlex ``abstract_inverted_index`` ({word: [positions]})."""
    if not index:
        return ""
    slots = {}
    for word, positions in index.items():
        for pos in positions:
            slots[pos] = word
    return " ".join(slots[i] for i in sorted(slots))
