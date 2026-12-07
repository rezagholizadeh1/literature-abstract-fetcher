# Literature Abstract Fetcher

[![tests](https://github.com/rezagholizadeh1/literature-abstract-fetcher/actions/workflows/ci.yml/badge.svg)](https://github.com/rezagholizadeh1/literature-abstract-fetcher/actions)

A small, careful tool that takes a CSV exported from a library database (titles, authors, DOIs) and adds the **abstract** of every paper, using open scholarly APIs. It is the first step of a systematic literature review or a text-mining study of a journal corpus: you need the abstracts before you can code, classify or topic-model them.

```text
papers.csv  ──►  Semantic Scholar ──► Crossref ──► OpenAlex  ──►  papers_with_abstracts.csv
(DOI / URL)       first usable abstract wins; its source is recorded in `Abstract_Source`
```

## Why it is built this way

Database exports often have a DOI but no abstract, and the three open APIs cover different papers in different formats. The design choices follow from that:

| Problem | What the tool does |
|---|---|
| No single API has every abstract | Tries Semantic Scholar, then Crossref, then OpenAlex, and keeps the **first usable** one |
| Formats differ | Crossref returns JATS XML (tags removed, entities decoded); OpenAlex returns an inverted index (word → positions), which is rebuilt into text |
| Placeholders like "N/A" or a bare title | Anything under 40 characters is rejected, so it falls through to the next source |
| Provenance matters in a review | Every row gets `Abstract_Source` (`semantic_scholar`, `crossref`, `openalex`, `not_found`, `no_doi`, `error`) |
| DOIs arrive messy | Pulled from the DOI column, or from any URL column; `https://doi.org/...`, trailing punctuation and case are normalised; old Wiley DOIs containing `<` and `>` survive intact |
| Long jobs get interrupted | Each result is appended to a JSONL cache immediately, so a re-run resumes and never repeats a request; a half-written last line after a crash is tolerated |
| Rate limits | Minimum gap between requests, exponential backoff, `Retry-After` honoured on 429s |
| Network down | If every source fails for 3 DOIs in a row the run stops with a clear message instead of working through hundreds of rows; outages are **not** cached, so they cannot be mistaken for "no abstract exists" |
| Politeness | A descriptive User-Agent with your email (Crossref and OpenAlex ask for this and give such requests a more reliable pool) |

Only documented APIs are used. There is deliberately no page scraping and no browser impersonation.

## Quick start

```bash
git clone https://github.com/rezagholizadeh1/literature-abstract-fetcher.git
cd literature-abstract-fetcher
pip install -r requirements.txt

# a whole file
python -m abstract_fetcher data/sample_papers.csv -o papers_with_abstracts.csv --email you@university.edu

# a single DOI
python -m abstract_fetcher --doi 10.1177/002224378101800104
```

`data/sample_papers.csv` has five rows that exercise the main cases: a DOI column, a DOI hidden in a URL column, and a row with no DOI at all.

Useful options: `--url-column "Article URL"` (repeatable), `--doi-column`, `--sources crossref,openalex`, `--delay 1.0`, `--retry-not-found`, `--s2-api-key KEY`, `--cache ""` to disable the cache. Run `python -m abstract_fetcher --help` for all of them.

The command ends with a coverage summary, for example:

```text
Abstracts retrieved: 229 / 245
                  n  share
semantic_scholar  229  0.935
not_found          16  0.065
```

(That is what a real run of the original script gave on a 245-paper journal export; Semantic Scholar alone covered almost all of it.)

### As a library

```python
import pandas as pd
from abstract_fetcher import AbstractFetcher, coverage_report

df = pd.read_csv("papers.csv")
fetcher = AbstractFetcher(email="you@university.edu", cache_path=".abstract_cache.jsonl")
out = fetcher.fetch_dataframe(df, doi_column="DOI", url_columns=["Article URL"], progress=True)
print(coverage_report(out))
out.to_csv("papers_with_abstracts.csv", index=False, encoding="utf-8-sig")
```

## Tests

```bash
pytest -q        # 25 tests, no network needed
```

The tests drive the whole pipeline through a fake HTTP session (`tests/fakes.py`): fallback order and source labelling, JATS cleaning, inverted-index reconstruction, URL-encoding of unusual DOIs, 429 handling with `Retry-After`, exponential backoff and giving up, network exceptions, rate-limit spacing, cache resume (including a truncated line), duplicate DOIs fetched once, outage handling, and the CLI end to end.

> **What has and has not been verified.** The logic above is tested against simulated API responses. The response shapes follow each API's documentation, but the tool was written in an environment without outside network access, so the live endpoints were not called from this code. If an API changes its format, the failure will be local to one class in `abstract_fetcher/sources.py`.

## Limits

* **Coverage is not complete.** Some publishers do not deposit abstracts with Crossref, and some papers are missing from all three indexes. Those rows are labelled `not_found`, never silently blank.
* **Retrieved text may differ from the published abstract** (for example a structured abstract flattened to one paragraph).
* **Copyright.** Abstracts belong to their publishers. Use the output for your own analysis and do not republish it; this repository ships no abstract data, which is why `.gitignore` excludes `*_with_abstracts.csv`.
* The tool needs a DOI. Papers without one are labelled `no_doi`.
* Requests are sequential on purpose; at the default 0.5 s gap, a few hundred papers take a few minutes.

## Layout

```text
abstract_fetcher/
  cleaning.py   DOI normalisation, JATS/HTML stripping, inverted-index rebuild
  http.py       polite HTTP client: User-Agent, spacing, retry/backoff
  sources.py    SemanticScholar, Crossref, OpenAlex (one class each)
  fetcher.py    AbstractFetcher: fallback chain, cache, dataframe interface, coverage report
  cli.py        command line
tests/          fake session + 25 tests
data/           sample_papers.csv (five example rows)
```

## License

MIT. See `LICENSE`.
