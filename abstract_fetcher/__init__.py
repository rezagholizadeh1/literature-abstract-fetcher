"""Fetch paper abstracts from open scholarly APIs (Semantic Scholar, Crossref, OpenAlex)."""
from .cleaning import clean_abstract, extract_doi, normalise_doi, rebuild_inverted_index, strip_markup
from .fetcher import AbstractFetcher, AbstractResult, coverage_report, read_table
from .http import PoliteClient

__all__ = ["AbstractFetcher", "AbstractResult", "PoliteClient", "clean_abstract", "coverage_report",
           "extract_doi", "normalise_doi", "read_table", "rebuild_inverted_index", "strip_markup"]
__version__ = "1.0.0"
