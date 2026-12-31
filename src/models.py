"""Data models for job_researcher."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional


@dataclass(frozen=True)
class Job:
    """Normalized vacancy fetched from any supported public source."""

    job_id: str
    source: str
    company: str
    title: str
    location: str
    url: str
    published_at: Optional[datetime]
    description: str = ""
    remote_hint: bool = False


@dataclass(frozen=True)
class ScoredJob:
    """Vacancy enriched with track classification, match score, and notes."""

    job: Job
    track: str
    score: int
    reasons: List[str] = field(default_factory=list)
    red_flags: List[str] = field(default_factory=list)
