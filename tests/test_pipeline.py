"""Unit and integration tests for job-researcher."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.exporters import export_csv, export_json_rows, export_markdown_digest
from src.fetchers import (
    healthy_ats_boards,
    load_fixture_jobs,
    parse_ashby_payload,
    parse_greenhouse_payload,
    parse_lever_payload,
    parse_rss_xml,
)
from src.main import main as cli_main
from src.models import Job, ScoredJob
from src.notifiers import (
    TELEGRAM_MAX_LEN,
    format_telegram_message,
    send_telegram_digest,
    send_to_sheets_webhook,
)
from src.scorer import score_jobs
from src.storage import JobStore

ROOT = Path(__file__).resolve().parent.parent


def _fake_http_response(payload: dict) -> MagicMock:
    resp = MagicMock()
    resp.read.return_value = json.dumps(payload).encode("utf-8")
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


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
        self.assertEqual(rss[0].location, "Remote / Ukraine")
        self.assertTrue(rss[0].remote_hint)

        rss_onsite = parse_rss_xml(
            "djinni",
            """<rss><channel><item>
            <title>Trainee / Junior Python Developer (on-site)</title>
            <link>https://djinni.co/jobs/2</link>
            <description>Office role in Kyiv</description>
            <pubDate>Mon, 29 Dec 2026 10:00:00 GMT</pubDate>
            </item></channel></rss>""",
        )
        self.assertEqual(len(rss_onsite), 1)
        self.assertEqual(rss_onsite[0].location, "Ukraine (On-site)")
        self.assertFalse(rss_onsite[0].remote_hint)

    def test_word_boundaries_benefits_noise_and_title_exclusions(self) -> None:
        noisy_jobs = [
            # 'Ukraine' must NOT trigger 'ai', and 'medical insurance' must NOT trigger 'medical'
            Job(
                job_id="noise_1",
                source="djinni_ba",
                company="GenericFinTech",
                title="Middle Business Analyst",
                location="Remote / Ukraine",
                url="https://example.com/middle-ba",
                published_at=self.now,
                description="Collaborate with senior developers. Benefits include medical insurance and paid medical leave.",
                remote_hint=True,
            ),
            # Title exclusions must filter out Director, Lead, BAS, and (on-site)
            Job(
                job_id="excl_director",
                source="ashby",
                company="Superpower",
                title="Medical Director",
                location="San Francisco, CA",
                url="https://example.com/director",
                published_at=self.now,
                description="Preventive longevity clinical leadership with AI.",
                remote_hint=False,
            ),
            Job(
                job_id="excl_bas",
                source="djinni_ba",
                company="ERPShop",
                title="Business Analyst BAS",
                location="Remote / Ukraine",
                url="https://example.com/bas",
                published_at=self.now,
                description="1C / BAS accounting migration.",
                remote_hint=True,
            ),
            Job(
                job_id="excl_internal",
                source="ashby",
                company="Linear",
                title="Internal Communications Specialist",
                location="Remote",
                url="https://example.com/internal",
                published_at=self.now,
                description="Not an internship!",
                remote_hint=True,
            ),
            # On-site Trainee Python role with BOTH 'on-site' and 'in-office' must only penalize once (-15)
            Job(
                job_id="onsite_trainee",
                source="djinni_python_intern",
                company="djinni_python_intern",
                title="Trainee / Junior Python Developer (on-site)",
                location="Ukraine (On-site)",
                url="https://djinni.co/jobs/794025-trainee-junior-python-developer-on-site/",
                published_at=self.now,
                description="Python and SQL in-office internship in Ukraine.",
                remote_hint=False,
            ),
            # AI Automation Python role must match Python / Tech Intern
            Job(
                job_id="ai_auto_py",
                source="djinni_python_1y",
                company="djinni_python_1y",
                title="Junior AI Automation Engineer (Python, Claude Code)",
                location="Remote / Ukraine",
                url="https://djinni.co/jobs/example-ai-auto/",
                published_at=self.now,
                description="Build Python AI agents and automation workflows.",
                remote_hint=True,
            ),
            # Software QA Automation must be excluded
            Job(
                job_id="excl_qa",
                source="djinni_python_1y",
                company="djinni_python_1y",
                title="Junior QA Automation Engineer (Python)",
                location="Remote / Ukraine",
                url="https://djinni.co/jobs/example-qa/",
                published_at=self.now,
                description="Selenium and pytest QA testing.",
                remote_hint=True,
            ),
        ]
        scored = score_jobs(noisy_jobs, self.config, now=self.now)
        by_id = {s.job.job_id: s for s in scored}
        self.assertEqual(set(by_id.keys()), {"noise_1", "onsite_trainee", "ai_auto_py"})
        joined_reasons = " ".join(by_id["noise_1"].reasons)
        self.assertNotIn("ai(+", joined_reasons)
        self.assertNotIn("medical(+", joined_reasons)
        # 'senior developers' in body must not falsely penalize a Middle BA
        self.assertEqual(by_id["noise_1"].red_flags, [])
        # On-site trainee stays visible with ONLY ONE onsite penalty (-15, not -30)
        onsite_flags = " ".join(by_id["onsite_trainee"].red_flags)
        self.assertIn("on-site(-15)", onsite_flags)
        self.assertNotIn("in-office(-15)", onsite_flags)
        self.assertEqual(by_id["ai_auto_py"].track, "Python / Tech Intern")

    def test_telegram_formatting_escaping_and_cap(self) -> None:
        special_job = ScoredJob(
            job=Job(
                job_id="esc_1",
                source="ashby",
                company="A & B <MedTech>",
                title="BA & Python <Intern>",
                location="Remote",
                url="https://example.com/job?a=1&b=2",
                published_at=self.now,
            ),
            track="Python / Tech Intern",
            score=88,
            reasons=["Title match"],
            red_flags=["Check <C1>"],
        )
        msg = format_telegram_message([special_job])
        self.assertIn("A &amp; B &lt;MedTech&gt;", msg)
        self.assertIn("BA &amp; Python &lt;Intern&gt;", msg)
        self.assertIn("a=1&amp;b=2", msg)
        self.assertLessEqual(len(msg), TELEGRAM_MAX_LEN)

        # Ensure empty list skips sending unless notify_empty=True
        with patch("src.notifiers.urllib.request.urlopen") as mock_open:
            res = send_telegram_digest([], bot_token="tok", chat_id="123")
            self.assertTrue(res.get("skipped"))
            mock_open.assert_not_called()

    def test_sheets_webhook_and_telegram_http(self) -> None:
        jobs = load_fixture_jobs(str(ROOT / "tests/fixtures/sample_jobs.json"))
        scored = score_jobs(jobs, self.config, now=self.now)

        with patch("src.notifiers.urllib.request.urlopen") as mock_open:
            mock_open.return_value = _fake_http_response({"ok": True, "appended": 3})
            res = send_to_sheets_webhook(scored, "https://script.google.com/macros/s/fake/exec", secret="s3cr3t")
            self.assertTrue(res["ok"])
            self.assertEqual(res["appended"], 3)
            sent_req = mock_open.call_args[0][0]
            sent_body = json.loads(sent_req.data.decode("utf-8"))
            self.assertEqual(sent_body["secret"], "s3cr3t")
            self.assertEqual(len(sent_body["rows"]), 3)
            self.assertEqual(len(sent_body["rows"][0]), 13)

        with patch("src.notifiers.urllib.request.urlopen") as mock_open:
            mock_open.return_value = _fake_http_response(
                {"ok": True, "appended": 0, "marked_closed": 2, "marked_expired": 1}
            )
            res = send_to_sheets_webhook(
                [],
                "https://script.google.com/macros/s/fake/exec",
                secret="s3cr3t",
                active_urls=["https://jobs.ashbyhq.com/whoop/1"],
                healthy_ats_boards=["whoop", "oura"],
                expire_new_after_days=21,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["marked_closed"], 2)
            sent_req = mock_open.call_args[0][0]
            sent_body = json.loads(sent_req.data.decode("utf-8"))
            self.assertEqual(sent_body["rows"], [])
            self.assertEqual(sent_body["active_urls"], ["https://jobs.ashbyhq.com/whoop/1"])
            self.assertEqual(sent_body["healthy_ats_boards"], ["whoop", "oura"])
            self.assertEqual(sent_body["expire_new_after_days"], 21)

        with patch("src.notifiers.urllib.request.urlopen") as mock_open:
            res = send_to_sheets_webhook([], "https://script.google.com/macros/s/fake/exec")
            self.assertTrue(res.get("skipped"))
            mock_open.assert_not_called()

        healthy = healthy_ats_boards(
            {
                "sources": {
                    "greenhouse_boards": ["oura", "broken_gh"],
                    "lever_boards": ["ro"],
                    "ashby_boards": ["whoop", "broken_ash"],
                }
            },
            ["greenhouse/broken_gh: HTTP 404", "ashby/broken_ash: timeout"],
        )
        self.assertEqual(healthy, ["oura", "ro", "whoop"])

        with patch("src.notifiers.urllib.request.urlopen") as mock_open:
            mock_open.return_value = _fake_http_response({"ok": True, "result": {"message_id": 42}})
            res = send_telegram_digest(scored, bot_token="FAKE_TOKEN", chat_id="999")
            self.assertTrue(res["ok"])
            sent_req = mock_open.call_args[0][0]
            self.assertIn("/botFAKE_TOKEN/sendMessage", sent_req.full_url)
            sent_body = json.loads(sent_req.data.decode("utf-8"))
            self.assertEqual(sent_body["chat_id"], "999")
            self.assertEqual(sent_body["parse_mode"], "HTML")

    def test_cli_notify_all_integration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_patch = {
                "SHEETS_WEBHOOK_URL": "https://script.google.com/macros/s/test/exec",
                "SHEETS_WEBHOOK_SECRET": "my-secret",
                "TELEGRAM_BOT_TOKEN": "123:ABC",
                "TELEGRAM_CHAT_ID": "456",
            }
            with patch.dict(os.environ, env_patch, clear=False), patch(
                "src.notifiers.urllib.request.urlopen"
            ) as mock_open:
                mock_open.return_value = _fake_http_response({"ok": True, "appended": 3})
                rc = cli_main(
                    [
                        "--config",
                        str(ROOT / "config.json"),
                        "--fixtures",
                        str(ROOT / "tests/fixtures/sample_jobs.json"),
                        "--db",
                        str(Path(tmp) / "test.db"),
                        "--out-dir",
                        str(Path(tmp) / "out"),
                        "--days",
                        "30",
                        "--notify-all",
                    ]
                )
                self.assertEqual(rc, 0)
                self.assertEqual(mock_open.call_count, 2)

    def test_cli_sheets_webhook_error_reporting(self) -> None:
        import io
        from contextlib import redirect_stderr

        with tempfile.TemporaryDirectory() as tmp:
            env_patch = {
                "SHEETS_WEBHOOK_URL": "https://script.google.com/macros/s/test/exec",
                "SHEETS_WEBHOOK_SECRET": "wrong-secret",
            }
            stderr_buf = io.StringIO()
            with patch.dict(os.environ, env_patch, clear=False), patch(
                "src.notifiers.urllib.request.urlopen"
            ) as mock_open, redirect_stderr(stderr_buf):
                mock_open.return_value = _fake_http_response({"ok": False, "error": "Unauthorized"})
                rc = cli_main(
                    [
                        "--config",
                        str(ROOT / "config.json"),
                        "--fixtures",
                        str(ROOT / "tests/fixtures/sample_jobs.json"),
                        "--db",
                        str(Path(tmp) / "test.db"),
                        "--out-dir",
                        str(Path(tmp) / "out"),
                        "--days",
                        "30",
                        "--notify-sheets",
                    ]
                )
                self.assertEqual(rc, 0)
                err_out = stderr_buf.getvalue()
                self.assertIn("ok=False", err_out)
                self.assertIn("appended=0", err_out)
                self.assertIn("Unauthorized", err_out)


if __name__ == "__main__":
    unittest.main()
