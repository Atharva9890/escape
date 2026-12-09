"""SmartRecruiters public Posting API: api.smartrecruiters.com/v1/companies/{company}/postings"""
from __future__ import annotations

from ..models import Job
from ..text import detect_workplace, html_to_text, parse_salary
from ._common import entry_slug, is_recent, title_ok

API = "https://api.smartrecruiters.com/v1/companies/{co}/postings"


def parse_detail(d: dict, company: str) -> Job:
    secs = (d.get("jobAd") or {}).get("sections") or {}
    text = "\n\n".join(html_to_text((secs.get(k) or {}).get("text", ""))
                       for k in ("jobDescription", "qualifications", "additionalInformation", "companyDescription"))
    loc_d = d.get("location") or {}
    loc = ", ".join(x for x in (loc_d.get("city"), loc_d.get("region"), loc_d.get("country", "").upper()) if x)
    lo, hi = parse_salary(text)
    return Job(
        source="smartrecruiters",
        native_id=str(d["id"]),
        company=(d.get("company") or {}).get("name") or company,
        title=d.get("name", "").strip(),
        url=d.get("postingUrl") or d.get("applyUrl", ""),
        description=text.strip(),
        location=loc,
        posted_at=d.get("releasedDate"),
        workplace="remote" if loc_d.get("remote") else ("hybrid" if loc_d.get("hybrid") else detect_workplace(loc, d.get("name", ""), text)),
        salary_min=lo, salary_max=hi,
    )


def fetch(entry, http, ctx) -> list[Job]:
    co, company = entry_slug(entry, "company")
    jobs, offset = [], 0
    while True:
        data = http.get(API.format(co=co), params={"limit": 100, "offset": offset})
        content = data.get("content", [])
        for p in content:
            if is_recent(p.get("releasedDate"), ctx) and title_ok(p.get("name", ""), ctx):
                jobs.append(parse_detail(http.get(f"{API.format(co=co)}/{p['id']}"), company))
        offset += len(content)
        if not content or offset >= data.get("totalFound", 0):
            break
    return jobs
