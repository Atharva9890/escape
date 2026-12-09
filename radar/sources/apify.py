"""Run any Apify actor and map its dataset items to Jobs.

Useful for ATSs without a public API (iCIMS, Taleo, SuccessFactors...) or job
boards. Needs APIFY_TOKEN in the environment. Config entry:

  - actor: "someuser~some-jobs-scraper"
    input: {queries: ["machine learning engineer"], maxItems: 200}
    fields: {title: positionName, company: companyName}   # optional overrides
"""
from __future__ import annotations

import hashlib
import os

from ..models import Job
from ..text import detect_workplace, html_to_text, parse_salary

RUN = "https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items"
DEFAULTS = {
    "title": ["title", "positionName", "jobTitle", "name"],
    "company": ["company", "companyName", "employer", "organization"],
    "url": ["url", "jobUrl", "applyUrl", "link", "externalApplyLink"],
    "description": ["description", "descriptionText", "descriptionHtml", "jobDescription", "text"],
    "location": ["location", "jobLocation", "city"],
    "posted_at": ["postedAt", "datePosted", "publishedAt", "postingDate", "date"],
    "id": ["id", "jobId", "postingId"],
}


def _pick(item: dict, keys) -> str:
    for k in [keys] if isinstance(keys, str) else keys:
        v = item.get(k)
        if v:
            return v if isinstance(v, str) else str(v)
    return ""


def parse(items: list, actor: str, fields: dict | None = None) -> list[Job]:
    keys = {**DEFAULTS, **(fields or {})}
    jobs = []
    for it in items:
        desc = _pick(it, keys["description"])
        text = html_to_text(desc) if "<" in desc else desc
        title, url = _pick(it, keys["title"]), _pick(it, keys["url"])
        if not title or not url:
            continue
        loc = _pick(it, keys["location"])
        lo, hi = parse_salary(text + " " + str(it.get("salary", "")))
        jobs.append(Job(
            source="apify",
            native_id=_pick(it, keys["id"]) or hashlib.sha1(url.encode()).hexdigest()[:12],
            company=_pick(it, keys["company"]) or actor,
            title=title.strip(), url=url, description=text, location=loc,
            posted_at=_pick(it, keys["posted_at"]) or None,
            workplace=detect_workplace(loc, title, text),
            salary_min=lo, salary_max=hi,
        ))
    return jobs


def fetch(entry, http, ctx) -> list[Job]:
    token = os.environ.get("APIFY_TOKEN")
    if not token:
        raise RuntimeError("APIFY_TOKEN is not set")
    items = http.post(RUN.format(actor=entry["actor"]), params={"token": token}, json=entry.get("input", {}),
                      timeout=entry.get("timeout", 600))
    return parse(items, entry["actor"], entry.get("fields"))
