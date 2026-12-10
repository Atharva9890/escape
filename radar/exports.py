"""Files for you and for other tools:
  site/queue.csv / queue.json   best open role at each company you haven't applied to, best first
  site/today.csv                today's short list: top N of the queue (fresh + high fit + warm first), with a referral note
  site/applied_companies.txt    every company you've applied to (a blocklist for any auto-apply tool)
"""
from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta, timezone

from .store import Store
from .text import parse_iso
from .companies import company_key
from .outreach import note


def is_open(job: dict, store: Store, grace_hours: int = 36) -> bool:
    """Still listed? With full-window scans, a role missing from the latest run has closed."""
    if not store.runs:
        return True
    last_run = parse_iso(store.runs[-1]["at"])
    seen = parse_iso(job.get("last_seen"))
    return not (last_run and seen) or seen >= last_run - timedelta(hours=grace_hours)


def queue(store: Store, min_score: int = 0) -> list[dict]:
    """One role per company: the highest-priority open, unfiltered, unapplied role."""
    best: dict[str, dict] = {}
    for j in store.jobs.values():
        if j.get("filtered_reason") or j.get("applied_at") or j.get("dismissed") or not is_open(j, store):
            continue
        if j.get("score", 0) < min_score:
            continue
        k = company_key(j.get("company"))
        if k and (k not in best or j.get("priority", 0) > best[k].get("priority", 0)):
            best[k] = j
    return sorted(best.values(), key=lambda j: -j.get("priority", 0))


def write_exports(cfg: dict, store: Store) -> int:
    from .pipeline import paths
    site = paths(cfg)[1].parent
    site.mkdir(parents=True, exist_ok=True)
    qc = cfg.get("queue", {})
    q = queue(store, qc.get("min_score", 65))
    cols = ["company", "title", "url", "score", "priority", "best_resume", "level", "location", "posted_at", "warm", "id"]
    with open(site / "queue.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(q)
    with open(site / "today.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols + ["referral_note"], extrasaction="ignore")
        w.writeheader()
        for j in q[: qc.get("daily", 25)]:
            w.writerow({**j, "referral_note": note(j)})
    (site / "queue.json").write_text(json.dumps([{c: j.get(c) for c in cols} for j in q], indent=1), encoding="utf-8")
    names = sorted({c["name"] for c in store.companies.values()}, key=str.lower)
    (site / "applied_companies.txt").write_text("\n".join(names) + "\n", encoding="utf-8")
    return len(q)
