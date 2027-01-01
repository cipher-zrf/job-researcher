# job-researcher

Lightweight, ToS-safe Python + Bash CLI pipeline that monitors public career APIs and RSS feeds, filters out stale (>7 days) and mismatched listings, scores vacancies across 3 career tracks, deduplicates them in SQLite, and delivers daily shortlists via **Google Sheets + Telegram** for **human-in-the-loop** applications.

Built with **zero third-party dependencies** (Python 3.10+ standard library only) so it runs cleanly locally, via `cron`, or free on **GitHub Actions**.

## Architecture

```text
job-researcher/
├── AGENTS.md                           # Project guide & guardrails for coding agents
├── config.json                         # Target boards, 3 tracks, scoring weights, red flags
├── run.sh                              # Portable Bash entry point (Linux + macOS Bash 3.2)
├── scripts/
│   └── apps_script_webhook.js          # Google Apps Script webhook for Sheets auto-append
├── src/
│   ├── models.py                       # Typed dataclasses (Job, ScoredJob)
│   ├── fetchers.py                     # Public JSON/RSS fetchers (Greenhouse, Lever, Ashby, Remotive, RSS)
│   ├── scorer.py                       # 7-day freshness gate + multi-track weighted scorer
│   ├── storage.py                      # SQLite deduplication store (data/jobs.db)
│   ├── exporters.py                    # CSV, JSON (Google Sheets), and Markdown digest outputs
│   ├── notifiers.py                    # Google Sheets webhook & Telegram Bot API delivery
│   └── main.py                         # CLI argument parsing & pipeline orchestration
├── tests/
│   ├── fixtures/sample_jobs.json       # Realistic offline test payloads
│   └── test_pipeline.py                # Automated unit & integration tests
└── .github/workflows/
    └── daily_researcher.yml            # Scheduled daily GitHub Actions workflow + SQLite cache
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

# 3. Run live against all configured public APIs
./run.sh

# 4. Run live + push to Google Sheets webhook and Telegram (reads env vars)
./run.sh --notify-all
```

## Mobile Combo Delivery (Google Sheets + Telegram) on GitHub Actions

`.github/workflows/daily_researcher.yml` runs free every morning at **07:00 UTC (09:00 Kyiv)**, preserves `data/jobs.db` via `actions/cache`, and automatically delivers net-new vacancies when these repository secrets are configured (**Settings → Secrets and variables → Actions**):

| Secret | Purpose |
|---|---|
| `SHEETS_WEBHOOK_URL` | Web App URL from deploying `scripts/apps_script_webhook.js` inside your Google Sheet (`Extensions → Apps Script`) |
| `SHEETS_WEBHOOK_SECRET` | Shared passphrase stored in Apps Script Properties (`WEBHOOK_SECRET`) to block unauthorized POSTs |
| `TELEGRAM_BOT_TOKEN` | Bot token from `@BotFather` |
| `TELEGRAM_CHAT_ID` | Your numeric Telegram chat ID (e.g. via `@userinfobot`) |
