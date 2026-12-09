"""Ashby public Job Board API: api.ashbyhq.com/posting-api/job-board/{org}"""
from __future__ import annotations

from ..models import Job
from ..text import detect_workplace, html_to_text, parse_salary
from ._common import entry_slug

API = "https://api.ashbyhq.com/posting-api/job-board/{org}?includeCompensation=true"
_WP = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite"}


def _comp(j: dict):
    comp = j.get("compensation") or {}
    for c in comp.get("summaryComponents") or []:
        if c.get("compensationType") == "Salary" and (c.get("interval") or "1 YEAR").upper().startswith("1 YEAR"):
            return c.get("minValue"), c.get("maxValue"), c.get("currencyCode") or "USD"
    return None, None, "USD"


def parse(data: dict, company: str) -> list[Job]:
    jobs = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        text = j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml", ""))
        loc = j.get("location", "")
        lo, hi, cur = _comp(j)
        if not lo:
            lo, hi = parse_salary(text)
        wp = _WP.get((j.get("workplaceType") or "").lower())
        if not wp and j.get("isRemote"):
            wp = "remote"
        jobs.append(Job(
            source="ashby",
            native_id=j["id"],
            company=company,
            title=j.get("title", "").strip(),
            url=j.get("jobUrl") or j.get("applyUrl", ""),
            description=text,
            location=loc,
            posted_at=j.get("publishedAt"),
            workplace=wp or detect_workplace(loc, j.get("title", ""), text),
            salary_min=lo, salary_max=hi, salary_currency=cur,
        ))
    return jobs


def fetch(entry, http, ctx) -> list[Job]:
    org, company = entry_slug(entry, "org")
    return parse(http.get(API.format(org=org)), company)
