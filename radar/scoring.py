"""Scoring against Atharva's 5 resume tracks.

match    = % of the job's key skills present in a track (best track wins)
priority = match, adjusted for what matters in this search:
           preferred company, sponsorship stance (H-1B needed ~2027), level fit, freshness
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .models import Job
from .skills import extract_skills, key_skills
from .text import parse_iso


@dataclass
class Track:
    id: str          # AGENT_AI
    short: str       # AI — label in the fit grid
    name: str        # "Agentic AI / LLM resume"
    skills: set[str]                 # everything on this resume (skills line + bullets + projects)
    focus: set[str] = None           # skills line + bullets only: what this resume emphasises


@dataclass
class Profile:
    raw: dict
    tracks: list[Track]
    all_skills: set[str]
    preferred: list[str]
    levels: set[str]
    needs_sponsorship_later: bool
    years: int


def load_profile(path: Path) -> Profile:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    # Only what actually appears on each resume counts: its skills line, its bullets and the
    # shared projects. core_skills is not printed on any resume, so it doesn't score.
    projects = set(extract_skills(" ".join(raw.get("projects", []))))
    tracks = []
    for t in raw["tracks"]:
        focus = set(extract_skills(" ".join([t["skills_line"], *sum(t.get("bullets", {}).values(), [])])))
        focus |= set(t.get("extra_skills", []))
        focus -= set(t.get("exclude_skills", []))
        tracks.append(Track(t["id"], t["short"], t["name"], focus | projects, focus))
    tg = raw.get("targets", {})
    return Profile(
        raw=raw, tracks=tracks, all_skills=set().union(*(t.skills for t in tracks)),
        preferred=[c.lower() for c in tg.get("preferred_companies", [])],
        levels=set(tg.get("levels", ["junior", "mid", "senior", "staff"])),
        needs_sponsorship_later=raw.get("work_auth", {}).get("needs_sponsorship_later", False),
        years=raw.get("years_experience", 0),
    )


_LEVELS = [
    ("principal", r"\b(principal|distinguished|fellow|director|head of|vp)\b"),
    ("staff", r"\bstaff\b|\blead\b|\barchitect\b"),
    ("senior", r"\b(senior|sr\.?|iii|iv|level ?[45]|l[56])\b"),
    ("junior", r"\b(junior|jr\.?|new grad|entry[- ]level|early career|associate|i)\b(?! ?i)"),
    ("mid", r"\b(ii|mid[- ]level|level ?[23]|l[34])\b"),
]


def seniority(title: str) -> str:
    t = title.lower()
    for name, pat in _LEVELS:
        if re.search(pat, t):
            return name
    return "mid"


def is_preferred(company: str, profile: Profile) -> bool:
    c = company.lower()
    return any(p == c or p in c.split() or c.startswith(p) for p in profile.preferred)


def score_job(job: Job, profile: Profile, max_skills: int = 15) -> None:
    job.skills = key_skills(job.description, job.title, limit=max_skills)
    job.level = seniority(job.title)
    if not job.skills:
        job.scores = {t.short: 0 for t in profile.tracks}
        job.score, job.best_resume, job.matched, job.missing = 0, None, [], []
    else:
        need = set(job.skills)
        job.scores = {t.short: round(100 * len(need & t.skills) / len(need)) for t in profile.tracks}
        # Ties go to the resume whose own skills line / bullets cover more of the job.
        best = max(profile.tracks, key=lambda t: (job.scores[t.short], len(need & t.focus)))
        job.best_resume, job.score = best.short, job.scores[best.short]
        job.matched = [s for s in job.skills if s in best.skills]
        job.missing = [s for s in job.skills if s not in best.skills]
    job.preferred = is_preferred(job.company, profile)
    job.priority = priority(job, profile)


def priority(job: Job, profile: Profile, now: datetime | None = None) -> float:
    p = float(job.score)
    if job.preferred:
        p += 10
    if profile.needs_sponsorship_later:
        p += {True: 4, False: -12, None: 0}[job.sponsors]
    if job.level not in profile.levels:
        p -= 15
    if job.years is not None and job.years > profile.years + 2:
        p -= 8
    posted = parse_iso(job.posted_at)
    if posted and ((now or datetime.now(timezone.utc)) - posted).total_seconds() < 12 * 3600:
        p += 3  # apply early
    if len(job.skills) < 3:
        p -= 10  # too little signal in the description to trust the match
    return round(p, 1)
