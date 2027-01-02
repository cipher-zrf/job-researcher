"""Multi-track freshness filtering and scoring engine for job_researcher."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional

from .models import Job, ScoredJob

BENEFITS_NOISE_RE = re.compile(
    r"\b(?:medical|health|dental|vision|life)\s+"
    r"(?:insurance|coverage|benefits|plan|plans|leave|reimbursement|allowance)\b"
    r"|\bmedical\s*[/,&]\s*dental\b"
    r"|\bpaid\s+medical\s+leave\b",
    re.IGNORECASE,
)

US_LOCATION_RE = re.compile(
    r"(?<![a-z0-9])("
    r"united states|usa|san francisco|new york|nyc|boston|seattle|austin|chicago|"
    r"los angeles|denver|atlanta|miami|washington,\s*dc|cambridge,\s*ma|"
    r"california|massachusetts|texas|florida|illinois|virginia|new jersey|utah|"
    r"[a-z]+,\s*(?:ca|ny|ma|tx|wa|il|co|ga|fl|va|nc|nj|pa|oh|mi|az|ut|or|mn|dc)"
    r")(?![a-z0-9])",
    re.IGNORECASE,
)

OTHER_NON_EU_LOCATION_RE = re.compile(
    r"(?<![a-z0-9])(bangladesh|dhaka|india|bengaluru|bangalore|hyderabad|mumbai|"
    r"philippines|manila|pakistan|nigeria|egypt|brazil|mexico|colombia|argentina)(?![a-z0-9])",
    re.IGNORECASE,
)

EU_OR_GLOBAL_RE = re.compile(
    r"(?<![a-z0-9])(europe|eu|emea|global|worldwide|international|ukraine|poland|germany|"
    r"uk|united kingdom|london|berlin|amsterdam|paris|warsaw|helsinki|lisbon|barcelona|"
    r"madrid|dublin|zurich|relocation)(?![a-z0-9])",
    re.IGNORECASE,
)

# Synonym groups so matching multiple phrasings of the same constraint only applies
# the single strongest (most negative) penalty once (e.g. 'on-site' + 'in-office').
PENALTY_GROUPS: Dict[str, str] = {
    "on-site": "onsite",
    "onsite": "onsite",
    "in-office": "onsite",
    "on-site only": "onsite",
    "in-office 5 days": "onsite",
    "5 days in office": "onsite",
    "cold call": "sales",
    "cold sales": "sales",
    "outbound sales": "sales",
    "sales development representative": "sales",
    "account executive": "sales",
    "call center": "sales",
    "5+ years": "exp_years",
    "6+ years": "exp_years",
    "7+ years": "exp_years",
    "8+ years": "exp_years",
    "10+ years": "exp_years",
    "us only": "us_auth",
    "united states only": "us_auth",
    "must reside in the us": "us_auth",
    "us citizenship required": "us_auth",
    "md required": "physician",
    "licensed physician": "physician",
    "active medical license": "physician",
    "board certified": "physician",
    "board-certified": "physician",
}


@lru_cache(maxsize=512)
def _compile_term_pattern(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![a-z0-9]){re.escape(term.lower())}(?![a-z0-9])")


def contains_term(text: str, term: str) -> bool:
    """Match a keyword/phrase using non-alphanumeric boundaries (avoids 'ai' in 'Ukraine')."""
    cleaned = term.strip()
    if not cleaned:
        return False
    return bool(_compile_term_pattern(cleaned).search(text))


def strip_benefits_noise(text: str) -> str:
    """Remove HR benefits phrases like 'medical insurance' so they don't trigger domain bonuses."""
    return BENEFITS_NOISE_RE.sub(" ", text)


def is_fresh(job: Job, max_age_days: int, now: Optional[datetime] = None) -> bool:
    """Keep only vacancies published within `max_age_days` (or unknown date if <= 0)."""
    if max_age_days <= 0:
        return True
    if job.published_at is None:
        # Some public ATS feeds omit published_at; keep them with a warning in scorer.
        return True
    ref = now or datetime.now(timezone.utc)
    cutoff = ref - timedelta(days=max_age_days)
    return job.published_at >= cutoff


