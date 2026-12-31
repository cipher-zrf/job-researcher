"""Unit and integration tests for job_researcher."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from src.exporters import export_csv, export_json_rows, export_markdown_digest
from src.fetchers import (
    load_fixture_jobs,
    parse_ashby_payload,
    parse_greenhouse_payload,
    parse_lever_payload,
    parse_rss_xml,
)
from src.scorer import score_jobs
from src.storage import JobStore

ROOT = Path(__file__).resolve().parent.parent


class JobResearcherPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        self.now = datetime(2026, 12, 30, 18, 0, tzinfo=timezone.utc)

    def test_scoring_and_freshness_filters(self) -> None:
        jobs = load_fixture_jobs(str(ROOT / "tests/fixtures/sample_jobs.json"))
        scored = score_jobs(jobs, self.config, now=self.now)

        # Expect exactly the 3 fresh positive matches (sales, senior staff, and stale >7d filtered out)
        ids = [s.job.job_id for s in scored]
        self.assertEqual(set(ids), {"fix_001", "fix_002", "fix_003"})
        self.assertTrue(all(s.score >= 50 for s in scored))

        tracks = {s.job.job_id: s.track for s in scored}
        self.assertEqual(tracks["fix_001"], "HealthTech BA / Product Ops")
        self.assertEqual(tracks["fix_002"], "Python / Tech Intern")
        self.assertEqual(tracks["fix_003"], "Clinical / AI Health Eval")

    def test_sqlite_deduplication(self) -> None:
        jobs = load_fixture_jobs(str(ROOT / "tests/fixtures/sample_jobs.json"))
        scored = score_jobs(jobs, self.config, now=self.now)
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "jobs.db"
            with JobStore(db_path) as store:
                first_run = store.filter_and_save_new(scored)
                second_run = store.filter_and_save_new(scored)
                self.assertEqual(len(first_run), 3)
                self.assertEqual(len(second_run), 0)
                self.assertEqual(store.count_all(), 3)

    def test_exporters(self) -> None:
        jobs = load_fixture_jobs(str(ROOT / "tests/fixtures/sample_jobs.json"))
        scored = score_jobs(jobs, self.config, now=self.now)
        with tempfile.TemporaryDirectory() as tmp:
            csv_p = export_csv(scored, Path(tmp) / "shortlist.csv")
            json_p = export_json_rows(scored, Path(tmp) / "sheets_rows.json")
            md_p = export_markdown_digest(scored, Path(tmp) / "digest.md")
            self.assertIn("Function Health", csv_p.read_text(encoding="utf-8"))
            self.assertEqual(len(json.loads(json_p.read_text(encoding="utf-8"))), 3)
            self.assertIn("Python & Automation Intern", md_p.read_text(encoding="utf-8"))

    def test_source_parsers(self) -> None:
        gh = parse_greenhouse_payload(
            "whoop",
            {
                "jobs": [
                    {
                        "id": 101,
                        "title": "Product Analyst",
                        "location": {"name": "Remote"},
                        "absolute_url": "https://boards.greenhouse.io/whoop/jobs/101",
                        "updated_at": "2026-12-29T10:00:00Z",
                        "content": "<p>HealthTech analytics with Python</p>",
                    }
                ]
            },
        )
        self.assertEqual(len(gh), 1)
        self.assertTrue(gh[0].remote_hint)

        lv = parse_lever_payload(
            "flo",
            [
                {
                    "id": "abc",
                    "text": "Junior Python Intern",
                    "workplaceType": "remote",
                    "categories": {"location": "Europe"},
                    "hostedUrl": "https://jobs.lever.co/flo/abc",
                    "createdAt": 1798500000000,
                    "descriptionPlain": "Python internship",
                }
            ],
        )
        self.assertEqual(len(lv), 1)
        self.assertTrue(lv[0].remote_hint)

        ash = parse_ashby_payload(
            "levels",
            {
                "jobs": [
                    {
                        "id": "z1",
                        "title": "Clinical Operations Analyst",
                        "location": "Remote",
                        "isRemote": True,
                        "jobUrl": "https://jobs.ashbyhq.com/levels/z1",
                        "publishedAt": "2026-12-29T10:00:00Z",
                        "descriptionPlain": "Metabolic health biomarkers",
                    }
                ]
            },
        )
        self.assertEqual(len(ash), 1)

        rss = parse_rss_xml(
            "djinni",
            """<rss><channel><item>
            <title>Trainee Python Developer at MedTechCo</title>
            <link>https://djinni.co/jobs/1</link>
            <description>Remote entry-level Python role</description>
            <pubDate>Mon, 29 Dec 2026 10:00:00 GMT</pubDate>
            </item></channel></rss>""",
        )
        self.assertEqual(len(rss), 1)
        self.assertEqual(rss[0].company, "MedTechCo")


if __name__ == "__main__":
    unittest.main()
