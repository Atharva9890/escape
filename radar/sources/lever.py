"""Lever public Postings API: api.lever.co/v0/postings/{company}?mode=json"""
from __future__ import annotations

from ..models import Job
from ..text import detect_workplace, html_to_text, iso_from_ms, parse_salary
from ._common import entry_slug

API = "https://api.lever.co/v0/postings/{slug}?mode=json"


def parse(data: list, company: str) -> list[Job]:
    jobs = []
    for p in data:
        parts = [p.get("descriptionPlain") or html_to_text(p.get("description", ""))]
        for lst in p.get("lists", []):
            parts.append(lst.get("text", ""))
            parts.append(html_to_text(lst.get("content", "")))
        parts.append(p.get("additionalPlain") or html_to_text(p.get("additional", "")))
        text = "\n".join(x for x in parts if x).strip()
        cat = p.get("categories") or {}
        loc = cat.get("location") or ", ".join(cat.get("allLocations") or [])
        sr = p.get("salaryRange") or {}
        lo, hi = (sr.get("min"), sr.get("max")) if sr.get("interval", "per-year-salary") == "per-year-salary" else (None, None)
        if not lo:
            lo, hi = parse_salary(text)
        wt = (p.get("workplaceType") or "").lower()
        jobs.append(Job(
            source="lever",
            native_id=p["id"],
            company=company,
            title=p.get("text", "").strip(),
            url=p.get("hostedUrl", ""),
            description=text,
            location=loc,
            posted_at=iso_from_ms(p.get("createdAt")),
            workplace=wt if wt in ("remote", "hybrid", "onsite") else detect_workplace(loc, p.get("text", ""), text),
            salary_min=lo, salary_max=hi,
            salary_currency=sr.get("currency") or "USD",
        ))
    return jobs


def fetch(entry, http, ctx) -> list[Job]:
    slug, company = entry_slug(entry, "company")
    return parse(http.get(API.format(slug=slug)), company)
