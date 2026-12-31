# job-researcher

Lightweight, ToS-safe Python + Bash CLI pipeline that monitors public career APIs and RSS feeds, filters out stale (>7 days) and mismatched listings, scores vacancies across 3 career tracks, deduplicates them in SQLite, and exports a daily shortlist for **human-in-the-loop** applications.

Built with **zero third-party dependencies** (Python 3.10+ standard library only) so it runs cleanly locally, via `cron`, or free on **GitHub Actions**.

## Architecture

```text
job-researcher/
├── config.json                     # Target boards, 3 tracks, scoring weights, red flags
├── run.sh                          # Bash entry point (+ optional Google Sheets sync)
├── src/
│   ├── models.py                   # Typed dataclasses (Job, ScoredJob)
│   ├── fetchers.py                 # Public JSON/RSS fetchers (Greenhouse, Lever, Ashby, Remotive, RSS)
│   ├── scorer.py                   # 7-day freshness gate + multi-track weighted scorer
│   ├── storage.py                  # SQLite deduplication store (data/jobs.db)
│   ├── exporters.py                # CSV, JSON (Google Sheets), and Markdown digest outputs
│   └── main.py                     # CLI argument parsing & pipeline orchestration
├── tests/
│   ├── fixtures/sample_jobs.json   # Realistic offline test payloads
│   └── test_pipeline.py            # Automated unit & integration tests
└── .github/workflows/daily_radar.yml  # Scheduled daily GitHub Actions workflow
```

## Supported Career Tracks

1. **HealthTech BA / Product Ops** — Business Analyst, Product Analyst, Product/Clinical Operations in HealthTech, Longevity, Digital Health, and Product IT.
2. **Clinical / AI Health Eval** — Clinical protocol QA, AI health evaluation, biomarker/guideline curation (written-first / async).
3. **Python / Tech Intern** — Trainee, Intern, and Entry-Level Python / Automation / QA / Bioinformatics roles in Medical IT and Product IT.

## Quick Start

```bash
# 1. Run unit tests
python3 -m unittest discover -s tests -v

# 2. Run offline demo with realistic sample fixtures
chmod +x run.sh
./run.sh --demo

# 3. Run live against all configured public APIs (on any machine with internet access)
./run.sh

# 4. Optional: append net-new rows directly to a Google Sheets job tracker
./run.sh --sheet <YOUR_SPREADSHEET_ID>
```

## Running Free 24/7 on GitHub Actions

Push this directory to a GitHub repository and enable Actions. The included `.github/workflows/daily_radar.yml` runs every morning at **07:00 UTC (09:00 Kyiv)** and publishes `output/digest.md` and `output/shortlist.csv` as workflow artifacts.
