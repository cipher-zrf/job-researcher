#!/usr/bin/env bash
# run.sh — One-command Bash runner for job-researcher
# Usage:
#   ./run.sh                    # Live fetch from public APIs (Greenhouse/Lever/Ashby/Remotive/RSS)
#   ./run.sh --demo             # Offline demo using test fixtures
#   ./run.sh --sheet SHEET_ID   # Also append new rows to Google Sheets (requires gsheets CLI)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

EXTRA_ARGS=()
SHEET_ID=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --demo)
      EXTRA_ARGS+=(--fixtures "tests/fixtures/sample_jobs.json" --db "data/demo.db" --no-dedup)
      shift
      ;;
    --sheet)
      SHEET_ID="${2:-}"
      shift 2
      ;;
    *)
      EXTRA_ARGS+=("$1")
      shift
      ;;
  esac
done

if [[ ${#EXTRA_ARGS[@]} -gt 0 ]]; then
  python3 -m src.main --config config.json "${EXTRA_ARGS[@]}"
else
  python3 -m src.main --config config.json
fi

if [[ -n "$SHEET_ID" ]]; then
  if command -v gsheets >/dev/null 2>&1; then
    ROW_COUNT=$(python3 -c 'import json; print(len(json.load(open("output/sheets_rows.json"))))')
    if [[ "$ROW_COUNT" -gt 0 ]]; then
      echo "Appending $ROW_COUNT rows to Google Sheet $SHEET_ID..."
      gsheets mutate append "$SHEET_ID" "Jobs!A:M" --values-file "output/sheets_rows.json"
    else
      echo "No new rows to append to Google Sheet."
    fi
  else
    echo "Warning: gsheets CLI not found on PATH; CSV is ready at output/shortlist.csv" >&2
  fi
fi