def classify_and_score(
    job: Job,
    config: Dict[str, Any],
    now: Optional[datetime] = None,
) -> Optional[ScoredJob]:
    """Score a single job across configured tracks; return None if stale or irrelevant."""
    max_age = int(config.get("max_age_days", 7))
    if not is_fresh(job, max_age, now=now):
        return None

    title_l = job.title.lower()
    loc_l = job.location.lower()
    desc_l = job.description.lower()
    body_l = f"{job.company} {job.title} {job.location} {job.description}".lower()
    domain_text_l = f"{job.company} {job.title} {job.location} {strip_benefits_noise(desc_l)}".lower()

    # 0. Hard title-level exclusions (e.g. Director, Senior, Lead, Physician, BAS, On-site)
    for excl in config.get("title_exclude_keywords", []):
        if contains_term(title_l, excl):
            return None

    # 1. Identify best matching track from title keywords
    best_track_label: Optional[str] = None
    best_track_hits = 0
    matched_title_terms: List[str] = []

    for _track_key, track_cfg in config.get("tracks", {}).items():
        hits = [kw for kw in track_cfg.get("title_keywords", []) if contains_term(title_l, kw)]
        if len(hits) > best_track_hits:
            best_track_hits = len(hits)
            best_track_label = track_cfg.get("label", _track_key)
            matched_title_terms = hits

    if not best_track_label:
        return None

    score = 20 + min(best_track_hits * 10, 20)
    reasons: List[str] = [f"Title match ({best_track_label}): {', '.join(matched_title_terms[:3])}"]
    red_flags: List[str] = []

    if job.published_at is None:
        red_flags.append("No publication date in feed (verify freshness manually)")

    # 2. Domain & skill bonuses (using benefits-stripped description + word boundaries)
    domain_hits: List[str] = []
    for kw, pts in config.get("domain_bonuses", {}).items():
        if contains_term(domain_text_l, kw):
            score += int(pts)
            domain_hits.append(f"{kw}(+{pts})")
    if domain_hits:
        reasons.append("Signals: " + ", ".join(domain_hits[:6]))

    if job.remote_hint and "remote" not in " ".join(domain_hits).lower():
        score += 8
        reasons.append("Remote flag(+8)")

    # 3. Penalties (deduplicated per synonym group so e.g. 'on-site' + 'in-office' only penalizes once)
    grouped_penalties: Dict[str, tuple[str, int]] = {}
    for kw, pts in config.get("penalties", {}).items():
        if contains_term(body_l, kw):
            pts_int = int(pts)
            group = PENALTY_GROUPS.get(kw.lower(), kw.lower())
            prev = grouped_penalties.get(group)
            if prev is None or pts_int < prev[1]:
                grouped_penalties[group] = (kw, pts_int)

    penalty_hits: List[str] = []
    for kw, pts_int in grouped_penalties.values():
        score += pts_int
        penalty_hits.append(f"{kw}({pts_int})")

    # Penalize US-only or other non-EU on-site roles (unless relocation/EU/Global is mentioned)
    if US_LOCATION_RE.search(loc_l) and not EU_OR_GLOBAL_RE.search(loc_l):
        if not job.remote_hint and not contains_term(desc_l, "relocation"):
            score -= 30
            penalty_hits.append("us-onsite(-30)")
            red_flags.append(f"Check location (US non-remote): {job.location}")
        elif not EU_OR_GLOBAL_RE.search(desc_l):
            score -= 15
            penalty_hits.append("us-remote(-15)")
            red_flags.append(f"Check work auth (US location): {job.location}")
    elif OTHER_NON_EU_LOCATION_RE.search(loc_l) and not EU_OR_GLOBAL_RE.search(loc_l) and not job.remote_hint:
        score -= 40
        penalty_hits.append("non-eu-onsite(-40)")
        red_flags.append(f"Check location (non-EU): {job.location}")

    if penalty_hits:
        red_flags.append("Penalties: " + ", ".join(penalty_hits[:4]))

    # 4. Informational red flags (e.g. C1 spoken English, US-only)
    for flag in config.get("red_flag_checks", []):
        if contains_term(body_l, flag):
            red_flags.append(f"Check requirement: '{flag}'")

    score = max(0, min(100, score))
    min_score = int(config.get("min_score", 25))
    if score < min_score:
        return None

    return ScoredJob(
        job=job,
        track=best_track_label,
        score=score,
        reasons=reasons,
        red_flags=red_flags,
    )


def score_jobs(
    jobs: Iterable[Job],
    config: Dict[str, Any],
    now: Optional[datetime] = None,
) -> List[ScoredJob]:
    """Filter, score, and rank jobs highest-first."""
    scored: List[ScoredJob] = []
    for job in jobs:
        result = classify_and_score(job, config, now=now)
        if result is not None:
            scored.append(result)
    scored.sort(key=lambda s: (s.score, s.job.published_at or datetime.min.replace(tzinfo=timezone.utc)), reverse=True)
    return scored
