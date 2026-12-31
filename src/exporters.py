"""Export scored job shortlists to CSV, Markdown digest, and Google Sheets rows."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List

from .models import ScoredJob

CSV_HEADERS = [
    "Date Found",
    "Score",
    "Track",
    "Company",
    "Role",
    "Location",
    "Published",
    "Why Matched",
    "Red Flags",
    "Link",
    "Status",
    "CV Version",
    "Referral / HR Contact",
]


def to_tracker_rows(scored_jobs: Iterable[ScoredJob]) -> List[List[str]]:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    rows: List[List[str]] = []
    for item in scored_jobs:
        pub = item.job.published_at.strftime("%Y-%m-%d") if item.job.published_at else "Unknown"
        cv_ver = "CV #2 (Tech Intern)" if "Intern" in item.track else "CV #1 (HealthTech BA)"
        rows.append(
            [
                today,
                str(item.score),
                item.track,
                item.job.company,
                item.job.title,
                item.job.location,
                pub,
                "; ".join(item.reasons),
                "; ".join(item.red_flags) if item.red_flags else "None",
                item.job.url,
                "New",
                cv_ver,
                "",
            ]
        )
    return rows


def export_csv(scored_jobs: Iterable[ScoredJob], out_path: str | Path) -> Path:
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = to_tracker_rows(scored_jobs)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(CSV_HEADERS)
        writer.writerows(rows)
    return path


def export_json_rows(scored_jobs: Iterable[ScoredJob], out_path: str | Path) -> Path:
    """Export 2D JSON array ready for Google Sheets append."""
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = to_tracker_rows(scored_jobs)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def export_markdown_digest(scored_jobs: List[ScoredJob], out_path: str | Path, errors: List[str] | None = None) -> Path:
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [f"# Job Researcher Digest ({today})", ""]
    if not scored_jobs:
        lines.append("No new matching vacancies found in this run.")
    else:
        lines.append(f"Found **{len(scored_jobs)}** new matching vacancies:")
        lines.append("")
        lines.append("| Score | Track | Company | Role | Location | Published | Red Flags | Link |")
        lines.append("|---:|---|---|---|---|---|---|---|")
        for item in scored_jobs:
            pub = item.job.published_at.strftime("%Y-%m-%d") if item.job.published_at else "?"
            flags = "; ".join(item.red_flags) if item.red_flags else "—"
            lines.append(
                f"| **{item.score}** | {item.track} | {item.job.company} | "
                f"{item.job.title} | {item.job.location} | {pub} | {flags} | [Apply]({item.job.url}) |"
            )
    if errors:
        lines.extend(["", "## Fetch Notes (non-fatal)", ""])
        for err in errors[:15]:
            lines.append(f"- `{err}`")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
