"""One class per bibliographic API. Each takes a DOI and returns raw abstract text (or ``None``).

All sources talk to the network through a shared :class:`~abstract_fetcher.http.PoliteClient`, so
retry, rate limiting and the User-Agent live in one place and a fake client can be injected in tests.
"""
from __future__ import annotations

from urllib.parse import quote

from .cleaning import rebuild_inverted_index


class Source:
    name = "base"

    def __init__(self, client):
        self.client = client

    def fetch(self, doi: str):  # pragma: no cover - interface
        raise NotImplementedError


class SemanticScholar(Source):
    """Semantic Scholar Graph API. An API key (``x-api-key``) is optional but raises the rate limit."""

    name = "semantic_scholar"
    URL = "https://api.semanticscholar.org/graph/v1/paper/DOI:{doi}"

    def __init__(self, client, api_key: str | None = None):
        super().__init__(client)
        self.headers = {"x-api-key": api_key} if api_key else {}

    def fetch(self, doi):
        data = self.client.get_json(self.URL.format(doi=quote(doi, safe="/")),
                                    params={"fields": "abstract"}, headers=self.headers)
        return (data or {}).get("abstract")


class Crossref(Source):
    """Crossref REST API. Abstracts are only present when the publisher deposits them, and come as JATS XML."""

    name = "crossref"
    URL = "https://api.crossref.org/works/{doi}"

    def fetch(self, doi):
        data = self.client.get_json(self.URL.format(doi=quote(doi, safe="/")))
        return ((data or {}).get("message") or {}).get("abstract")


class OpenAlex(Source):
    """OpenAlex. Abstracts are served as an inverted index (word -> positions) and rebuilt here."""

    name = "openalex"
    URL = "https://api.openalex.org/works/doi:{doi}"

    def fetch(self, doi):
        params = {"mailto": self.client.email} if self.client.email else None
        data = self.client.get_json(self.URL.format(doi=quote(doi, safe="/")), params=params)
        return rebuild_inverted_index((data or {}).get("abstract_inverted_index"))


REGISTRY = {cls.name: cls for cls in (SemanticScholar, Crossref, OpenAlex)}
DEFAULT_ORDER = ("semantic_scholar", "crossref", "openalex")
