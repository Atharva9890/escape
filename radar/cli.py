"""Job Radar: finds, filters and ranks new roles against your 5 resume tracks. You still click Apply.

  python -m radar run                 # daily run: Gmail sync, every open role, one per company, dashboard
  python -m radar top [-n 15]         # best role at each company you haven't applied to
  python -m radar discover            # find hundreds more company boards (boards/candidates.yaml)
  python -m radar gmail-sync [--full] # learn companies you've applied to from Gmail
  python -m radar companies [--add X] [--remove X]   # the applied-companies list
  python -m radar queue               # site/queue.csv + site/applied_companies.txt for other tools
  python -m radar serve               # dashboard on http://localhost:8765 (Apply → tracker, Resume ↓ → DOCX)
  python -m radar resume <job-id>     # tailored 1-page DOCX for one job
  python -m radar explain <id|url>    # why a job got its score, resume and rank
  python -m radar applied <job-id>    # mark applied (--undo to unmark)
  python -m radar rescore             # re-score stored jobs after editing profile.yaml / config.yaml
  python -m radar check               # try every configured board once
  python -m radar demo                # sample dashboard, no network
"""
from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import pipeline
from .dashboard import html, render
from .http import Http
from .sources import FETCHERS
from .store import Store


def _store(cfg) -> Store:
    return Store(pipeline.paths(cfg)[0])


def _expand(cfg, key, default) -> Path:
    p = Path(str(cfg.get(key) or default)).expanduser()
    return p if p.is_absolute() else cfg["_root"] / p


def make_resume(cfg, job: dict) -> Path:
    from .resume import build_docx, load_contact, safe_name
    profile = pipeline.profile_of(cfg)
    track = next((t.id for t in profile.tracks if t.short == job.get("best_resume")), profile.tracks[0].id)
    out = _expand(cfg, "resumes_dir", "out/resumes") / f"{safe_name(profile.raw.get('name', 'Resume'))}_{safe_name(job['company'])}.docx"
    return build_docx(profile.raw, load_contact(cfg["_root"]), track, job.get("skills", []), out)


def log_applied(cfg, job: dict) -> None:
    if not cfg.get("tracker_xlsx"):
        return
    try:
        from .tracker import append
        if append(_expand(cfg, "tracker_xlsx", ""), job):
            print(f"  + tracker: {job['company']} — {job['title']}")
    except Exception as e:  # noqa: BLE001 — tracker problems must not break the dashboard
        print(f"  ! tracker not updated: {e}")


def cmd_run(cfg, args):
    stats = pipeline.run(cfg)
    if stats["sources_ok"] == 0 and stats["sources_failed"]:
        sys.exit("Every source failed — check network access and board slugs (`python -m radar check`).")


def cmd_top(cfg, args):
    from .exports import queue
    jobs = queue(_store(cfg))   # best open role per company you haven't applied to
    for i, j in enumerate(jobs[: args.n], 1):
        flag = (" 🔥" if j.get("warm") else "") + (" ★" if j.get("preferred") else "")
        warn = "  [no sponsorship]" if j.get("sponsors") is False else ""
        posted = (j.get("posted_at") or "")[:10]
        warn += f"  posted {posted}" if posted else ""
        print(f"{i:>2}. {j['score']:>3}%  {j['company']}{flag} — {j['title']}  ({j.get('best_resume')} resume, {j.get('level')}){warn}")
        print(f"       {j['url']}")
    if not jobs:
        print("Nothing new. Run `python -m radar run` first.")


def cmd_gmail(cfg, args):
    store = _store(cfg)
    if args.full:
        store.meta["gmail_last_uid"] = 0
    pipeline.sync_gmail(cfg, store)
    store.save()
    pipeline.rescore(cfg)
    print(f"{len(store.companies)} companies now blocked until {(cfg.get('one_per_company') or {}).get('until', '—')}")


def cmd_companies(cfg, args):
    store = _store(cfg)
    for n in args.add or []:
        store.add_company(n, None, "manual")
    for n in args.remove or []:
        print(("  - removed " if store.remove_company(n) else "  ! not in list: ") + n)
    if args.add or args.remove:
        store.save()
        pipeline.rescore(cfg)
    rows = sorted(store.companies.values(), key=lambda c: c["last"], reverse=True)
    for c in rows[: args.n]:
        print(f"  {c['last']}  {c['name']:<32} x{c['count']:<3} {', '.join(c['sources'])}")
    print(f"{len(rows)} companies applied to.")


