"""Command line: ``python -m abstract_fetcher input.csv -o output.csv --email you@university.edu``."""
from __future__ import annotations

import argparse
import sys

from .fetcher import AbstractFetcher, coverage_report, read_table
from .sources import DEFAULT_ORDER, REGISTRY


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="abstract_fetcher", description="Add abstracts to a CSV of papers, using DOIs.")
    p.add_argument("input", nargs="?", help="CSV file with a DOI column (and/or URL columns containing DOIs)")
    p.add_argument("-o", "--output", help="output CSV (default: <input>_with_abstracts.csv)")
    p.add_argument("--doi", help="look up a single DOI and print the abstract instead of reading a file")
    p.add_argument("--doi-column", default="DOI", help="name of the DOI column (default: DOI)")
    p.add_argument("--url-column", action="append", default=[],
                   help="column whose URLs may contain a DOI (repeatable); used when the DOI cell is empty")
    p.add_argument("--email", help="contact address for the User-Agent (recommended by Crossref and OpenAlex)")
    p.add_argument("--sources", default=",".join(DEFAULT_ORDER),
                   help=f"comma-separated, in order of preference; choose from {', '.join(sorted(REGISTRY))}")
    p.add_argument("--cache", default=".abstract_cache.jsonl", help="resumable cache file ('' to disable)")
    p.add_argument("--retry-not-found", action="store_true", help="retry DOIs the cache lists as not found")
    p.add_argument("--s2-api-key", help="optional Semantic Scholar API key (raises the rate limit)")
    p.add_argument("--delay", type=float, default=0.5, help="minimum seconds between requests (default 0.5)")
    return p


def main(argv=None, fetcher_factory=AbstractFetcher) -> int:
    args = build_parser().parse_args(argv)
    if not args.input and not args.doi:
        print("give an input CSV or --doi", file=sys.stderr)
        return 2
    fetcher = fetcher_factory(sources=[s.strip() for s in args.sources.split(",") if s.strip()], email=args.email,
                              cache_path=args.cache or None, retry_not_found=args.retry_not_found,
                              s2_api_key=args.s2_api_key, min_interval=args.delay)
    if args.doi:
        res = fetcher.fetch(args.doi)
        if res.status == "error":
            print("every source failed: " + "; ".join(f"{k}: {v}" for k, v in res.errors.items()), file=sys.stderr)
            return 3
        print(f"[{res.source}] {res.abstract or '(no abstract found)'}")
        return 0 if res.abstract else 1

    df = read_table(args.input)
    if args.doi_column not in df.columns and not args.url_column:
        print(f"column '{args.doi_column}' not found; columns are: {list(df.columns)}", file=sys.stderr)
        return 2
    try:
        out = fetcher.fetch_dataframe(df, args.doi_column if args.doi_column in df.columns else None,
                                      args.url_column, progress=True)
    except ConnectionError as exc:
        print(f"\nStopped: {exc}", file=sys.stderr)
        return 3
    path = args.output or args.input.rsplit(".", 1)[0] + "_with_abstracts.csv"
    out.to_csv(path, index=False, encoding="utf-8-sig")
    rep = coverage_report(out)
    got = int(out["Abstract"].notna().sum())
    print(f"\nSaved {path}\nAbstracts retrieved: {got} / {len(out)}\n{rep.to_string()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
