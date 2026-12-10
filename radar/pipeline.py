"""Job Radar daily run: fetch -> recent -> relevant -> filter -> score -> store -> dashboard."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from .filters import hard_filter, location_filter, sponsorship, title_filter
from .http import Http
from .models import Job
from .scoring import Profile, load_profile, score_job
from .sources import FETCHERS
from .sources._common import is_recent
from .store import Store
from .text import parse_years

MAX_DESC = 15_000


def load_config(path: Path) -> dict:
    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    cfg["_root"] = Path(path).resolve().parent
    return cfg


def paths(cfg: dict) -> tuple[Path, Path]:
    root = cfg["_root"]
    out = cfg.get("output", {})
    return root / out.get("data_dir", "data"), root / out.get("dashboard", "site/index.html")


def profile_of(cfg: dict) -> Profile:
    return load_profile(cfg["_root"] / cfg.get("profile", "profile.yaml"))


def evaluate(job: Job, cfg: dict, profile: Profile, loc_ok=None) -> Job:
    """Everything derived from the description; safe to re-run (see `radar rescore`)."""
    job.years = parse_years(job.description)
    job.sponsors = sponsorship(job.description)
    job.filtered_reason = hard_filter(job, cfg.get("filters", {}))
    loc_ok = loc_ok or location_filter(cfg.get("locations", {}))
    if not job.filtered_reason and not loc_ok(job):
        job.filtered_reason = f"location: {job.location}"
    score_job(job, profile, cfg.get("scoring", {}).get("max_skills", 15))
    return job


def _entries(cfg: dict):
    for ats, items in (cfg.get("sources") or {}).items():
        if ats not in FETCHERS:
            print(f"  ! unknown source type '{ats}' (known: {', '.join(FETCHERS)})")
            continue
        for e in items or []:
            yield ats, e


def _label(ats, e) -> str:
    if isinstance(e, str):
        return f"{ats}:{e}"
    return f"{ats}:{e.get('name') or e.get('board') or e.get('company') or e.get('org') or e.get('query') or e.get('actor') or e.get('url')}"


def fetch_all(cfg: dict, ctx: dict, http: Http | None = None) -> tuple[list[Job], list[str], int]:
    http = http or Http()
    entries = list(_entries(cfg))
    jobs, errors, ok = [], [], 0
    with ThreadPoolExecutor(max_workers=cfg.get("run", {}).get("workers", 8)) as pool:
        futs = {pool.submit(FETCHERS[ats], e, http, ctx): _label(ats, e) for ats, e in entries}
        for f in as_completed(futs):
            label = futs[f]
            try:
                got = f.result()
                jobs.extend(got)
                ok += 1
                print(f"  ✓ {label}: {len(got)} postings")
            except Exception as ex:  # noqa: BLE001 — one dead board must not stop the run
                errors.append(f"{label}: {type(ex).__name__}: {str(ex)[:160]}")
                print(f"  ✗ {label}: {type(ex).__name__}: {str(ex)[:160]}")
    return jobs, errors, ok


def run(cfg: dict, jobs: list[Job] | None = None, http: Http | None = None) -> dict:
    """Run once. Pass `jobs` to skip fetching (demo / tests)."""
    t0 = time.time()
    now = datetime.now(timezone.utc)
    lookback = cfg.get("run", {}).get("lookback_hours", 24)
    title_ok = title_filter(cfg.get("roles", {}))
    ctx = {"cutoff": now - timedelta(hours=lookback) if lookback else None, "title_ok": title_ok}

    errors, ok = [], 0
    if jobs is None:
        print(f"Fetching from {sum(1 for _ in _entries(cfg))} job boards…")
        jobs, errors, ok = fetch_all(cfg, ctx, http)

    data_dir, dash = paths(cfg)
    store = Store(data_dir)
    profile = profile_of(cfg)
    loc_ok = location_filter(cfg.get("locations", {}))

    fetched = len(jobs)
    seen: set[str] = set()
    recent = relevant = new = filtered = 0
    for job in jobs:
        if job.id in seen:
            continue
        seen.add(job.id)
        if not is_recent(job.posted_at, ctx):
            continue
        recent += 1
        if not title_ok(job.title):
            continue
        relevant += 1
        job.description = job.description[:MAX_DESC]
        evaluate(job, cfg, profile, loc_ok)
        filtered += bool(job.filtered_reason)
        new += store.upsert(job.to_dict(), now.isoformat())

    store.seed_applied(cfg.get("already_applied", []))
    pruned = store.prune(cfg.get("run", {}).get("retention_days", 120))
    stats = {
        "at": now.isoformat(), "sources_ok": ok, "sources_failed": len(errors),
        "fetched": fetched, "recent": recent, "relevant": relevant, "new": new,
        "filtered": filtered, "kept": relevant - filtered, "pruned": pruned,
        "seconds": round(time.time() - t0, 1), "errors": errors[:50],
    }
    store.runs.append(stats)
    store.save()

    from .dashboard import render
    render(cfg, store, profile, dash)
    print(f"\nFetched {fetched} · last {lookback}h: {recent} · relevant: {relevant} "
          f"· filtered out: {filtered} · new: {new} · errors: {len(errors)}")
    print(f"Dashboard → {dash}")
    return stats


def rescore(cfg: dict) -> int:
    """Re-run filters and scoring over every stored job (after editing resumes or config)."""
    data_dir, dash = paths(cfg)
    store = Store(data_dir)
    profile = profile_of(cfg)
    loc_ok = location_filter(cfg.get("locations", {}))
    from .sources.amazon import _brand
    for jid, d in store.jobs.items():
        if d.get("source") == "amazon":
            d["company"] = _brand(d.get("company"))  # ids keep their old slug; harmless
        job = evaluate(Job.from_dict(d), cfg, profile, loc_ok)
        d.update({k: v for k, v in job.to_dict().items() if k != "id"})
    store.seed_applied(cfg.get("already_applied", []))
    store.save()
    from .dashboard import render
    render(cfg, store, profile, dash)
    return len(store.jobs)
