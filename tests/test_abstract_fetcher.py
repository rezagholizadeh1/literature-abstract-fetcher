import json
import os
import sys

import pandas as pd
import pytest
import requests

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from abstract_fetcher import (AbstractFetcher, PoliteClient, clean_abstract, coverage_report, extract_doi,  # noqa: E402
                              normalise_doi, rebuild_inverted_index, strip_markup)
from abstract_fetcher.cli import main  # noqa: E402
from fakes import CROSSREF, LONG, OPENALEX, S2, FakeResponse, FakeSession  # noqa: E402


def make(routes, **kw):
    sleeps = []
    session = FakeSession(routes)
    client = PoliteClient(email="me@uni.edu", session=session, sleep=sleeps.append, min_interval=0, **kw)
    return session, sleeps, client


# ---------------------------------------------------------------- cleaning
def test_normalise_doi_variants():
    assert normalise_doi("10.1177/002224378101800104") == "10.1177/002224378101800104"
    assert normalise_doi("https://doi.org/10.1007/S11747-026-01162-4") == "10.1007/s11747-026-01162-4"
    assert normalise_doi("http://dx.doi.org/10.1037/0033-2909.103.3.411.") == "10.1037/0033-2909.103.3.411"
    assert normalise_doi("https://doi.org/10.1002/(SICI)1097-0266(199805)19:5<413::AID-SMJ>3.0.CO;2-Q") == \
        "10.1002/(sici)1097-0266(199805)19:5<413::aid-smj>3.0.co;2-q"      # angle brackets belong to the DOI
    assert normalise_doi("doi: 10.1/abc") is None            # registrant code needs 4+ digits
    for bad in (None, "", "nan", "not a doi", float("nan")):
        assert normalise_doi(bad) is None


def test_extract_doi_prefers_column_then_url():
    row = {"DOI": "", "URL": "https://doi.org/10.1234/abc.5"}
    assert extract_doi(row, "DOI", ["URL"]) == "10.1234/abc.5"
    assert extract_doi({"DOI": "10.5555/x", "URL": "https://doi.org/10.1234/abc"}, "DOI", ["URL"]) == "10.5555/x"
    assert extract_doi({"DOI": None}, "DOI", ["URL"]) is None


def test_strip_jats_and_label():
    raw = "<jats:p><jats:title>Abstract</jats:title>Prices &amp; promotions\n shape <jats:italic>choice</jats:italic> in three studies of shoppers.</jats:p>"
    assert strip_markup(raw).startswith("Abstract Prices & promotions shape choice")
    assert clean_abstract(raw).startswith("Prices & promotions shape choice")   # leading label removed


def test_clean_rejects_short_and_truncates():
    assert clean_abstract("N/A") is None
    assert clean_abstract(None) is None
    assert len(clean_abstract("word " * 3000, max_chars=100)) == 100


def test_inverted_index_roundtrip():
    index = {"Price": [0, 4], "affects": [1], "choice": [2], "and": [3], "quality": [5]}
    assert rebuild_inverted_index(index) == "Price affects choice and Price quality"
    assert rebuild_inverted_index(None) == ""


# ---------------------------------------------------------------- fallback order
def test_first_source_wins_and_is_recorded():
    session, _, client = make({"semantic": [S2()], "crossref": [CROSSREF(LONG)]})
    res = AbstractFetcher(client=client).fetch("10.1234/abc")
    assert (res.status, res.source) == ("found", "semantic_scholar")
    assert session.hosts() == ["api.semanticscholar.org"]          # later sources never called


def test_falls_back_to_crossref_then_openalex():
    session, _, client = make({"semantic": [FakeResponse(404)],
                               "crossref": [CROSSREF("<jats:p>too short</jats:p>")],   # present but unusable
                               "openalex": [OPENALEX({w: [i] for i, w in enumerate(LONG.split())})]})
    res = AbstractFetcher(client=client).fetch("10.1234/abc")
    assert res.source == "openalex" and res.abstract == LONG
    assert res.tried == ["semantic_scholar", "crossref", "openalex"]


def test_crossref_jats_is_cleaned():
    _, _, client = make({"semantic": [FakeResponse(404)], "crossref": [CROSSREF(f"<jats:p>{LONG}</jats:p>")]})
    res = AbstractFetcher(client=client).fetch("10.1234/abc")
    assert res.source == "crossref" and res.abstract == LONG


