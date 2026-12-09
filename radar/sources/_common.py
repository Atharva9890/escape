from __future__ import annotations

from datetime import datetime
from typing import Optional

from ..text import parse_iso


def entry_slug(entry, key: str) -> tuple[str, str]:
    """Config entries may be a bare slug ('stripe') or {key: 'stripe', name: 'Stripe'}."""
    if isinstance(entry, str):
        return entry, entry.replace("-", " ").title()
    s = entry[key]
    return s, entry.get("name") or s.replace("-", " ").title()


def is_recent(posted_at: Optional[str], ctx: dict) -> bool:
    """True if posted after the lookback cutoff, or if the date is unknown."""
    cutoff: Optional[datetime] = ctx.get("cutoff")
    d = parse_iso(posted_at)
    return cutoff is None or d is None or d >= cutoff


def title_ok(title: str, ctx: dict) -> bool:
    f = ctx.get("title_ok")
    return f(title) if f else True
