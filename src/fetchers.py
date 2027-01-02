"""Public, ToS-safe vacancy fetchers (Greenhouse, Lever, Ashby, Remotive, RSS).

Uses only Python standard library so the project runs anywhere without heavy deps.
"""

from __future__ import annotations

import email.utils
import hashlib
import html
import json
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from .models import Job

USER_AGENT = "job-researcher/1.0 (+https://github.com/cipher-zrf/job-researcher)"
TAG_RE = re.compile(r"<[^>]+>")


def strip_html(raw: str) -> str:
    """Convert HTML snippet to clean plain text."""
    if not raw:
        return ""
    text = html.unescape(raw)
    text = TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_iso_datetime(value: Optional[str]) -> Optional[datetime]:
    """Parse ISO-8601 or RFC-2822 timestamps into UTC datetime."""
    if not value:
        return None
    raw = value.strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def parse_epoch_ms(value: Optional[int]) -> Optional[datetime]:
    """Parse millisecond Unix epoch (used by Lever) into UTC datetime."""
    if not value:
        return None
    try:
        return datetime.fromtimestamp(int(value) / 1000.0, tz=timezone.utc)
    except (TypeError, ValueError, OSError):
        return None


def _http_get_text(url: str, timeout: int = 12) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def make_job_id(source: str, company: str, raw_id: str) -> str:
    digest = hashlib.sha1(f"{source}:{company}:{raw_id}".encode("utf-8")).hexdigest()[:16]
    return f"{source}_{digest}"


def parse_greenhouse_payload(company: str, payload: Dict[str, Any]) -> List[Job]:
    jobs: List[Job] = []
    for item in payload.get("jobs", []):
        loc = (item.get("location") or {}).get("name") or "Unknown"
        title = item.get("title") or ""
        desc = strip_html(item.get("content") or "")
        pub = parse_iso_datetime(item.get("updated_at") or item.get("first_published"))
        jobs.append(
            Job(
                job_id=make_job_id("greenhouse", company, str(item.get("id", title))),
                source="greenhouse",
                company=company,
                title=title,
                location=loc,
                url=item.get("absolute_url") or "",
                published_at=pub,
                description=desc,
                remote_hint="remote" in f"{loc} {title}".lower(),
            )
        )
    return jobs


def parse_lever_payload(company: str, payload: List[Dict[str, Any]]) -> List[Job]:
    jobs: List[Job] = []
    for item in payload:
        cats = item.get("categories") or {}
        loc = cats.get("location") or "Unknown"
        workplace = (item.get("workplaceType") or "").lower()
        title = item.get("text") or ""
        desc = strip_html(item.get("descriptionPlain") or item.get("description") or "")
        pub = parse_epoch_ms(item.get("createdAt"))
        jobs.append(
            Job(
                job_id=make_job_id("lever", company, str(item.get("id", title))),
                source="lever",
                company=company,
                title=title,
                location=loc,
                url=item.get("hostedUrl") or "",
                published_at=pub,
                description=desc,
                remote_hint=(workplace == "remote") or ("remote" in f"{loc} {title}".lower()),
            )
        )
    return jobs


def parse_ashby_payload(company: str, payload: Dict[str, Any]) -> List[Job]:
    jobs: List[Job] = []
    for item in payload.get("jobs", []):
        loc = item.get("location") or "Unknown"
        title = item.get("title") or ""
        desc = strip_html(item.get("descriptionPlain") or item.get("descriptionHtml") or "")
        pub = parse_iso_datetime(item.get("publishedAt"))
        jobs.append(
            Job(
                job_id=make_job_id("ashby", company, str(item.get("id", title))),
                source="ashby",
                company=company,
                title=title,
                location=loc,
                url=item.get("jobUrl") or item.get("applyUrl") or "",
                published_at=pub,
                description=desc,
                remote_hint=bool(item.get("isRemote")) or ("remote" in f"{loc} {title}".lower()),
            )
        )
    return jobs


def parse_remotive_payload(payload: Dict[str, Any]) -> List[Job]:
    jobs: List[Job] = []
    for item in payload.get("jobs", []):
        company = item.get("company_name") or "Unknown"
        loc = item.get("candidate_required_location") or "Remote"
        title = item.get("title") or ""
        desc = strip_html(item.get("description") or "")
        pub = parse_iso_datetime(item.get("publication_date"))
        jobs.append(
            Job(
                job_id=make_job_id("remotive", company, str(item.get("id", title))),
                source="remotive",
                company=company,
                title=title,
                location=loc,
                url=item.get("url") or "",
                published_at=pub,
                description=desc,
                remote_hint=True,
            )
        )
    return jobs


