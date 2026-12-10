"""amazon.jobs search JSON (the endpoint the careers site itself calls; unofficial).

Config entry: {query: "software development engineer", max_pages: 3}
"""
from __future__ import annotations

from datetime import datetime, timezone

from ..models import Job
from ..text import detect_workplace, html_to_text, parse_salary
from ._common import is_recent, title_ok

API = "https://www.amazon.jobs/en/search.json"
PAGE = 100


def _date(s: str):
    try:
        return datetime.strptime(s.strip(), "%B %d, %Y").replace(hour=12, tzinfo=timezone.utc).isoformat()
    except (ValueError, AttributeError):
        return None


def _brand(legal: str | None) -> str:
    """'Amazon.com Services LLC', 'Amazon Development Center U.S., Inc.' → 'Amazon'; keep AWS / Zoox etc."""
    n = (legal or "").lower()
    if "web services" in n or n.startswith("aws"):
        return "AWS"
    for sub in ("zoox", "audible", "twitch", "ring", "kuiper", "one medical", "whole foods"):
        if sub in n:
            return legal
    return "Amazon"


def parse(data: dict) -> list[Job]:
    jobs = []
    for j in data.get("jobs", []):
        text = "\n\n".join(html_to_text(j.get(k) or "") for k in ("description", "basic_qualifications", "preferred_qualifications"))
        loc = j.get("normalized_location") or j.get("location") or j.get("location_name", "")
        lo, hi = parse_salary(text)
        jobs.append(Job(
            source="amazon", native_id=str(j.get("id_icims") or j.get("id")),
            company=_brand(j.get("company_name")), title=j.get("title", "").strip(),
            url="https://www.amazon.jobs" + j.get("job_path", ""), description=text.strip(),
            location=loc, posted_at=_date(j.get("posted_date", "")),
            workplace=detect_workplace(loc, j.get("title", ""), text), salary_min=lo, salary_max=hi,
        ))
    return jobs


def fetch(entry, http, ctx) -> list[Job]:
    entry = {"query": entry} if isinstance(entry, str) else entry
    out = []
    for page in range(entry.get("max_pages", 3)):
        data = http.get(API, params={"base_query": entry["query"], "country": "USA", "sort": "recent",
                                     "result_limit": PAGE, "offset": page * PAGE})
        batch = parse(data)
        out += [j for j in batch if title_ok(j.title, ctx)]
        if len(batch) < PAGE or not all(is_recent(j.posted_at, ctx) for j in batch):
            break
    return out
