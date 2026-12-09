"""Small text helpers: HTML -> text, salary / experience / workplace parsing."""
from __future__ import annotations

import html
import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Optional


class _Stripper(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "tr", "section"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCK:
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("• ")

    def handle_endtag(self, tag):
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(raw: str) -> str:
    if not raw:
        return ""
    # Greenhouse double-escapes its HTML (&lt;p&gt;...), so unescape first.
    if "&lt;" in raw:
        raw = html.unescape(raw)
    p = _Stripper()
    p.feed(raw)
    text = "".join(p.parts).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


# ---------------------------------------------------------------- salary
_NUM = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?\s?[kK])"
_SAL = re.compile(rf"\$\s?{_NUM}\s*(?:USD)?\s*(?:-|–|—|to)\s*(?:USD\s*)?\$?\s?{_NUM}")


def _money(s: str) -> float:
    s = s.replace(",", "").strip()
    if s[-1] in "kK":
        return float(s[:-1].strip()) * 1000
    return float(s)


def parse_salary(text: str) -> tuple[Optional[float], Optional[float]]:
    """First plausible annual USD range in text, e.g. '$136,000 - $240,000' or '$130K–$170K'."""
    for m in _SAL.finditer(text or ""):
        lo, hi = _money(m.group(1)), _money(m.group(2))
        if 20_000 <= lo <= hi <= 2_000_000:
            return lo, hi
    return None, None


def fmt_salary(lo: Optional[float], hi: Optional[float]) -> str:
    if not lo and not hi:
        return ""
    f = lambda v: f"${round(v / 1000)}K"
    return f"{f(lo)}–{f(hi)}" if lo and hi and lo != hi else f(lo or hi)


# ---------------------------------------------------------------- experience
_YEARS = re.compile(
    r"(\d{1,2})\s*\+?\s*(?:(?:-|–|to)\s*(\d{1,2})\s*\+?\s*)?(?:years|yrs)\b(?:\s+of)?(?:\s+\w+){0,4}\s+(?:experience|exp\b)",
    re.IGNORECASE,
)


def parse_years(text: str) -> Optional[int]:
    """Minimum years of experience asked for (first mention), or None."""
    for m in _YEARS.finditer(text or ""):
        n = int(m.group(1))
        if 0 <= n <= 20:
            return n
    return None


def years_bucket(n: Optional[int]) -> str:
    if n is None:
        return ""
    if n < 2:
        return "0-2 yrs"
    if n < 5:
        return "2-5 yrs"
    if n < 8:
        return "5-8 yrs"
    return "8+ yrs"


# ---------------------------------------------------------------- workplace
def detect_workplace(location: str, title: str = "", text: str = "") -> Optional[str]:
    head = f"{title} {location}".lower()
    if "hybrid" in head:
        return "hybrid"
    if "remote" in head:
        return "remote"
    body = (text or "")[:3000].lower()
    if re.search(r"\bhybrid\b", body):
        return "hybrid"
    if re.search(r"\b(fully remote|remote[- ]first|100% remote|work from anywhere)\b", body):
        return "remote"
    return "onsite" if location else None


# ---------------------------------------------------------------- dates
def iso_from_ms(ms) -> Optional[str]:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).isoformat()
    except (TypeError, ValueError):
        return None


def parse_iso(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def workday_posted(text: str, now: Optional[datetime] = None) -> Optional[str]:
    """'Posted Today' / 'Posted Yesterday' / 'Posted 3 Days Ago' / 'Posted 30+ Days Ago'."""
    now = now or datetime.now(timezone.utc)
    t = (text or "").lower()
    if "today" in t:
        days = 0
    elif "yesterday" in t:
        days = 1
    else:
        m = re.search(r"(\d+)\+?\s*days?", t)
        if not m:
            return None
        days = int(m.group(1))
    return (now - timedelta(days=days)).isoformat()
