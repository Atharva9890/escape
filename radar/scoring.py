"""Scoring against Atharva's 5 resume tracks.

match    = % of the job's key skills on a track's resume (best track wins); skills that only
           appear in the shared projects count half, so tracks differ by what they emphasise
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


PROJECT_ONLY_WEIGHT = 0.5  # a skill shown only in the shared projects counts half


def track_score(need: set[str], t: Track) -> int:
    """% of the job's key skills on this resume: full credit if the resume's own skills line or
    bullets show it, half credit if only a project does."""
    own = len(need & t.focus)
    proj = len(need & (t.skills - t.focus))
    return round(100 * (own + PROJECT_ONLY_WEIGHT * proj) / len(need))


def score_job(job: Job, profile: Profile, max_skills: int = 15) -> None:
    if job.description or not job.skills:   # stored jobs keep their skills (descriptions aren't stored)
        job.skills = key_skills(job.description, job.title, limit=max_skills)
    job.level = seniority(job.title)
    if not job.skills:
        job.scores = {t.short: 0 for t in profile.tracks}
        job.score, job.best_resume, job.matched, job.missing = 0, None, [], []
    else:
        need = set(job.skills)
        job.scores = {t.short: track_score(need, t) for t in profile.tracks}
        # Ties go to the resume whose own skills line / bullets cover more of the job.
        best = max(profile.tracks, key=lambda t: (job.scores[t.short], len(need & t.focus)))
        job.best_resume, job.score = best.short, job.scores[best.short]
        job.matched = [s for s in job.skills if s in best.skills]
        job.missing = [s for s in job.skills if s not in best.skills]
    job.preferred = is_preferred(job.company, profile)
    job.priority = priority(job, profile)


def priority_parts(job: Job, profile: Profile, now: datetime | None = None) -> list[tuple[str, float]]:
    """(reason, points) that make up the priority score, for `radar explain` and the dashboard."""
    parts: list[tuple[str, float]] = [(f"match ({job.best_resume} resume)", float(job.score))]
    if job.preferred:
        parts.append(("preferred company", 10))
    if profile.needs_sponsorship_later and job.sponsors is not None:
        parts.append(("says it sponsors visas", 4) if job.sponsors else ("says no visa sponsorship (H-1B ~2027)", -12))
    if job.level not in profile.levels:
        parts.append((f"level '{job.level}' outside your targets", -15))
    if job.years is not None and job.years > profile.years + 2:
        parts.append((f"asks {job.years}+ yrs (you have ~{profile.years})", -8))
    if job.warm:
        parts.append((f"warm lead: {job.warm}", 15))
    if job.applied_before:
        parts.append((f"you applied here before ({job.applied_before}), new role", -5))
    posted = parse_iso(job.posted_at)
    if posted:
        hours = ((now or datetime.now(timezone.utc)) - posted).total_seconds() / 3600
        # Early applicants get read; month-old postings are often filled or buried.
        for limit, pts, label in ((24, 12, "posted < 24 h ago"), (72, 6, "posted < 3 days ago"),
                                  (24 * 14, 0, None), (24 * 30, -4, "posted 2–4 weeks ago"), (1e9, -10, "posted > 30 days ago")):
            if hours < limit:
                if label:
                    parts.append((label, pts))
                break
    if len(job.skills) < 3:
        parts.append(("few skills in description, low confidence", -10))
    return parts


def priority(job: Job, profile: Profile, now: datetime | None = None) -> float:
    return round(sum(v for _, v in priority_parts(job, profile, now)), 1)
