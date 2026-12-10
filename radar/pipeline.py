"""Job Radar run: [gmail sync] -> fetch every open role -> relevant -> filter -> one company at a time
-> score -> store -> dashboard + queue exports."""
from __future__ import annotations

import os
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


def company_block(job: Job, cfg: dict, store: Store | None) -> str | None:
    """One application per company: a company you applied to on/after `block_applied_since` has all
    its other roles hidden until `until`. Warm companies (you've interviewed there) are never hidden."""
    rule = cfg.get("one_per_company") or {}
    if not store or rule.get("enabled", True) is False or job.applied_at:
        return None
    until = str(rule.get("until") or "9999-12-31")
    if datetime.now(timezone.utc).date().isoformat() > until or store.warm_company(job.company):
        return None
    c = store.applied_company(job.company)
    if not c or c["last"] < str(rule.get("block_applied_since") or "0000"):
        return None
    return f"already applied to {c['name']} ({c['last']}, via {', '.join(c['sources'])}): hidden until {until}"


def annotate(job: Job, cfg: dict, store: Store | None) -> None:
    """Company-level context used for ranking: warm lead, or an application older than the block window."""
    job.warm = job.applied_before = None
    if not store:
        return
    w = store.warm_company(job.company)
    if w:
        job.warm = w.get("note") or "interviewed here"
    c = store.applied_company(job.company)
    since = str((cfg.get("one_per_company") or {}).get("block_applied_since") or "0000")
    if c and c["last"] < since:
        job.applied_before = c["last"]


def evaluate(job: Job, cfg: dict, profile: Profile, loc_ok=None, store: Store | None = None) -> Job:
    """Filters + scoring. Description-based checks run when the description is present
    (fresh from a board); stored jobs keep their last result. Safe to re-run."""
    if job.description:
        job.years = parse_years(job.description)
        job.sponsors = sponsorship(job.description)
        job.base_reason = hard_filter(job, cfg.get("filters", {}))
        loc_ok = loc_ok or location_filter(cfg.get("locations", {}))
        if not job.base_reason and not loc_ok(job):
            job.base_reason = f"location: {job.location}"
    job.filtered_reason = job.base_reason or company_block(job, cfg, store)
    annotate(job, cfg, store)
    score_job(job, profile, cfg.get("scoring", {}).get("max_skills", 15))
    return job


def discovered_path(cfg: dict) -> Path:
    return cfg["_root"] / cfg.get("discovered_boards", "boards/discovered.yaml")


def _entries(cfg: dict):
    """Boards from config.yaml plus the ones `radar discover` found (boards/discovered.yaml)."""
    seen = set()
    groups = [cfg.get("sources") or {}]
    dp = discovered_path(cfg)
    if dp.exists() and cfg.get("use_discovered_boards", True):
        groups.append(yaml.safe_load(dp.read_text(encoding="utf-8")) or {})
    for g in groups:
        for ats, items in g.items():
            if ats not in FETCHERS:
                print(f"  ! unknown source type '{ats}' (known: {', '.join(FETCHERS)})")
                continue
            for e in items or []:
                ident = (ats, str(e if isinstance(e, str) else (e.get("board") or e.get("company") or e.get("org")
                                                               or e.get("url") or e.get("query") or e.get("actor"))).lower())
                if ident in seen:
                    continue
                seen.add(ident)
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
    seed_history(cfg, store)
    if cfg.get("gmail", {}).get("enabled") and http is None:
        sync_gmail(cfg, store)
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
        old = store.jobs.get(job.id)
        if old:
            job.applied_at = old.get("applied_at")
        evaluate(job, cfg, profile, loc_ok, store)
        filtered += bool(job.filtered_reason)
        d = job.to_dict()
        d.pop("description", None)   # descriptions aren't stored: every run re-fetches open roles
        new += store.upsert(d, now.isoformat())

    store.seed_applied(cfg.get("already_applied", []))
    _reblock(cfg, store, profile)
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
    from .exports import write_exports
    render(cfg, store, profile, dash)
    q = write_exports(cfg, store)
    window = f"last {lookback}h" if lookback else "open roles"
    print(f"\nFetched {fetched} · {window}: {recent} · relevant: {relevant} · filtered out: {filtered} "
          f"· new: {new} · errors: {len(errors)}")
    print(f"Companies applied to: {len(store.companies)} · new companies with a good role: {q}")
    print(f"Dashboard → {dash}")
    return stats


def _reblock(cfg: dict, store: Store, profile: Profile) -> None:
    """Re-apply company-level rules (block / warm / applied-before) to every stored job."""
    for d in store.jobs.values():
        job = Job.from_dict(d)
        job.filtered_reason = job.base_reason or company_block(job, cfg, store)
        annotate(job, cfg, store)
        score_job(job, profile, cfg.get("scoring", {}).get("max_skills", 15))
        d.update(filtered_reason=job.filtered_reason, warm=job.warm, applied_before=job.applied_before,
                 priority=job.priority)


def seed_history(cfg: dict, store: Store) -> None:
    """Warm companies from history.private.yaml (git-ignored)."""
    p = cfg["_root"] / cfg.get("history", "history.private.yaml")
    if p.exists():
        for w in (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("warm_companies", []):
            w = {"name": w} if isinstance(w, str) else w
            store.add_warm(w["name"], w.get("note", ""), None, "history")


def sync_gmail(cfg: dict, store: Store) -> int:
    """Pull new application emails from Gmail into the applied-companies list. Never fatal."""
    from .gmail import fetch_applied
    g = dict(cfg.get("gmail", {}))
    g["address"] = g.get("address") or os.environ.get("GMAIL_ADDRESS")
    if not g.get("address"):
        from .resume import load_contact
        g["address"] = load_contact(cfg["_root"]).get("gmail_address")
    names = set(g.get("self_names", [])) | {profile_of(cfg).raw.get("name", "").split()[0]}
    last = int(store.meta.get("gmail_last_uid", 0))
    n = 0
    try:
        warm = 0
        for company, when, subject, uid, kind in fetch_applied(g, g.get("since", "2026-06-01"), last, names):
            if kind == "interview":
                warm += bool(store.add_warm(company, f"{subject[:60]} ({when})", when, "gmail"))
            elif store.add_company(company, when, "gmail"):
                n += 1
            last = max(last, uid)
        if warm:
            print(f"Gmail: {warm} interview / assessment emails → warm companies")
        store.meta["gmail_last_uid"] = last
        print(f"Gmail: {n} application emails read · {len(store.companies)} companies applied to so far")
    except Exception as e:  # noqa: BLE001
        print(f"  ! Gmail sync skipped: {e}")
    return n


def rescore(cfg: dict) -> int:
    """Re-run filters and scoring over every stored job (after editing resumes or config)."""
    data_dir, dash = paths(cfg)
    store = Store(data_dir)
    seed_history(cfg, store)
    profile = profile_of(cfg)
    loc_ok = location_filter(cfg.get("locations", {}))
    from .sources.amazon import _brand
    for jid, d in store.jobs.items():
        if d.get("source") == "amazon":
            d["company"] = _brand(d.get("company"))  # ids keep their old slug; harmless
        job = evaluate(Job.from_dict(d), cfg, profile, loc_ok, store)
        d.update({k: v for k, v in job.to_dict().items() if k not in ("id", "description")})
    store.seed_applied(cfg.get("already_applied", []))
    _reblock(cfg, store, profile)
    store.save()
    from .dashboard import render
    from .exports import write_exports
    render(cfg, store, profile, dash)
    write_exports(cfg, store)
    return len(store.jobs)
