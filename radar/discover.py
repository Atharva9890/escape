"""`radar discover`: find which ATS (Greenhouse / Ashby / Lever) each candidate company uses,
keep boards that have at least one role you'd target in the US, and write boards/discovered.yaml.
The daily run then scans those boards too."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import yaml

from .companies import company_key
from .filters import is_us, title_filter
from .http import Http

PROBES = {
    "greenhouse": ("https://boards-api.greenhouse.io/v1/boards/{s}/jobs",
                   lambda d: [(j.get("title", ""), (j.get("location") or {}).get("name", "")) for j in d.get("jobs", [])]),
    "ashby": ("https://api.ashbyhq.com/posting-api/job-board/{s}",
              lambda d: [(j.get("title", ""), j.get("location", "")) for j in d.get("jobs", []) if j.get("isListed", True)]),
    "lever": ("https://api.lever.co/v0/postings/{s}?mode=json",
              lambda d: [(p.get("text", ""), (p.get("categories") or {}).get("location", "")) for p in d]),
}
KEY = {"greenhouse": "board", "ashby": "org", "lever": "company"}


def candidates(path: Path) -> list[tuple[str, list[str]]]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    items = [x for group in (raw.values() if isinstance(raw, dict) else [raw]) for x in (group or [])]
    out, seen = [], set()
    for it in items:
        if isinstance(it, dict):
            name, hint = next(iter(it.items()))
            slugs = [s.strip() for s in str(hint).split(",") if s.strip()]
        else:
            name, slugs = str(it), []
        base = re.sub(r"[^a-z0-9 ]", "", str(name).lower()).strip()
        slugs += [base.replace(" ", ""), base.replace(" ", "-")]
        slugs = list(dict.fromkeys(s for s in slugs if s))
        k = company_key(str(name))
        if k and k not in seen:
            seen.add(k)
            out.append((str(name), slugs))
    return out


def probe(name: str, slugs: list[str], http: Http, title_ok) -> dict | None:
    for ats in ("greenhouse", "ashby", "lever"):
        url, parse = PROBES[ats]
        for s in slugs:
            try:
                rows = parse(http.get(url.format(s=s)))
            except Exception:  # noqa: BLE001 — 404 = not on this ATS
                continue
            if not rows:
                continue
            relevant = sum(1 for t, loc in rows if title_ok(t) and is_us(loc))
            return {"ats": ats, "slug": s, "name": name, "open": len(rows), "relevant": relevant}
    return None


def discover(cfg: dict, cand_path: Path, out_path: Path, workers: int = 12, known: set | None = None) -> dict:
    http = Http(timeout=20, retries=1)
    title_ok = title_filter(cfg.get("roles", {}))
    cands = [c for c in candidates(cand_path) if company_key(c[0]) not in (known or set())]
    found, missing = [], []
    print(f"Probing {len(cands)} companies on Greenhouse / Ashby / Lever…")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(probe, n, s, http, title_ok): n for n, s in cands}
        for f in as_completed(futs):
            r = f.result()
            if r and r["relevant"] > 0:
                found.append(r)
                print(f"  ✓ {r['name']:<28} {r['ats']:<10} {r['slug']:<24} {r['relevant']:>4} relevant / {r['open']} open")
            else:
                missing.append(futs[f] if not r else f"{futs[f]} (0 relevant)")
    by_ats: dict[str, list] = {}
    for r in sorted(found, key=lambda r: r["name"].lower()):
        by_ats.setdefault(r["ats"], []).append({KEY[r["ats"]]: r["slug"], "name": r["name"]})
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("# Written by `python -m radar discover`. Safe to edit or delete entries.\n"
                        + yaml.safe_dump(by_ats, sort_keys=False, allow_unicode=True), encoding="utf-8")
    print(f"\n{len(found)} boards with roles for you → {out_path}")
    print(f"{len(missing)} not found on these ATSs (custom career sites, Workday, or a different slug).")
    return {"found": len(found), "missing": sorted(missing)}
