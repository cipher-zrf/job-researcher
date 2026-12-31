"""CLI entry point for job_researcher."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List

from .exporters import export_csv, export_json_rows, export_markdown_digest
from .fetchers import fetch_all_live, load_fixture_jobs
from .scorer import score_jobs
from .storage import JobStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="job-researcher",
        description="ToS-safe public vacancy radar & multi-track scorer for HealthTech BA & Python Intern roles.",
    )
    parser.add_argument("--config", default="config.json", help="Path to config.json")
    parser.add_argument("--db", default="data/jobs.db", help="Path to SQLite deduplication DB")
    parser.add_argument("--out-dir", default="output", help="Directory for CSV, JSON, and Markdown digests")
    parser.add_argument("--days", type=int, default=None, help="Override max_age_days freshness window")
    parser.add_argument("--min-score", type=int, default=None, help="Override minimum match score (0-100)")
    parser.add_argument("--fixtures", default=None, help="Optional local fixture JSON (runs offline without network)")
    parser.add_argument("--no-dedup", action="store_true", help="Do not skip previously seen jobs")
    return parser


def main(argv: List[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    if args.days is not None:
        config["max_age_days"] = args.days
    if args.min_score is not None:
        config["min_score"] = args.min_score

    errors: List[str] = []
    if args.fixtures:
        raw_jobs = load_fixture_jobs(args.fixtures)
    else:
        raw_jobs, errors = fetch_all_live(config)

    scored = score_jobs(raw_jobs, config)

    if args.no_dedup:
        new_jobs = scored
    else:
        with JobStore(args.db) as store:
            new_jobs = store.filter_and_save_new(scored)

    out_dir = Path(args.out_dir)
    csv_path = export_csv(new_jobs, out_dir / "shortlist.csv")
    json_path = export_json_rows(new_jobs, out_dir / "sheets_rows.json")
    md_path = export_markdown_digest(new_jobs, out_dir / "digest.md", errors=errors)

    print(
        f"Fetched: {len(raw_jobs)} | Matched: {len(scored)} | New: {len(new_jobs)} | Errors: {len(errors)}"
    )
    print(f"Outputs: {csv_path}, {json_path}, {md_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
