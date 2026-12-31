"""SQLite persistence and deduplication for job_researcher."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List

from .models import ScoredJob

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS seen_jobs (
    job_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    track TEXT NOT NULL,
    score INTEGER NOT NULL,
    location TEXT,
    url TEXT NOT NULL,
    published_at TEXT,
    reasons_json TEXT,
    red_flags_json TEXT,
    first_seen_at TEXT NOT NULL
);
"""


class JobStore:
    """Tracks previously surfaced jobs so every run outputs only net-new matches."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.execute(SCHEMA_SQL)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "JobStore":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def filter_and_save_new(self, scored_jobs: Iterable[ScoredJob]) -> List[ScoredJob]:
        """Insert unseen jobs and return only the newly discovered ones."""
        now_iso = datetime.now(timezone.utc).isoformat()
        new_jobs: List[ScoredJob] = []
        cur = self._conn.cursor()

        for item in scored_jobs:
            cur.execute("SELECT 1 FROM seen_jobs WHERE job_id = ?", (item.job.job_id,))
            if cur.fetchone() is not None:
                continue
            cur.execute(
                """
                INSERT INTO seen_jobs (
                    job_id, source, company, title, track, score,
                    location, url, published_at, reasons_json, red_flags_json, first_seen_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.job.job_id,
                    item.job.source,
                    item.job.company,
                    item.job.title,
                    item.track,
                    item.score,
                    item.job.location,
                    item.job.url,
                    item.job.published_at.isoformat() if item.job.published_at else "",
                    json.dumps(item.reasons, ensure_ascii=False),
                    json.dumps(item.red_flags, ensure_ascii=False),
                    now_iso,
                ),
            )
            new_jobs.append(item)

        self._conn.commit()
        return new_jobs

    def count_all(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) FROM seen_jobs").fetchone()
        return int(row[0]) if row else 0
