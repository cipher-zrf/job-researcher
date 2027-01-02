"""CLI entry point for job-researcher."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import List

from .exporters import export_csv, export_json_rows, export_markdown_digest
from .fetchers import fetch_all_live, healthy_ats_boards, load_fixture_jobs
from .notifiers import send_telegram_digest, send_to_sheets_webhook
from .scorer import score_jobs
from .storage import JobStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="job-researcher",
        description="ToS-safe public vacancy researcher & multi-track scorer for HealthTech BA & Python Intern roles.",
    )
    parser.add_argument("--config", default="config.json", help="Path to config.json")
    parser.add_argument("--db", default="data/jobs.db", help="Path to SQLite deduplication DB")
    parser.add_argument("--out-dir", default="output", help="Directory for CSV, JSON, and Markdown digests")
    parser.add_argument("--days", type=int, default=None, help="Override max_age_days freshness window")
    parser.add_argument("--min-score", type=int, default=None, help="Override minimum match score (0-100)")
    parser.add_argument("--fixtures", default=None, help="Optional local fixture JSON (runs offline without network)")
    parser.add_argument("--no-dedup", action="store_true", help="Do not skip previously seen jobs")
    parser.add_argument(
        "--notify-sheets",
        action="store_true",
        help="POST new rows to Google Sheets via SHEETS_WEBHOOK_URL env var",
    )
    parser.add_argument(
        "--notify-telegram",
        action="store_true",
        help="Send digest to Telegram via TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID env vars",
    )
    parser.add_argument(
        "--notify-all",
        action="store_true",
        help="Trigger whichever of Sheets webhook / Telegram env vars are configured",
    )
    parser.add_argument("--telegram-max", type=int, default=10, help="Max jobs included in Telegram digest")
    parser.add_argument(
        "--notify-empty",
        action="store_true",
        help="Send Telegram notification even when 0 new jobs are found",
    )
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

    # Optional Combo Delivery (Google Sheets Webhook + Telegram)
    want_sheets = args.notify_sheets or args.notify_all
    want_telegram = args.notify_telegram or args.notify_all

    if want_sheets:
        webhook_url = os.environ.get("SHEETS_WEBHOOK_URL", "").strip()
        webhook_secret = os.environ.get("SHEETS_WEBHOOK_SECRET", "").strip()
        if webhook_url:
            active_urls = None
            healthy_boards = None
            if not args.fixtures and raw_jobs:
                active_urls = sorted({j.url.strip() for j in raw_jobs if j.url and j.url.strip()})
                healthy_boards = healthy_ats_boards(config, errors)
            try:
                res = send_to_sheets_webhook(
                    new_jobs,
                    webhook_url,
                    secret=webhook_secret,
                    active_urls=active_urls,
                    healthy_ats_boards=healthy_boards,
                    expire_new_after_days=int(config.get("expire_new_after_days", 21)),
                )
                ok = bool(res.get("ok"))
                appended = res.get("appended", res.get("sent", 0)) if ok else 0
                err_msg = res.get("error")
                if ok:
                    extra_parts: List[str] = []
                    for key in ("skipped_duplicates", "marked_closed", "marked_expired"):
                        if res.get(key):
                            extra_parts.append(f"{key}={res[key]}")
                    extra = (" " + " ".join(extra_parts)) if extra_parts else ""
                    print(f"Sheets webhook: ok=True appended={appended}{extra}")
                else:
                    detail = f" error={err_msg}" if err_msg else ""
                    print(f"Sheets webhook: ok=False appended=0{detail}", file=sys.stderr)
            except Exception as exc:
                print(f"Sheets webhook error (non-fatal): {exc}", file=sys.stderr)
        elif args.notify_sheets:
            print("Sheets webhook skipped: SHEETS_WEBHOOK_URL env var is not set.", file=sys.stderr)

    if want_telegram:
        bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        if bot_token and chat_id:
            try:
                res = send_telegram_digest(
                    new_jobs,
                    bot_token=bot_token,
                    chat_id=chat_id,
                    max_items=args.telegram_max,
                    notify_empty=args.notify_empty,
                )
                status = "skipped (0 new)" if res.get("skipped") else f"ok={res.get('ok')}"
                print(f"Telegram digest: {status}")
            except Exception as exc:
                print(f"Telegram digest error (non-fatal): {exc}", file=sys.stderr)
        elif args.notify_telegram:
            print(
                "Telegram digest skipped: TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not set.",
                file=sys.stderr,
            )

    return 0


if __name__ == "__main__":
    sys.exit(main())
