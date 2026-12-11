"""Render the self-contained HTML dashboard (data embedded; works from file://)."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .scoring import Profile
from .companies import company_key
from .exports import is_open
from .outreach import note
from .store import Store
from .text import fmt_salary, years_bucket

TEMPLATE = Path(__file__).with_name("dashboard.html")


def _slim(j: dict) -> dict:
    return {
        "id": j["id"], "t": j["title"], "c": j["company"], "u": j["url"],
        "loc": j.get("location", ""), "wp": j.get("workplace"),
        "sal": fmt_salary(j.get("salary_min"), j.get("salary_max")), "smax": j.get("salary_max") or 0,
        "posted": (j.get("posted_at") or j.get("first_seen") or "")[:10],
        "seen": (j.get("first_seen") or "")[:10],
        "score": j.get("score", 0), "best": j.get("best_resume"), "scores": j.get("scores", {}),
        "m": j.get("matched", []), "x": j.get("missing", []),
        "yrs": years_bucket(j.get("years")), "sp": j.get("sponsors"),
        "fr": j.get("filtered_reason"), "ap": j.get("applied_at"), "src": j.get("source"),
        "ck": company_key(j.get("company")),
        "warm": j.get("warm"), "before": j.get("applied_before"), "note": note(j),
        "lvl": j.get("level", "mid"), "pref": bool(j.get("preferred")), "pri": j.get("priority", j.get("score", 0)),
    }


def _public(j: dict) -> dict:
    """Web build: keep what you need to act, drop private history (interview notes, old application dates)."""
    j = dict(j)
    if j.get("warm"):
        j["warm"] = "warm lead"
    j["before"] = None
    if (j.get("fr") or "").startswith("already applied"):
        j["fr"] = "already applied to this company"
    return j


def _cv(profile: Profile) -> dict:
    """Resume content for in-browser tailoring. Each item carries its skills so the page can reorder it."""
    from .skills import extract_skills
    raw = profile.raw
    item = lambda text: {"t": text, "k": sorted(extract_skills(text))}  # noqa: E731
    return {
        "name": raw.get("name", ""),
        "experience": [{k: e.get(k, "") for k in ("title", "company", "dates", "location", "key")}
                       for e in raw.get("experience", [])],
        "education": raw.get("education", []),
        "projects": [item(p) for p in raw.get("projects", [])],
        "tracks": {t["short"]: {"name": t.get("name", t["short"]),
                                "skills": [item(g.strip()) for g in t["skills_line"].split("|")],
                                "bullets": {k: [item(b) for b in v] for k, v in t["bullets"].items()}}
                   for t in raw.get("tracks", [])},
    }


def payload(cfg: dict, store: Store, profile: Profile) -> dict:
    runs = store.runs
    public = bool(os.environ.get("RADAR_PUBLIC") or cfg.get("dashboard", {}).get("public"))
    jobs = sorted((_slim(j) for j in store.jobs.values()
                   if not j.get("dismissed") and (j.get("applied_at") or is_open(j, store))),
                  key=lambda j: -j["pri"])
    if public:
        jobs = [_public(j) for j in jobs]
    return {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "title": cfg.get("dashboard", {}).get("title", "Job Radar"),
        "headline": profile.raw.get("headline", ""),
        "resumes": [{"name": t.name, "short": t.short, "id": t.id} for t in profile.tracks],
        "jobs": jobs,
        "public": public,
        "cv": _cv(profile),
        "applied_companies": len(store.companies),
        "stats": {
            "since": runs[0]["at"][:10] if runs else None,
            "runs": len(runs),
            "relevant": sum(r.get("relevant", 0) for r in runs),
            "filtered": sum(r.get("filtered", 0) for r in runs),
            "last": runs[-1] if runs else None,
        },
    }


def html(cfg: dict, store: Store, profile: Profile) -> str:
    data = json.dumps(payload(cfg, store, profile), ensure_ascii=False).replace("</", "<\\/")
    return TEMPLATE.read_text(encoding="utf-8").replace("/*__DATA__*/null", data)


def render(cfg: dict, store: Store, profile: Profile, out: Path) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html(cfg, store, profile), encoding="utf-8")
    return out
