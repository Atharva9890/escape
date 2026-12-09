"""Greenhouse public Job Board API: boards-api.greenhouse.io/v1/boards/{board}/jobs"""
from __future__ import annotations

from ..models import Job
from ..text import detect_workplace, html_to_text, parse_salary
from ._common import entry_slug

API = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"


def parse(data: dict, board: str, company: str) -> list[Job]:
    jobs = []
    for j in data.get("jobs", []):
        text = html_to_text(j.get("content", ""))
        loc = (j.get("location") or {}).get("name", "")
        lo, hi = parse_salary(text)
        jobs.append(Job(
            source="greenhouse",
            native_id=str(j["id"]),
            company=j.get("company_name") or company,
            title=j.get("title", "").strip(),
            url=j.get("absolute_url", ""),
            description=text,
            location=loc,
            posted_at=j.get("first_published") or j.get("updated_at"),
            workplace=detect_workplace(loc, j.get("title", ""), text),
            salary_min=lo, salary_max=hi,
        ))
    return jobs


def fetch(entry, http, ctx) -> list[Job]:
    board, company = entry_slug(entry, "board")
    return parse(http.get(API.format(board=board)), board, company)