def cmd_discover(cfg, args):
    from .companies import company_key
    from .discover import discover
    known = {company_key(pipeline._label(a, e).split(":", 1)[1]) for a, e in pipeline._entries(cfg)} if args.skip_known else set()
    discover(cfg, cfg["_root"] / args.candidates, pipeline.discovered_path(cfg), known=known)
    print("Next: python -m radar run")


def cmd_queue(cfg, args):
    from .exports import queue, write_exports
    n = write_exports(cfg, _store(cfg))
    site = pipeline.paths(cfg)[1].parent
    print(f"{n} companies in the queue → {site / 'queue.csv'}  (blocklist: {site / 'applied_companies.txt'})")


def cmd_explain(cfg, args):
    from .models import Job
    from .scoring import priority_parts, score_job
    store, profile = _store(cfg), pipeline.profile_of(cfg)
    for q in args.ids:
        hits = [d for k, d in store.jobs.items() if q == k or q in (d.get("url") or "")]
        if not hits:
            print(f"  ! nothing matches {q}")
            continue
        job = Job.from_dict(hits[0])
        score_job(job, profile, cfg.get("scoring", {}).get("max_skills", 15))
        need = set(job.skills)
        print(f"\n{job.company} — {job.title}  [{job.id}]")
        print(f"  key skills from the posting: {', '.join(job.skills) or '(none found)'}")
        print("  resume fit:")
        for t in sorted(profile.tracks, key=lambda t: -job.scores.get(t.short, 0)):
            mark = "→" if t.short == job.best_resume else " "
            print(f"   {mark} {t.short:<9} {job.scores.get(t.short, 0):>3}%   has: {', '.join(sorted(need & t.skills)) or '-'}")
            print(f"     {'':<9}       missing: {', '.join(sorted(need - t.skills)) or '-'}   (own-line emphasis: {len(need & t.focus)})")
        print("  priority:")
        for why, pts in priority_parts(job, profile):
            print(f"     {pts:+6.0f}  {why}")
        print(f"     = {sum(p for _, p in priority_parts(job, profile)):.0f}")
        if job.filtered_reason:
            print(f"  filtered: {job.filtered_reason}")


def cmd_resume(cfg, args):
    store = _store(cfg)
    for jid in args.ids:
        if jid not in store.jobs:
            print(f"  ! no job with id {jid}")
            continue
        print(f"  ✓ {make_resume(cfg, store.jobs[jid])}")


def cmd_rescore(cfg, args):
    print(f"Re-scored {pipeline.rescore(cfg)} jobs → {pipeline.paths(cfg)[1]}")


def cmd_applied(cfg, args):
    store = _store(cfg)
    for jid in args.ids:
        if not store.set_applied(jid, not args.undo):
            print(f"  ! no job with id {jid}")
        elif not args.undo:
            log_applied(cfg, store.jobs[jid])
    store.save()
    render(cfg, store, pipeline.profile_of(cfg), pipeline.paths(cfg)[1])
    print(f"Applied: {sum(1 for j in store.jobs.values() if j.get('applied_at'))}")


def cmd_check(cfg, args):
    ctx = {"cutoff": None, "title_ok": lambda t: False}  # list only; skip detail fetches
    http = Http(retries=1)
    bad = 0
    for ats, e in pipeline._entries(cfg):
        label = pipeline._label(ats, e)
        try:
            n = len(FETCHERS[ats](e, http, ctx))
            if ats in ("greenhouse", "lever", "ashby") and n == 0:
                bad += 1
                print(f"  ⚠ {label}: 0 open postings, probably not this ATS (or the wrong slug)")
            else:
                print(f"  ✓ {label}: {n} open postings" if ats in ("greenhouse", "lever", "ashby") else f"  ✓ {label}: reachable")
        except Exception as ex:  # noqa: BLE001
            bad += 1
            print(f"  ✗ {label}: {type(ex).__name__}: {str(ex)[:160]}")
    print(f"\n{bad} board(s) to fix or remove in config.yaml." if bad else "\nAll boards reachable.")


