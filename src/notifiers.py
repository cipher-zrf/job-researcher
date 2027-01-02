"""Combo delivery notifiers: Google Sheets Apps Script webhook & Telegram Bot API.

Uses only Python standard library (`urllib.request`, `json`, `html`) and reads
credentials exclusively from environment variables (never hardcoded or logged).
"""

from __future__ import annotations

import html
import json
import urllib.error
import urllib.request
from typing import Any, Dict, List

from .exporters import to_tracker_rows
from .models import ScoredJob

USER_AGENT = "job-researcher/1.0 (+https://github.com/cipher-zrf/job-researcher)"
TELEGRAM_MAX_LEN = 4000


def _post_json(url: str, payload: Dict[str, Any], timeout: int = 15) -> str:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def send_to_sheets_webhook(
    scored_jobs: List[ScoredJob],
    webhook_url: str,
    secret: str = "",
    timeout: int = 15,
    active_urls: List[str] | None = None,
    healthy_ats_boards: List[str] | None = None,
    expire_new_after_days: int = 21,
) -> Dict[str, Any]:
    """POST net-new tracker rows (and optional active-URL status sync) to Apps Script webhook."""
    has_sync = bool(active_urls)
    if not scored_jobs and not has_sync:
        return {"ok": True, "sent": 0, "skipped": True}

    rows = to_tracker_rows(scored_jobs)
    payload: Dict[str, Any] = {"rows": rows}
    if secret:
        payload["secret"] = secret
    if has_sync:
        payload["active_urls"] = active_urls
        payload["healthy_ats_boards"] = healthy_ats_boards or []
        payload["expire_new_after_days"] = int(expire_new_after_days)

    raw_response = _post_json(webhook_url, payload, timeout=timeout)
    try:
        parsed = json.loads(raw_response)
        if isinstance(parsed, dict):
            parsed.setdefault("sent", len(rows))
            return parsed
    except json.JSONDecodeError:
        pass
    return {"ok": True, "sent": len(rows), "raw": raw_response[:200]}


def format_telegram_message(
    scored_jobs: List[ScoredJob],
    max_items: int = 10,
) -> str:
    """Format a compact, HTML-escaped Telegram digest under the 4096-char limit."""
    if not scored_jobs:
        return "<b>job-researcher:</b> No new matching vacancies found in this run."

    shown = scored_jobs[:max_items]
    lines: List[str] = [
        f"<b>job-researcher: {len(scored_jobs)} new match(es)</b>",
        "",
    ]

    for idx, item in enumerate(shown, start=1):
        company = html.escape(item.job.company)
        title = html.escape(item.job.title)
        track = html.escape(item.track)
        loc = html.escape(item.job.location)
        url = html.escape(item.job.url, quote=True)
        entry_lines = [
            f"{idx}. <b>[{item.score}]</b> {company} — <a href=\"{url}\">{title}</a>",
            f"   <i>{track}</i> | {loc}",
        ]
        if item.red_flags:
            flags = html.escape("; ".join(item.red_flags[:2]))
            entry_lines.append(f"   Warning: {flags}")
        entry = "\n".join(entry_lines)

        if sum(len(l) + 1 for l in lines) + len(entry) + 120 > TELEGRAM_MAX_LEN:
            remaining = len(scored_jobs) - (idx - 1)
            lines.append(f"\n...and {remaining} more in Google Sheets tracker.")
            break
        lines.append(entry)
        lines.append("")

    if len(scored_jobs) > len(shown):
        extra = len(scored_jobs) - len(shown)
        lines.append(f"+{extra} more saved to Google Sheets tracker.")

    return "\n".join(lines).strip()


def send_telegram_digest(
    scored_jobs: List[ScoredJob],
    bot_token: str,
    chat_id: str,
    max_items: int = 10,
    notify_empty: bool = False,
    timeout: int = 15,
) -> Dict[str, Any]:
    """Send formatted HTML vacancy digest via Telegram Bot API."""
    if not scored_jobs and not notify_empty:
        return {"ok": True, "sent": 0, "skipped": True}

    text = format_telegram_message(scored_jobs, max_items=max_items)
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    raw_response = _post_json(url, payload, timeout=timeout)
    try:
        parsed = json.loads(raw_response)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    return {"ok": True, "raw": raw_response[:200]}
