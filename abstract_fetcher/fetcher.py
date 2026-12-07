"""Fetch abstracts for a list of DOIs through several open APIs, with caching, resumption and a coverage report."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from typing import Iterable, Optional, Sequence

import pandas as pd

from .cleaning import clean_abstract, extract_doi, normalise_doi
from .http import PoliteClient
from .sources import DEFAULT_ORDER, REGISTRY, SemanticScholar

FOUND, NOT_FOUND, NO_DOI, ERROR = "found", "not_found", "no_doi", "error"


@dataclass
class AbstractResult:
    doi: Optional[str]
    abstract: Optional[str] = None
    source: str = "not_found"          # which API supplied the abstract, or not_found / no_doi / error
    status: str = NOT_FOUND            # found | not_found | no_doi | error
    tried: list = field(default_factory=list)
    errors: dict = field(default_factory=dict)


class AbstractFetcher:
    """Try each source in order and keep the first usable abstract.

    Parameters
    ----------
    sources : ordered source names (default Semantic Scholar -> Crossref -> OpenAlex).
    email : contact address put in the User-Agent (strongly recommended by Crossref and OpenAlex).
    cache_path : JSONL file. Every resolved DOI is appended immediately, so an interrupted run resumes
        where it stopped and re-running never repeats a request. ``None`` disables caching.
    retry_not_found : if True, DOIs cached as not_found are tried again (e.g. after publishers add abstracts).
        Failures where every source errored (network down, blocked, rate-limited) are never cached.
    abort_after_errors : stop with :class:`ConnectionError` after this many consecutive all-sources-failed DOIs,
        so a dead connection is reported in seconds rather than after the whole list (``None`` disables).
    client : an injected :class:`PoliteClient` (tests pass one wrapping a fake session).
    """

    def __init__(self, sources: Sequence[str] = DEFAULT_ORDER, email: Optional[str] = None,
                 cache_path: Optional[str] = None, retry_not_found: bool = False,
                 s2_api_key: Optional[str] = None, max_chars: int = 5000, min_chars: int = 40,
                 abort_after_errors: Optional[int] = 3,
                 client: Optional[PoliteClient] = None, **client_kwargs):
        unknown = [s for s in sources if s not in REGISTRY]
        if unknown:
            raise ValueError(f"unknown source(s) {unknown}; choose from {sorted(REGISTRY)}")
        self.client = client or PoliteClient(email=email, **client_kwargs)
        self.sources = [REGISTRY[s](self.client, s2_api_key) if s == "semantic_scholar" else REGISTRY[s](self.client)
                        for s in sources]
        self.cache_path = cache_path
        self.retry_not_found = retry_not_found
        self.max_chars, self.min_chars = max_chars, min_chars
        self.abort_after_errors = abort_after_errors
        self._cache: dict[str, dict] = {}
        self._load_cache()

    # ---- cache -------------------------------------------------------------------------------
    def _load_cache(self):
        if not self.cache_path or not os.path.exists(self.cache_path):
            return
        with open(self.cache_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:   # a half-written last line after a crash
                    continue
                self._cache[rec["doi"]] = rec

    def _store(self, result: AbstractResult):
        rec = asdict(result)
        self._cache[result.doi] = rec
        if self.cache_path:
            with open(self.cache_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def _cached(self, doi: str) -> Optional[AbstractResult]:
        rec = self._cache.get(doi)
        if rec is None:
            return None
        if rec["status"] in (NOT_FOUND, ERROR) and self.retry_not_found:
            return None
        return AbstractResult(**rec)

    # ---- single DOI --------------------------------------------------------------------------
    def fetch(self, doi_or_url: object) -> AbstractResult:
        doi = normalise_doi(doi_or_url)
        if doi is None:
            return AbstractResult(doi=None, source="no_doi", status=NO_DOI)
        hit = self._cached(doi)
        if hit is not None:
            return hit
        result = AbstractResult(doi=doi)
        for src in self.sources:
            result.tried.append(src.name)
            try:
                text = clean_abstract(src.fetch(doi), self.max_chars, self.min_chars)
            except Exception as exc:  # one failing API must not stop the others
                result.errors[src.name] = str(exc)[:200]
                continue
            if text:
                result.abstract, result.source, result.status = text, src.name, FOUND
                break
        else:
            # nothing found: distinguish "every source failed" from "sources answered, no abstract"
            if len(result.errors) == len(self.sources):
                result.status, result.source = ERROR, ERROR
        if result.status != ERROR:      # an outage says nothing about the paper, so it is never cached
            self._store(result)
        return result

    # ---- many --------------------------------------------------------------------------------
    def fetch_many(self, dois: Iterable[object], progress: bool = False) -> list[AbstractResult]:
        items = list(dois)
        iterator = items
        if progress:
            try:
                from tqdm import tqdm
                iterator = tqdm(items, desc="abstracts")
            except ImportError:
                pass
        results, streak = [], 0
        for d in iterator:
            res = self.fetch(d)
            results.append(res)
            streak = streak + 1 if res.status == ERROR else 0
            if self.abort_after_errors and streak >= self.abort_after_errors:
                detail = next(iter(res.errors.values()), "")
                raise ConnectionError(f"{streak} DOIs in a row failed on every source (last error: {detail}). "
                                      "Check your connection / proxy and re-run: finished DOIs are cached.")
        return results

    def fetch_dataframe(self, df: pd.DataFrame, doi_column: Optional[str] = "DOI",
                        url_columns: Sequence[str] = (), progress: bool = False) -> pd.DataFrame:
        """Return a copy of ``df`` with ``Abstract`` and ``Abstract_Source`` columns added.

        The DOI is read from ``doi_column`` if that cell holds one, else from the first URL column containing a DOI.
        Duplicate DOIs are fetched once.
        """
        rows = df.to_dict("records")
        dois = [extract_doi(r, doi_column, url_columns) for r in rows]
        unique = list(dict.fromkeys(d for d in dois if d))
        results = dict(zip(unique, self.fetch_many(unique, progress=progress)))
        out = df.copy()
        out["Abstract"] = [results[d].abstract if d else None for d in dois]
        out["Abstract_Source"] = [results[d].source if d else "no_doi" for d in dois]
        return out


def coverage_report(df: pd.DataFrame) -> pd.DataFrame:
    """Rows retrieved per source, with shares. Expects the ``Abstract_Source`` column from ``fetch_dataframe``."""
    counts = df["Abstract_Source"].value_counts()
    report = counts.rename("n").to_frame()
    report["share"] = (report["n"] / report["n"].sum()).round(3)
    return report


def read_table(path: str) -> pd.DataFrame:
    """Read a CSV exported from a bibliographic database. Tries UTF-8, then Windows-1252, then Latin-1."""
    last = None
    for enc in ("utf-8-sig", "cp1252", "latin1"):
        try:
            return pd.read_csv(path, encoding=enc)
        except UnicodeDecodeError as exc:
            last = exc
    raise last