def test_not_found_vs_error():
    _, _, client = make({"semantic": [FakeResponse(404)], "crossref": [FakeResponse(404)], "openalex": [FakeResponse(404)]})
    assert AbstractFetcher(client=client).fetch("10.1234/abc").status == "not_found"
    _, _, client = make({"semantic": [FakeResponse(403)], "crossref": [FakeResponse(403)], "openalex": [FakeResponse(403)]})
    res = AbstractFetcher(client=client).fetch("10.1234/abc")
    assert res.status == "error" and res.source == "error" and set(res.errors) == {"semantic_scholar", "crossref", "openalex"}


def test_one_failing_source_does_not_block_others():
    _, _, client = make({"semantic": [FakeResponse(403)], "crossref": [CROSSREF(LONG)]})
    res = AbstractFetcher(client=client).fetch("10.1234/abc")
    assert res.source == "crossref" and "semantic_scholar" in res.errors


def test_custom_source_order_and_unknown_source():
    session, _, client = make({"crossref": [CROSSREF(LONG)]})
    res = AbstractFetcher(sources=["crossref"], client=client).fetch("10.1234/abc")
    assert res.source == "crossref" and session.hosts() == ["api.crossref.org"]
    with pytest.raises(ValueError):
        AbstractFetcher(sources=["google_scholar"], client=client)


def test_missing_doi():
    session, _, client = make({})
    res = AbstractFetcher(client=client).fetch("no identifier here")
    assert res.status == "no_doi" and res.source == "no_doi" and session.calls == []


# ---------------------------------------------------------------- HTTP behaviour
def test_retry_after_on_429_then_success():
    session, sleeps, client = make({"semantic": [FakeResponse(429, headers={"Retry-After": "7"}), S2()]})
    res = AbstractFetcher(sources=["semantic_scholar"], client=client).fetch("10.1234/abc")
    assert res.status == "found" and 7.0 in sleeps and len(session.calls) == 2


def test_exponential_backoff_and_giving_up():
    session, sleeps, client = make({"semantic": [FakeResponse(503)]}, max_retries=3)
    res = AbstractFetcher(sources=["semantic_scholar"], client=client).fetch("10.1234/abc")
    assert res.status == "error" and len(session.calls) == 4
    assert sleeps == [1.0, 2.0, 4.0, 8.0]


def test_network_exception_is_retried():
    session, _, client = make({"semantic": [requests.ConnectionError("boom"), S2()]})
    assert AbstractFetcher(sources=["semantic_scholar"], client=client).fetch("10.1234/abc").status == "found"


def test_rate_limit_gap_and_user_agent():
    t = [0.0]
    sleeps = []
    session = FakeSession({"semantic": [FakeResponse(404)], "crossref": [FakeResponse(404)]})
    client = PoliteClient(email="me@uni.edu", session=session, min_interval=1.0,
                          sleep=lambda s: (sleeps.append(s), t.__setitem__(0, t[0] + s)), clock=lambda: t[0])
    AbstractFetcher(sources=["semantic_scholar", "crossref"], client=client).fetch("10.1234/abc")
    assert sleeps == [1.0]                      # second request waited the full gap
    assert "mailto:me@uni.edu" in client.user_agent


def test_doi_is_url_encoded():
    session, _, client = make({"semantic": [S2()]})
    AbstractFetcher(sources=["semantic_scholar"], client=client).fetch("10.1002/(sici)1097-0266(199805)19:5<413::aid-smj>3.0.co;2-q")
    assert "<" not in session.calls[0] and "%3C" in session.calls[0]


# ---------------------------------------------------------------- cache
def test_cache_prevents_repeat_requests_and_survives_restart(tmp_path):
    cache = str(tmp_path / "c.jsonl")
    session, _, client = make({"semantic": [S2()]})
    AbstractFetcher(cache_path=cache, client=client).fetch("10.1234/abc")
    session2, _, client2 = make({"semantic": [S2()]})
    res = AbstractFetcher(cache_path=cache, client=client2).fetch("10.1234/ABC")    # new object, different case
    assert res.status == "found" and session2.calls == []


def test_cache_tolerates_truncated_line_and_retry_flag(tmp_path):
    cache = tmp_path / "c.jsonl"
    session, _, client = make({"semantic": [FakeResponse(404)], "crossref": [FakeResponse(404)], "openalex": [FakeResponse(404)]})
    AbstractFetcher(cache_path=str(cache), client=client).fetch("10.1234/abc")
    with open(cache, "a") as fh:
        fh.write('{"doi": "10.99')                    # simulated crash mid-write
    n = len(session.calls)
    f = AbstractFetcher(cache_path=str(cache), client=client)
    f.fetch("10.1234/abc")
    assert len(session.calls) == n                    # not_found stays cached by default
    session.routes["semantic"] = [S2()]
    res = AbstractFetcher(cache_path=str(cache), client=client, retry_not_found=True).fetch("10.1234/abc")
    assert res.status == "found"


