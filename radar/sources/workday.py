"""Workday career sites, via the public JSON endpoints the career site itself uses.

Config entry: {name: NVIDIA, url: https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite,
               search: "machine learning"}   # search is optional
Listing:  POST https://{host}/wday/cxs/{tenant}/{site}/jobs
Details:  GET  https://{host}/wday/cxs/{tenant}/{site}{externalPath}
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from ..models import Job
from ..text import detect_workplace, html_to_text, parse_salary, workday_posted
from ._common import is_recent, title_ok

PAGE = 20


def site_parts(url: str) -> tuple[str, str, str]:
    u = urlparse(url)
    host = u.netloc
    tenant = host.split(".")[0]
    segs = [s for s in u.path.split("/") if s and not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", s)]
    if not segs:
        raise ValueError(f"Workday url needs a site path: {url}")
    return host, tenant, segs[0]


def parse_detail(d: dict, company: str, base: str, path: str, listed: dict) -> Job:
    info = d.get("jobPostingInfo", {})
    text = html_to_text(info.get("jobDescription", ""))
    loc = info.get("location") or listed.get("locationsText", "")
    lo, hi = parse_salary(text)
    remote = (info.get("remoteType") or "").lower()
    title = info.get("title") or listed.get("title", "")
    return Job(
        source="workday",
        native_id=info.get("jobReqId") or info.get("id") or path.rsplit("_", 1)[-1],
        company=company,
        title=title.strip(),
        url=info.get("externalUrl") or f"{base}{path}",
        description=text,
        location=loc,
        posted_at=(info.get("startDate") + "T12:00:00+00:00") if info.get("startDate") else workday_posted(listed.get("postedOn", "")),
        workplace="remote" if "remote" in remote else "hybrid" if "hybrid" in remote else detect_workplace(loc, title, text),
        salary_min=lo, salary_max=hi,
    )


def fetch(entry, http, ctx) -> list[Job]:
    host, tenant, site = site_parts(entry["url"])
    company = entry.get("name") or tenant.title()
    api = f"https://{host}/wday/cxs/{tenant}/{site}"
    base = f"https://{host}/{site}"
    max_pages = entry.get("max_pages", 10)
    jobs: list[Job] = []
    for page in range(max_pages):
        data = http.post(f"{api}/jobs", json={
            "appliedFacets": entry.get("facets", {}), "limit": PAGE,
            "offset": page * PAGE, "searchText": entry.get("search", ""),
        })
        postings = data.get("jobPostings", [])
        stale = 0
        for p in postings:
            if not is_recent(workday_posted(p.get("postedOn", "")), ctx):
                stale += 1
                continue
            if not title_ok(p.get("title", ""), ctx):
                continue
            path = p.get("externalPath", "")
            try:
                jobs.append(parse_detail(http.get(f"{api}{path}"), company, base, path, p))
            except Exception:  # one bad detail page shouldn't sink the board
                continue
        if len(postings) < PAGE or stale == len(postings):
            break
    return jobs
