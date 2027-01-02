# AGENTS.md — `job-researcher` Project Guide

> **Public repository notice:** This repository is public and linked from the owner's CV.
> **NEVER** commit personal contact details, private Google Drive/Docs/Sheets URLs or IDs, API keys, bot tokens, webhook URLs, `data/*.db`, or `output/*` artifacts to Git. Keep all private career context in Google Drive and all secrets in environment variables / GitHub Actions Secrets.

---

## 1. Project Purpose & Workflow

`job-researcher` is a **human-in-the-loop** job search toolkit and Python/Bash automation pipeline built around a structured 7-step job-search workflow:

1. **Master Career Dossier** (stored privately in Google Drive) — single source of truth for all verified experience, metrics, skills, and preferences. Never invent facts or metrics when tailoring a CV.
2. **Focused ATS-Friendly CVs** (stored privately in Google Drive) — clean, single-column, serif ("boring") English PDFs/Google Docs tailored to distinct tracks (no photos, no star ratings, no AI buzzwords).
3. **Automated Top-of-Funnel Monitoring (`job-researcher`)** — daily ToS-safe scan of public ATS APIs and RSS feeds (`<= 7 days` old), deduplicated in SQLite, scored across target tracks, and delivered via **Google Sheets webhook + Telegram digest**.
4. **Human-in-the-Loop Bottom-of-Funnel** — the user reviews the shortlist, picks top matches, then collaborates with the agent to:
   - adapt the relevant CV strictly from `Master Career Dossier` (explaining every change);
   - run an **independent ATS & recruiter audit** (separate subagent / fresh context) to check keyword alignment, natural English, and absence of AI clichés;
   - draft a concise 3–5 line human outreach message for HR or a referral;
   - prepare company research and mock interview Q&A.

### Where Private Assets Live (New Session Onboarding)
When starting a new conversation in this project, **do not ask the user to re-explain their background**. Instead, if Google Drive/Docs/Sheets tools are connected, locate the private Drive folder named **`job-researcher`**, which holds:
- `Master Career Dossier` — full verified career history, honest skill levels, language nuances, constraints, and track matrix.
- `CV #1 — Business & Product Analyst (HealthTech, EN)` (+ `CV_base_en.pdf`)
- `CV #2 — Python & Technical Intern (EN)` (+ `CV_intern_python_en.pdf`)
- `job-researcher Tracker` — Google Sheet with tabs `Jobs` (pipeline & statuses) and `Target Companies`.

---

## 2. Target Career Tracks & Filtering Rules

Configured in [`config.json`](config.json):

1. **HealthTech BA / Product Ops** — Business Analyst, Product Analyst, Product/Clinical Operations, Implementation roles in HealthTech, Digital Health, Longevity, MedTech, and Product IT (uses CV #1).
2. **Clinical / AI Health Eval** — Written-first / async clinical protocol QA, biomarker/guideline curation, and AI Health evaluation (uses CV #1 with light headline/summary tailoring).
3. **Python / Tech Intern** — Trainee, Internship, Entry-Level Python, and AI Automation / Agents / Bioinformatics roles in Medical IT and Product IT (uses CV #2; software QA roles excluded).

**Hard filtering principles:**
- Prioritize **fresh vacancies** (`max_age_days: 7`).
- Prioritize **Remote** (EU/Global/Ukraine-friendly, async-first) or **Relocation**, but **do not hard-exclude `on-site` / `in-office` roles** (especially Ukraine Trainee/Intern roles): apply a soft penalty (`-15`) and surface the constraint in `Location` / `Red Flags` so the user can review them in the tracker.
- Strongly penalize / filter out: cold sales / SDR / BDR, call-center / meeting-heavy roles, Senior/Staff/Principal/Director/Lead (5+ years) roles, BAS/1C/ERP/Odoo accounting roles, and US-citizenship-only constraints.
- Surface potential constraints (e.g. "on-site", "native/C1 spoken English", "US only", "MD required") in `Red Flags` rather than silently hiding them.

---

## 3. Repository Architecture

```text
job-researcher/
├── AGENTS.md                           # This guide (loaded automatically by coding agents)
├── README.md                           # Public documentation & quick start
├── config.json                         # Public ATS boards, RSS feeds, tracks, weights, red flags
├── run.sh                              # Portable Bash entry point (must support macOS Bash 3.2!)
├── src/
│   ├── models.py                       # Frozen dataclasses: Job, ScoredJob
│   ├── fetchers.py                     # Public JSON/RSS parsers (Greenhouse, Lever, Ashby, Remotive, RSS)
│   ├── scorer.py                       # Freshness gate + multi-track weighted scoring engine
│   ├── storage.py                      # SQLite deduplication store (data/jobs.db)
│   ├── exporters.py                    # CSV, JSON rows, Markdown digest (+ webhook/Telegram notifiers)
│   └── main.py                         # CLI orchestration (argparse)
├── tests/
│   ├── fixtures/sample_jobs.json       # Offline test payloads (positive & negative cases)
│   └── test_pipeline.py                # Automated unittest suite
└── .github/workflows/
    └── daily_researcher.yml            # Scheduled daily GitHub Actions run (07:00 UTC / 09:00 Kyiv)
```

---

## 4. Engineering Conventions & Guardrails

- **Zero third-party Python dependencies:** Stick strictly to the Python 3.10+ standard library (`urllib.request`, `json`, `sqlite3`, `xml.etree.ElementTree`, `dataclasses`, `argparse`, `unittest`) so the tool runs effortlessly locally, in `cron`, and in GitHub Actions without `pip install` drift.
- **Bash 3.2 compatibility:** The user may run `./run.sh` on macOS (Bash 3.2). Under `set -euo pipefail`, always guard empty array expansions with `if [[ ${#ARR[@]} -gt 0 ]]; then ...` instead of bare `"${ARR[@]}"`.
- **ToS-safe sources only:** Fetch only public ATS JSON endpoints (Greenhouse, Lever, Ashby), public job APIs (Remotive, etc.), and public RSS feeds. **Never** add LinkedIn scrapers, automated LinkedIn messaging, or auto-apply bots.
- **Secrets via environment variables only:** Delivery integrations use optional env vars (never committed):
  - `SHEETS_WEBHOOK_URL` — Google Apps Script Web App URL that appends new rows into the `Jobs` tab of `job-researcher Tracker`.
  - `TELEGRAM_BOT_TOKEN` & `TELEGRAM_CHAT_ID` — Telegram Bot API credentials for the morning mobile digest.
  - Optional shared secret header/token for the webhook (e.g. `SHEETS_WEBHOOK_SECRET`).
- **Git & PR hygiene:** Keep `main` clean. Prefer feature branches + squash-merged PRs when pushing from remote agent environments. Never commit `data/` or `output/`.

---

## 5. Development & Verification Commands

```bash
# Run full unit & integration test suite (must pass with 0 warnings)
python3 -m unittest discover -s tests -v

# Run offline demo against realistic fixture data
./run.sh --demo

# Run live scan against all configured public APIs
./run.sh
```

Always run `python3 -m unittest discover -s tests -v` and `./run.sh --demo` after any code change before committing.