# ---------------------------------------------------------------- dataframe + report
def test_dataframe_end_to_end():
    def route(url, params):
        return S2() if "abc" in url else FakeResponse(404)
    session, _, client = make({"semantic": route, "crossref": [FakeResponse(404)], "openalex": [FakeResponse(404)]})
    df = pd.DataFrame({"Title": list("ABCD"),
                       "DOI": ["10.1234/abc", None, "", "10.1234/zzz"],
                       "URL": ["", "https://doi.org/10.1234/abc", "", ""]})
    out = AbstractFetcher(client=client).fetch_dataframe(df, "DOI", ["URL"])
    assert list(out["Abstract_Source"]) == ["semantic_scholar", "semantic_scholar", "no_doi", "not_found"]
    assert out["Abstract"].notna().tolist() == [True, True, False, False]
    assert sum("abc" in c and "semantic" in c for c in session.calls) == 1        # duplicate DOI fetched once
    assert len(df.columns) == 3                                                    # input not modified
    rep = coverage_report(out)
    assert rep.loc["semantic_scholar", "n"] == 2 and rep["share"].sum() == pytest.approx(1.0, abs=0.01)


# ---------------------------------------------------------------- CLI
def test_cli_file_roundtrip(tmp_path, capsys):
    src = tmp_path / "papers.csv"
    pd.DataFrame({"Title": ["x", "y"], "DOI": ["10.1234/abc", ""]}).to_csv(src, index=False, encoding="cp1252")
    _, _, client = make({"semantic": [S2()]})

    def factory(**kw):
        kw.pop("min_interval")
        return AbstractFetcher(client=client, **kw)
    out = tmp_path / "o.csv"
    code = main([str(src), "-o", str(out), "--cache", ""], fetcher_factory=factory)
    assert code == 0
    res = pd.read_csv(out, encoding="utf-8-sig")
    assert res.loc[0, "Abstract_Source"] == "semantic_scholar" and res.loc[1, "Abstract_Source"] == "no_doi"
    assert "Abstracts retrieved: 1 / 2" in capsys.readouterr().out


def test_cli_single_doi_and_errors(tmp_path, capsys):
    _, _, client = make({"semantic": [S2()]})
    factory = lambda **kw: AbstractFetcher(client=client, **{k: v for k, v in kw.items() if k != "min_interval"})
    assert main(["--doi", "10.1234/abc", "--cache", ""], fetcher_factory=factory) == 0
    assert "[semantic_scholar]" in capsys.readouterr().out
    assert main([], fetcher_factory=factory) == 2
    bad = tmp_path / "b.csv"
    pd.DataFrame({"x": [1]}).to_csv(bad, index=False)
    assert main([str(bad), "--cache", ""], fetcher_factory=factory) == 2


# ---------------------------------------------------------------- outages
def test_outage_is_not_cached_and_aborts_fast(tmp_path):
    cache = tmp_path / "c.jsonl"
    session, _, client = make({"semantic": [FakeResponse(403)], "crossref": [FakeResponse(403)], "openalex": [FakeResponse(403)]})
    f = AbstractFetcher(cache_path=str(cache), client=client, abort_after_errors=3)
    dois = [f"10.1234/p{i}" for i in range(20)]
    with pytest.raises(ConnectionError, match="3 DOIs in a row"):
        f.fetch_many(dois)
    assert len(session.calls) == 9 and not cache.exists()     # 3 DOIs x 3 sources; nothing poisoned the cache


def test_success_resets_error_streak():
    def route(url, params):
        return S2() if "ok" in url else FakeResponse(403)
    _, _, client = make({"semantic": route, "crossref": [FakeResponse(403)], "openalex": [FakeResponse(403)]})
    f = AbstractFetcher(client=client, abort_after_errors=3)
    out = f.fetch_many(["10.1234/bad1", "10.1234/bad2", "10.1234/ok1", "10.1234/bad3", "10.1234/bad4"])
    assert [r.status for r in out] == ["error", "error", "found", "error", "error"]


def test_cli_reports_outage(capsys):
    _, _, client = make({"semantic": [FakeResponse(403)], "crossref": [FakeResponse(403)], "openalex": [FakeResponse(403)]})
    factory = lambda **kw: AbstractFetcher(client=client, **{k: v for k, v in kw.items() if k != "min_interval"})
    assert main(["--doi", "10.1234/abc", "--cache", ""], fetcher_factory=factory) == 3
    assert "every source failed" in capsys.readouterr().err