def parse_rss_xml(feed_name: str, xml_text: str) -> List[Job]:
    jobs: List[Job] = []
    root = ET.fromstring(xml_text)
    onsite_re = re.compile(r"(?<![a-z0-9])(on-site|onsite|office\s+only|in-office)(?![a-z0-9])", re.I)
    remote_re = re.compile(r"(?<![a-z0-9])(remote|work\s+from\s+home|anywhere)(?![a-z0-9])|віддален|удаленн", re.I)
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        desc = strip_html(item.findtext("description") or "")
        pub = parse_iso_datetime(item.findtext("pubDate"))
        guid = (item.findtext("guid") or link or title).strip()
        company = feed_name
        if " at " in title:
            parts = title.rsplit(" at ", 1)
            company = parts[1].strip()
        onsite_in_title = bool(onsite_re.search(title))
        has_remote = bool(remote_re.search(f"{title} {desc}"))
        remote_hint = has_remote and not onsite_in_title
        if onsite_in_title:
            location = "Ukraine (On-site)"
        elif remote_hint:
            location = "Remote / Ukraine"
        else:
            location = "Ukraine"
        jobs.append(
            Job(
                job_id=make_job_id(feed_name, company, guid),
                source=feed_name,
                company=company,
                title=title,
                location=location,
                url=link,
                published_at=pub,
                description=desc,
                remote_hint=remote_hint,
            )
        )
    return jobs


def fetch_all_live(config: Dict[str, Any]) -> tuple[List[Job], List[str]]:
    """Fetch jobs from all configured live public APIs; collect errors gracefully."""
    sources = config.get("sources", {})
    collected: List[Job] = []
    errors: List[str] = []

    for board in sources.get("greenhouse_boards", []):
        url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"
        try:
            payload = json.loads(_http_get_text(url))
            collected.extend(parse_greenhouse_payload(board, payload))
        except Exception as exc:
            errors.append(f"greenhouse/{board}: {exc}")

    for board in sources.get("lever_boards", []):
        url = f"https://api.lever.co/v0/postings/{board}?mode=json"
        try:
            payload = json.loads(_http_get_text(url))
            collected.extend(parse_lever_payload(board, payload))
        except Exception as exc:
            errors.append(f"lever/{board}: {exc}")

    for board in sources.get("ashby_boards", []):
        url = f"https://api.ashbyhq.com/posting-api/job-board/{board}"
        try:
            payload = json.loads(_http_get_text(url))
            collected.extend(parse_ashby_payload(board, payload))
        except Exception as exc:
            errors.append(f"ashby/{board}: {exc}")

    for cat in sources.get("remotive_categories", []):
        url = f"https://remotive.com/api/remote-jobs?category={cat}&limit=40"
        try:
            payload = json.loads(_http_get_text(url))
            collected.extend(parse_remotive_payload(payload))
        except Exception as exc:
            errors.append(f"remotive/{cat}: {exc}")

    for feed in sources.get("rss_feeds", []):
        name = feed.get("name", "rss")
        url = feed.get("url", "")
        if not url:
            continue
        try:
            xml_text = _http_get_text(url)
            collected.extend(parse_rss_xml(name, xml_text))
        except Exception as exc:
            errors.append(f"rss/{name}: {exc}")

    return collected, errors


def healthy_ats_boards(config: Dict[str, Any], errors: Iterable[str]) -> List[str]:
    """Return lowercased ATS board slugs (Greenhouse/Lever/Ashby) that fetched without error."""
    sources = config.get("sources", {})
    err_prefixes = set()
    for err in errors:
        prefix = err.split(":", 1)[0].strip().lower()
        if prefix:
            err_prefixes.add(prefix)

    healthy: set[str] = set()
    for platform, key in (
        ("greenhouse", "greenhouse_boards"),
        ("lever", "lever_boards"),
        ("ashby", "ashby_boards"),
    ):
        for board in sources.get(key, []):
            slug = str(board).strip().lower()
            if slug and f"{platform}/{slug}" not in err_prefixes:
                healthy.add(slug)
    return sorted(healthy)


def load_fixture_jobs(fixture_path: str) -> List[Job]:
    """Load local fixture JSON for offline testing & demos."""
    with open(fixture_path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    jobs: List[Job] = []
    for item in raw:
        jobs.append(
            Job(
                job_id=item["job_id"],
                source=item.get("source", "fixture"),
                company=item["company"],
                title=item["title"],
                location=item.get("location", "Remote"),
                url=item.get("url", ""),
                published_at=parse_iso_datetime(item.get("published_at")),
                description=item.get("description", ""),
                remote_hint=bool(item.get("remote_hint", False)),
            )
        )
    return jobs
