"""JSON-file storage: data/jobs.json (every job ever seen) and data/runs.json (run log)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .companies import company_key
from .text import parse_iso


class Store:
    def __init__(self, data_dir: Path):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.jobs_path = self.dir / "jobs.json"
        self.runs_path = self.dir / "runs.json"
        self.companies_path = self.dir / "applied_companies.json"
        self.meta_path = self.dir / "meta.json"
        self.jobs: dict[str, dict] = self._load(self.jobs_path, {})
        self.runs: list[dict] = self._load(self.runs_path, [])
        # company key -> {name, first, last, count, sources}
        self.companies: dict[str, dict] = self._load(self.companies_path, {})
        self.meta: dict = self._load(self.meta_path, {})
        self.warm_path = self.dir / "warm_companies.json"
        self.warm: dict[str, dict] = self._load(self.warm_path, {})   # key -> {name, note, date, source}
        for j in self.jobs.values():   # migrate jobs stored before base_reason existed
            if "base_reason" not in j:
                fr = j.get("filtered_reason")
                j["base_reason"] = None if (fr or "").startswith("already applied") else fr

    @staticmethod
    def _load(path: Path, default):
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        return default

    def upsert(self, job: dict, now: str) -> bool:
        """Insert or refresh a job. Returns True if it is new.
        A stored job with the same URL under a different id (renamed company, board moved)
        is merged into this one, keeping its applied / first-seen state."""
        old = self.jobs.get(job["id"])
        if not old and job.get("url"):
            dup = next((k for k, j in self.jobs.items() if j.get("url") == job["url"]), None)
            if dup:
                old = self.jobs.pop(dup)
        if old:
            job["first_seen"] = old.get("first_seen", now)
            job["applied_at"] = old.get("applied_at")
            job["dismissed"] = old.get("dismissed", False)
        else:
            job["first_seen"] = now
            job.setdefault("applied_at", None)
            job.setdefault("dismissed", False)
        job["last_seen"] = now
        self.jobs[job["id"]] = job
        return old is None

    def set_applied(self, job_id: str, applied: bool) -> bool:
        j = self.jobs.get(job_id)
        if not j:
            return False
        j["applied_at"] = datetime.now(timezone.utc).isoformat() if applied else None
        if applied:
            self.add_company(j.get("company", ""), j["applied_at"][:10], "dashboard")
        return True

    # ---------------------------------------------------------- applied companies
    def add_company(self, name: str, date: str | None = None, source: str = "manual") -> str | None:
        key = company_key(name)
        if not key:
            return None
        date = (date or datetime.now(timezone.utc).date().isoformat())[:10]
        c = self.companies.setdefault(key, {"name": name.strip(), "first": date, "last": date, "count": 0, "sources": []})
        c["first"], c["last"] = min(c["first"], date), max(c["last"], date)
        c["count"] += 1
        if source not in c["sources"]:
            c["sources"].append(source)
        return key

    def add_warm(self, name: str, note: str = "", date: str | None = None, source: str = "manual") -> str | None:
        """A company that has interviewed you / sent an assessment: never hidden, ranked first."""
        key = company_key(name)
        if not key:
            return None
        w = self.warm.setdefault(key, {"name": name.strip(), "note": note, "date": (date or "")[:10], "source": source})
        if note and note not in w["note"]:
            w["note"] = f"{w['note']}; {note}".strip("; ")
        if date and date[:10] > (w.get("date") or ""):
            w["date"] = date[:10]
        return key

    def warm_company(self, name: str) -> dict | None:
        return self.warm.get(company_key(name))

    def remove_company(self, name: str) -> bool:
        return self.companies.pop(company_key(name), None) is not None

    def applied_company(self, name: str) -> dict | None:
        return self.companies.get(company_key(name))

    def seed_applied(self, entries: list) -> int:
        """Mark jobs applied from config `already_applied` (URL fragments or job ids),
        so roles applied to outside the dashboard aren't shown as new."""
        n = 0
        for e in entries or []:
            frag = (e if isinstance(e, str) else e.get("match", "")).strip().lower()
            when = None if isinstance(e, str) else str(e.get("date") or "") or None
            if not frag:
                continue
            for j in self.jobs.values():
                if not j.get("applied_at") and (j["id"].lower() == frag or frag in (j.get("url") or "").lower()):
                    j["applied_at"] = when or datetime.now(timezone.utc).isoformat()
                    self.add_company(j.get("company", ""), j["applied_at"][:10], "config")
                    n += 1
        return n

    def prune(self, retention_days: int) -> int:
        """Drop unapplied jobs not seen for retention_days. Applied jobs are kept forever."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
        old = [k for k, j in self.jobs.items()
               if not j.get("applied_at") and (parse_iso(j.get("last_seen")) or cutoff) < cutoff]
        for k in old:
            del self.jobs[k]
        return len(old)

    def save(self) -> None:
        for path, obj in ((self.jobs_path, self.jobs), (self.runs_path, self.runs),
                          (self.companies_path, self.companies), (self.meta_path, self.meta),
                          (self.warm_path, self.warm)):
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
