"""Multi-track freshness filtering and scoring engine for job_researcher."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from .models import Job, ScoredJob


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
    body_l = f"{job.company} {job.title} {job.location} {job.description}".lower()

    # 1. Identify best matching track from title keywords
    best_track_label: Optional[str] = None
    best_track_hits = 0
    matched_title_terms: List[str] = []

    for _track_key, track_cfg in config.get("tracks", {}).items():
        hits = [kw for kw in track_cfg.get("title_keywords", []) if kw.lower() in title_l]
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

    # 2. Domain & skill bonuses
    domain_hits: List[str] = []
    for kw, pts in config.get("domain_bonuses", {}).items():
        if kw.lower() in body_l:
            score += int(pts)
            domain_hits.append(f"{kw}(+{pts})")
    if domain_hits:
        reasons.append("Signals: " + ", ".join(domain_hits[:6]))

    if job.remote_hint and "remote" not in " ".join(domain_hits).lower():
        score += 8
        reasons.append("Remote flag(+8)")

    # 3. Penalties (cold sales, senior 5+ yrs, on-site only, etc.)
    penalty_hits: List[str] = []
    for kw, pts in config.get("penalties", {}).items():
        if kw.lower() in body_l:
            score += int(pts)
            penalty_hits.append(f"{kw}({pts})")
    if penalty_hits:
        red_flags.append("Penalties: " + ", ".join(penalty_hits[:4]))

    # 4. Informational red flags (e.g. C1 spoken English, US-only)
    for flag in config.get("red_flag_checks", []):
        if flag.lower() in body_l:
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