def cmd_demo(cfg, args):
    import shutil
    from .demo import sample_jobs
    cfg = dict(cfg)
    cfg["output"] = {"data_dir": "demo/data", "dashboard": "demo/index.html"}
    shutil.rmtree(cfg["_root"] / "demo" / "data", ignore_errors=True)
    pipeline.run(cfg, jobs=sample_jobs(args.n))


def cmd_serve(cfg, args):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body: bytes, ctype="text/html; charset=utf-8", extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                return self._send(200, html(cfg, _store(cfg), pipeline.profile_of(cfg)).encode())
            if u.path == "/api/resume":
                jid = parse_qs(u.query).get("id", [""])[0]
                job = _store(cfg).jobs.get(jid)
                if not job:
                    return self._send(404, b"unknown job", "text/plain")
                try:
                    out = make_resume(cfg, job)
                except Exception as e:  # noqa: BLE001
                    return self._send(500, f"resume build failed: {e}".encode(), "text/plain")
                return self._send(200, out.read_bytes(),
                                  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                                  {"Content-Disposition": f'attachment; filename="{out.name}"'})
            self._send(404, b"not found", "text/plain")

        def do_POST(self):
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                store = _store(cfg)
                jid = body.get("id")
                if self.path == "/api/applied":
                    ok = store.set_applied(jid, bool(body.get("applied")))
                    if ok and body.get("applied"):
                        log_applied(cfg, store.jobs[jid])
                elif self.path == "/api/dismiss" and jid in store.jobs:
                    store.jobs[jid]["dismissed"], ok = True, True
                else:
                    ok = False
                if ok:
                    store.save()
                self._send(200 if ok else 404, json.dumps({"ok": ok}).encode(), "application/json")
            except (ValueError, KeyError) as e:
                self._send(400, json.dumps({"error": str(e)}).encode(), "application/json")

    srv = ThreadingHTTPServer(("127.0.0.1", args.port), H)
    print(f"Job Radar → http://localhost:{args.port}  (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def main(argv=None):
    p = argparse.ArgumentParser(prog="radar", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-c", "--config", default="config.yaml")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run").set_defaults(f=cmd_run)
    t = sub.add_parser("top"); t.add_argument("-n", type=int, default=15); t.set_defaults(f=cmd_top)
    g = sub.add_parser("gmail-sync", help="learn applied companies from Gmail"); g.add_argument("--full", action="store_true", help="re-read all mail since gmail.since"); g.set_defaults(f=cmd_gmail)
    c = sub.add_parser("companies", help="list / edit companies you've applied to")
    c.add_argument("--add", nargs="*"); c.add_argument("--remove", nargs="*"); c.add_argument("-n", type=int, default=50); c.set_defaults(f=cmd_companies)
    dv = sub.add_parser("discover", help="find more company job boards"); dv.add_argument("--candidates", default="boards/candidates.yaml")
    dv.add_argument("--all", dest="skip_known", action="store_false", help="also re-probe companies already in config"); dv.set_defaults(f=cmd_discover)
    sub.add_parser("queue", help="write queue.csv / applied_companies.txt").set_defaults(f=cmd_queue)
    x = sub.add_parser("explain", help="why a job got its score / resume (id or URL fragment)"); x.add_argument("ids", nargs="+"); x.set_defaults(f=cmd_explain)
    r = sub.add_parser("resume"); r.add_argument("ids", nargs="+"); r.set_defaults(f=cmd_resume)
    sub.add_parser("rescore").set_defaults(f=cmd_rescore)
    sub.add_parser("check").set_defaults(f=cmd_check)
    s = sub.add_parser("serve"); s.add_argument("--port", type=int, default=8765); s.set_defaults(f=cmd_serve)
    a = sub.add_parser("applied"); a.add_argument("ids", nargs="+"); a.add_argument("--undo", action="store_true"); a.set_defaults(f=cmd_applied)
    d = sub.add_parser("demo"); d.add_argument("-n", type=int, default=80); d.set_defaults(f=cmd_demo)
    args = p.parse_args(argv)
    cfg_path = Path(args.config)
    if not cfg_path.exists():
        sys.exit(f"Config not found: {cfg_path}")
    args.f(pipeline.load_config(cfg_path), args)


if __name__ == "__main__":
    main()
