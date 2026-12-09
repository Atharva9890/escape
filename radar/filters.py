"""Hard filters (clearance / citizenship, salary floor, experience) and soft signals (sponsorship)."""
from __future__ import annotations

import re
from typing import Callable, Optional

from .models import Job

CLEARANCE = [
    r"\b(?:active|current|existing)\s+(?:\w+\s+){0,3}(?:security\s+)?clearance",
    r"\b(?:ability|able|eligib\w*)\s+to\s+(?:obtain|get|hold)\s+(?:and\s+maintain\s+)?(?:an?\s+|the\s+)?(?:\w+\s+){0,3}clearance",
    r"\b(?:obtain|maintain|hold)\s+(?:and\s+maintain\s+)?(?:an?\s+|the\s+)?(?:u\.?s\.?\s+)?(?:government\s+|dod\s+)?(?:security\s+)?clearance",
    r"\bclearance\s+(?:is\s+)?required\b",
    r"\bTS/SCI\b", r"\btop[- ]secret\b", r"\bsecret clearance\b", r"\bpublic trust\b", r"\bpolygraph\b",
]
CITIZENSHIP = [
    r"\b(?:must|required to)\s+be\s+(?:a\s+)?(?:u\.?s\.?|united states)\s+(?:citizen|person|national)",
    r"\b(?:u\.?s\.?|united states)\s+citizenship\s+(?:is\s+)?(?:required|is a requirement|needed)",
    r"\b(?:only\s+)?(?:u\.?s\.?|united states)\s+citizens\s+(?:only|are eligible|will be considered)",
    r"\brequires?\s+(?:u\.?s\.?|united states)\s+citizenship",
    r"\bITAR\b",
    r"\b(?:green card|permanent resident)\s+(?:holders?\s+)?(?:only|required)",
]
NO_SPONSOR = [
    r"\b(?:not|unable to|cannot|can't|won't|will not|do not|does not|is not able to|are not able to)\s+(?:be\s+able\s+to\s+)?(?:currently\s+)?(?:provide|offer|support|consider)?\s*(?:\w+\s+){0,2}(?:visa\s+|immigration\s+|employment\s+)?sponsor",
    r"\bsponsorship\s+(?:is\s+|will\s+)?(?:not|un)\s*(?:be\s+)?(?:available|provided|offered|possible)",
    r"\bwithout\s+(?:the\s+need\s+for\s+)?(?:current\s+or\s+future\s+|now\s+or\s+in\s+the\s+future\s+)?(?:visa\s+|employer\s+)?sponsorship",
    r"\bno\s+(?:visa\s+)?sponsorship\b",
]
YES_SPONSOR = [
    r"\bvisa sponsorship\s+(?:is\s+)?(?:available|provided|offered)",
    r"\b(?:we|will|can|able to)\s+(?:\w+\s+)?sponsor\s+(?:visas?|h-?1b|work)",
    r"\bh-?1b\s+(?:sponsorship|transfer)s?\s+(?:is\s+|are\s+)?(?:available|welcome|supported|offered)",
    r"\bopen to (?:visa )?sponsorship\b",
]

_c = lambda pats: [re.compile(p, re.IGNORECASE) for p in pats]
_CLEAR, _CIT, _NO, _YES = _c(CLEARANCE), _c(CITIZENSHIP), _c(NO_SPONSOR), _c(YES_SPONSOR)


def _first(pats, text) -> Optional[str]:
    for p in pats:
        m = p.search(text)
        if m:
            return m.group(0)
    return None


def sponsorship(text: str) -> Optional[bool]:
    if _first(_NO, text):
        return False
    if _first(_YES, text):
        return True
    return None


def title_filter(cfg: dict) -> Callable[[str], bool]:
    inc = [re.compile(p, re.IGNORECASE) for p in cfg.get("include", [])]
    exc = [re.compile(p, re.IGNORECASE) for p in cfg.get("exclude", [])]

    def ok(title: str) -> bool:
        if exc and any(p.search(title) for p in exc):
            return False
        return not inc or any(p.search(title) for p in inc)
    return ok


_STATES = ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY "
           "NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC").split()
_STATE_NAMES = ("alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|"
                "illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|"
                "mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|new york|"
                "north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|"
                "south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming")
_US = re.compile(rf"\b(united states|u\.s\.a?\.?|usa|us|{_STATE_NAMES}|san francisco|bay area|seattle|nyc|"
                 r"silicon valley|sunnyvale|mountain view|palo alto|menlo park|san jose|los angeles|boston|austin|"
                 r"chicago|denver|atlanta|miami|dallas|houston|portland|pittsburgh|philadelphia|washington d\.?c)\b"
                 rf"|(?:,|\b)\s*(?-i:{'|'.join(_STATES)})\b", re.IGNORECASE)
_FOREIGN = re.compile(r"\b(canada|toronto|vancouver|montreal|mexico|brazil|uk|united kingdom|london|ireland|dublin|"
                      r"germany|berlin|munich|france|paris|netherlands|amsterdam|spain|madrid|barcelona|poland|"
                      r"portugal|lisbon|india|bangalore|bengaluru|hyderabad|pune|singapore|japan|tokyo|australia|"
                      r"sydney|emea|apac|latam|europe|israel|tel aviv|korea|seoul|china|argentina|colombia)\b",
                      re.IGNORECASE)


def is_us(location: str) -> bool:
    """US (or US-remote) location? Multi-location postings count if any location is in the US."""
    loc = location or ""
    if _US.search(loc):
        return True
    if _FOREIGN.search(loc):
        return False
    return bool(re.search(r"\bremote\b|anywhere", loc, re.IGNORECASE)) or not loc.strip()


def location_filter(cfg: dict) -> Callable[[Job], bool]:
    if cfg.get("us_only"):
        return lambda job: is_us(job.location)
    allow = [re.compile(p, re.IGNORECASE) for p in cfg.get("allow", [])]

    def ok(job: Job) -> bool:
        if not allow or job.workplace == "remote" and cfg.get("always_allow_remote", True):
            return True
        hay = f"{job.location} {job.title}"
        return not job.location or any(p.search(hay) for p in allow)
    return ok


def hard_filter(job: Job, f: dict) -> Optional[str]:
    """Return a reason string if the job should be filtered out, else None."""
    text = job.description or ""
    if f.get("exclude_clearance", True):
        hit = _first(_CLEAR, text) or _first(_CLEAR, job.title)
        if hit:
            return f"clearance: “{hit.strip()}”"
    if f.get("exclude_citizenship", True):
        hit = _first(_CIT, text)
        if hit:
            return f"citizenship: “{hit.strip()}”"
    floor = f.get("salary_floor")
    if floor and job.salary_max and job.salary_max < floor:
        return f"salary: max ${job.salary_max:,.0f} < floor ${floor:,.0f}"
    if f.get("unknown_salary") == "exclude" and floor and not job.salary_max:
        return "salary: not listed"
    max_years = f.get("max_years_required")
    if max_years is not None and job.years is not None and job.years > max_years:
        return f"experience: {job.years}+ yrs > {max_years}"
    if f.get("require_sponsorship") and job.sponsors is False:
        return "sponsorship: not offered"
    return None
