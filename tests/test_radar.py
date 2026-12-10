import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from radar import pipeline
from radar.filters import hard_filter, sponsorship, title_filter
from radar.models import Job
from radar.scoring import Profile, Track, load_profile, score_job, seniority
from radar.filters import is_us
from radar.resume import tailor
from radar.sources import amazon
from radar.skills import extract_skills, key_skills
from radar.sources import apify, ashby, greenhouse, lever, smartrecruiters, workday
from radar.sources._common import is_recent
from radar.store import Store
from radar.text import html_to_text, parse_salary, parse_years, workday_posted, years_bucket

FIX = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).parent.parent
load = lambda n: json.loads((FIX / f"{n}.json").read_text())


class FakeHttp:
    """Routes URLs to fixtures."""

    def __init__(self):
        self.calls = []

    def get(self, url, **kw):
        self.calls.append(url)
        if "greenhouse" in url:
            return load("greenhouse")
        if "lever" in url:
            return load("lever")
        if "ashbyhq" in url:
            return load("ashby")
        if "myworkdayjobs" in url:
            return load("workday_detail")
        if "amazon.jobs" in url:
            return load("amazon")
        if "smartrecruiters" in url:
            return load("sr_detail") if url.rstrip("/").endswith("744") else load("sr_list")
        raise AssertionError(url)

    def post(self, url, **kw):
        self.calls.append(url)
        if "myworkdayjobs" in url:
            return load("workday_list")
        if "apify" in url:
            return load("apify")
        raise AssertionError(url)


class TestSkills(unittest.TestCase):
    def test_acronyms_are_case_sensitive(self):
        s = extract_skills("rag doll, spark joy, you will excel, the git of it")
        self.assertEqual(s, {})
        s = extract_skills("RAG with LLMs, Spark, Excel, Git")
        for k in ("RAG", "LLM", "Spark", "Excel", "Git"):
            self.assertIn(k, s)

    def test_implied_parents(self):
        s = extract_skills("PySpark jobs on AWS Lambda")
        self.assertIn("Spark", s)
        self.assertIn("AWS", s)

    def test_no_substring_matches(self):
        self.assertNotIn("Java", extract_skills("JavaScript only"))
        self.assertNotIn("Go", extract_skills("go to market"))
        self.assertIn("C++", extract_skills("Modern C++ and Python"))

    def test_key_skills_ranked_and_generic_dropped(self):
        ks = key_skills("Python Python Python, SQL, Git, stakeholders", "Data Engineer")
        self.assertEqual(ks[0], "Python")
        self.assertNotIn("Git", ks)


class TestText(unittest.TestCase):
    def test_salary(self):
        self.assertEqual(parse_salary("range $136,000 - $240,000 USD"), (136000, 240000))
        self.assertEqual(parse_salary("$130K–$170K"), (130000, 170000))
        self.assertEqual(parse_salary("$148K to $276K"), (148000, 276000))
        self.assertEqual(parse_salary("$45 - $60 per hour"), (None, None))
        self.assertEqual(parse_salary("no pay info"), (None, None))

    def test_years(self):
        self.assertEqual(parse_years("3+ years of experience in ML"), 3)
        self.assertEqual(parse_years("2-5 years of relevant industry experience"), 2)
        self.assertEqual(parse_years("founded 25 years ago"), None)
        self.assertEqual(years_bucket(3), "2-5 yrs")
        self.assertEqual(years_bucket(None), "")

    def test_greenhouse_double_escaped_html(self):
        t = html_to_text("&lt;p&gt;Hello &amp;amp; welcome&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Python&lt;/li&gt;&lt;/ul&gt;")
        self.assertIn("Hello & welcome", t)
        self.assertIn("• Python", t)

    def test_workday_posted(self):
        now = datetime(2026, 12, 9, tzinfo=timezone.utc)
        self.assertTrue(workday_posted("Posted Today", now).startswith("2026-12-09"))
        self.assertTrue(workday_posted("Posted Yesterday", now).startswith("2026-12-08"))
        self.assertTrue(workday_posted("Posted 30+ Days Ago", now).startswith("2026-11-09"))


class TestFilters(unittest.TestCase):
    F = {"exclude_clearance": True, "exclude_citizenship": True, "salary_floor": 110000, "max_years_required": 6}

    def job(self, desc, **kw):
        return Job(source="t", native_id="1", company="c", title=kw.pop("title", "ML Engineer"), url="u", description=desc, **kw)

    def test_clearance_and_citizenship(self):
        for d in ("Must have an active Secret clearance.", "Ability to obtain and maintain a security clearance",
                  "TS/SCI with polygraph", "Must be a U.S. citizen.", "This role is subject to ITAR."):
            self.assertIsNotNone(hard_filter(self.job(d), self.F), d)

    def test_eeo_boilerplate_is_not_filtered(self):
        eeo = ("We do not discriminate on the basis of race, religion, citizenship status, national origin "
               "or any other characteristic protected by law. Clearance of obstacles is part of the job.")
        self.assertIsNone(hard_filter(self.job(eeo), self.F))

    def test_salary_floor_and_years(self):
        self.assertIn("salary", hard_filter(self.job("x", salary_min=80000, salary_max=95000), self.F))
        self.assertIsNone(hard_filter(self.job("x", salary_min=100000, salary_max=140000), self.F))
        self.assertIsNone(hard_filter(self.job("x"), self.F))  # unknown salary kept by default
        self.assertIn("salary", hard_filter(self.job("x"), {**self.F, "unknown_salary": "exclude"}))
        self.assertIn("experience", hard_filter(self.job("x", years=8), self.F))

    def test_sponsorship(self):
        self.assertIs(sponsorship("We are unable to sponsor visas for this role."), False)
        self.assertIs(sponsorship("Candidates must be authorized to work without sponsorship."), False)
        self.assertIs(sponsorship("We will not be able to provide visa sponsorship."), False)
        self.assertIs(sponsorship("Visa sponsorship is available."), True)
        self.assertIsNone(sponsorship("Great benefits."))

    def test_title_filter(self):
        ok = title_filter({"include": [r"\bdata\b", r"\bML\b"], "exclude": [r"\bintern\b", r"\bmanager\b"]})
        self.assertTrue(ok("Senior Data Engineer"))
        self.assertTrue(ok("ML Platform Engineer"))
        self.assertFalse(ok("Data Science Intern"))
        self.assertFalse(ok("Engineering Manager, Data"))
        self.assertFalse(ok("Account Executive"))


def mini_profile(**kw):
    tracks = [Track("DATA_ENG", "Data", "Data", {"Python", "SQL"}, {"Python", "SQL"}),
              Track("AGENT_AI", "AI", "AI", {"Python", "RAG", "LLM", "LangChain"}, {"RAG", "LLM", "LangChain"})]
    base = dict(raw={}, tracks=tracks, all_skills=set(), preferred=["stripe"], levels={"junior", "mid", "senior", "staff"},
                needs_sponsorship_later=True, years=5)
    base.update(kw)
    return Profile(**base)


class TestScoring(unittest.TestCase):
    def job(self, **kw):
        d = dict(source="t", native_id="1", company="c", title="AI Engineer", url="u",
                 description="Python, RAG, LLMs, LangChain, Kubernetes")
        d.update(kw)
        return Job(**d)

    def test_best_track(self):
        job = self.job()
        score_job(job, mini_profile())
        self.assertEqual(job.best_resume, "AI")
        self.assertEqual(job.score, 70)            # RAG+LLM+LangChain full, Python project-only = half; /5
        self.assertEqual(job.missing, ["Kubernetes"])
        self.assertEqual(job.scores["Data"], 20)

    def test_tracks_differ_by_emphasis(self):
        prof = load_profile(ROOT / "profile.yaml")
        job = self.job(title="Senior AI Engineer", description="LLMs, RAG, LangGraph, vector databases, Python, AWS")
        score_job(job, prof)
        self.assertEqual(job.best_resume, "AI")
        self.assertGreater(job.scores["AI"], job.scores["Data"] + 15)

    def test_priority_rewards_preferred_and_punishes_no_sponsorship(self):
        a, b, c = self.job(company="Stripe"), self.job(), self.job(sponsors=False)
        for j in (a, b, c):
            score_job(j, mini_profile())
        self.assertGreater(a.priority, b.priority)
        self.assertGreater(b.priority, c.priority)
        self.assertTrue(a.preferred)

    def test_level_outside_targets_ranks_lower(self):
        a, b = self.job(title="Senior AI Engineer"), self.job(title="Principal AI Engineer")
        for j in (a, b):
            score_job(j, mini_profile())
        self.assertEqual((a.level, b.level), ("senior", "principal"))
        self.assertLess(b.priority, a.priority)

    def test_seniority(self):
        for t, lvl in [("Software Engineer II", "mid"), ("Software Engineer I", "junior"), ("SDE III", "senior"),
                       ("Staff Engineer, Platform", "staff"), ("New Grad Backend Engineer", "junior"),
                       ("Backend Engineer", "mid"), ("Sr. Data Engineer", "senior")]:
            self.assertEqual(seniority(t), lvl, t)

    def test_job_without_skills(self):
        job = self.job(title="Something", description="nothing here")
        score_job(job, mini_profile())
        self.assertEqual(job.score, 0)
        self.assertIsNone(job.best_resume)

    def test_real_profile_picks_sensible_tracks(self):
        prof = load_profile(ROOT / "profile.yaml")
        cases = {
            "Distributed Systems Engineer": "Kafka, event-driven microservices, gRPC, exactly-once, Java, distributed systems",
            "Data Engineer": "Spark, Airflow, ETL pipelines, Flink, data modeling, SQL, Python",
            "AI Engineer": "LLMs, RAG, LangGraph, LangChain, vector databases, evals, Python",
            "Full Stack Engineer": "React, TypeScript, Node.js, REST APIs, Java",
        }
        want = {"Distributed Systems Engineer": "Dist", "Data Engineer": "Data", "AI Engineer": "AI", "Full Stack Engineer": "FullStack"}
        for title, desc in cases.items():
            j = self.job(title=title, description=desc)
            score_job(j, prof)
            self.assertEqual(j.best_resume, want[title], (title, j.scores))
            self.assertGreaterEqual(j.score, 70, (title, j.scores))


class TestPersonal(unittest.TestCase):
    def test_us_only(self):
        for loc in ("San Francisco, CA", "Remote - US", "US, WA, Seattle", "Remote", "Bengaluru, India; New York, NY"):
            self.assertTrue(is_us(loc), loc)
        for loc in ("London, UK", "Dublin, Ireland", "Remote - Canada", "Toronto, ON", "Bangalore, KA, IND"):
            self.assertFalse(is_us(loc), loc)

    def test_tailor_reorders_but_never_invents(self):
        raw = load_profile(ROOT / "profile.yaml").raw
        t = tailor(raw, "DISTRIBUTED", ["Redis", "Observability"])
        orig = next(x for x in raw["tracks"] if x["id"] == "DISTRIBUTED")
        self.assertEqual(sorted(t["bullets"]["freddie_mac"]), sorted(orig["bullets"]["freddie_mac"]))
        self.assertTrue(any(k in t["bullets"]["freddie_mac"][0] for k in ("Redis", "Prometheus", "Jaeger")))
        self.assertEqual(sorted(t["skills_line"].split(" | ")), sorted(g.strip() for g in orig["skills_line"].split("|")))

    def test_build_docx_and_tracker(self):
        try:
            import docx  # noqa: F401
            import openpyxl  # noqa: F401
        except ImportError:
            self.skipTest("python-docx / openpyxl not installed")
        from radar.resume import build_docx
        from radar.tracker import append
        with tempfile.TemporaryDirectory() as d:
            raw = load_profile(ROOT / "profile.yaml").raw
            out = build_docx(raw, {"name": "Test Name", "line1": "x"}, "AGENT_AI", ["RAG", "LangGraph"], Path(d) / "r.docx")
            self.assertGreater(out.stat().st_size, 5000)
            job = {"company": "Acme", "title": "AI Engineer", "url": "https://x/1", "matched": ["RAG"], "score": 90, "best_resume": "AI"}
            self.assertTrue(append(Path(d) / "t.xlsx", job))
            self.assertFalse(append(Path(d) / "t.xlsx", job))  # no duplicate rows

    def test_seed_applied(self):
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d))
            st.upsert({"id": "greenhouse:robinhood:7263592", "url": "https://job-boards.greenhouse.io/robinhood/jobs/7263592"}, "now")
            st.upsert({"id": "x:y:1", "url": "https://other/1"}, "now")
            self.assertEqual(st.seed_applied([{"match": "greenhouse.io/robinhood/jobs/7263592", "date": "2026-04-09"}]), 1)
            self.assertEqual(st.jobs["greenhouse:robinhood:7263592"]["applied_at"], "2026-04-09")
            self.assertIsNone(st.jobs["x:y:1"]["applied_at"])


class TestSources(unittest.TestCase):
    ctx = {"cutoff": None, "title_ok": lambda t: True}

    def test_greenhouse(self):
        jobs = greenhouse.fetch({"board": "acme", "name": "Acme"}, FakeHttp(), self.ctx)
        j = jobs[0]
        self.assertEqual((j.id, j.salary_min, j.salary_max, j.workplace), ("greenhouse:acme:111", 136000, 240000, "hybrid"))
        self.assertIn("RAG", key_skills(j.description))

    def test_lever(self):
        jobs = lever.fetch({"company": "beta", "name": "Beta"}, FakeHttp(), self.ctx)
        self.assertEqual(jobs[0].workplace, "remote")
        self.assertEqual(jobs[0].salary_max, 170000)
        self.assertIn("LangChain", jobs[0].description)  # lists are included
        self.assertEqual(jobs[1].salary_max, 95000)      # parsed from text

    def test_ashby(self):
        jobs = ashby.fetch({"org": "gamma", "name": "Gamma"}, FakeHttp(), self.ctx)
        self.assertEqual(len(jobs), 2)  # unlisted job dropped
        self.assertEqual((jobs[0].workplace, jobs[0].salary_min), ("hybrid", 130000))
        self.assertEqual(jobs[1].workplace, "remote")

    def test_workday_skips_stale_postings(self):
        http = FakeHttp()
        ctx = {"cutoff": datetime.now(timezone.utc) - timedelta(hours=24), "title_ok": lambda t: True}
        jobs = workday.fetch({"name": "NVIDIA", "url": "https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite"}, http, ctx)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].native_id, "JR1")
        self.assertEqual((jobs[0].salary_min, jobs[0].workplace), (148000, "hybrid"))
        self.assertIn("https://nvidia.wd5.myworkdayjobs.com/wday/cxs/nvidia/NVIDIAExternalCareerSite/jobs", http.calls)

    def test_smartrecruiters(self):
        jobs = smartrecruiters.fetch({"company": "Delta"}, FakeHttp(), self.ctx)
        self.assertEqual((jobs[0].company, jobs[0].location), ("Delta Co", "Chicago, IL, US"))
        self.assertIn("Kafka", jobs[0].description)

    def test_apify(self):
        with mock.patch.dict(os.environ, {"APIFY_TOKEN": "x"}):
            jobs = apify.fetch({"actor": "a~b"}, FakeHttp(), self.ctx)
        self.assertEqual(len(jobs), 1)
        self.assertEqual((jobs[0].company, jobs[0].salary_max, jobs[0].workplace), ("Epsilon", 190000, "remote"))

    def test_amazon(self):
        jobs = amazon.fetch({"query": "sde", "max_pages": 1}, FakeHttp(), self.ctx)
        j = jobs[0]
        self.assertEqual((j.source, j.native_id, j.salary_min), ("amazon", "2851234", 129300))
        self.assertTrue(j.posted_at.startswith("2026-12-08"))
        self.assertTrue(j.url.startswith("https://www.amazon.jobs/en/jobs/2851234"))

    def test_is_recent(self):
        ctx = {"cutoff": datetime.now(timezone.utc) - timedelta(hours=24)}
        self.assertTrue(is_recent(datetime.now(timezone.utc).isoformat(), ctx))
        self.assertFalse(is_recent("2020-01-01T00:00:00Z", ctx))
        self.assertTrue(is_recent(None, ctx))


class TestPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfg = pipeline.load_config(ROOT / "config.yaml")
        cfg["run"] = {"lookback_hours": 0, "workers": 2}
        cfg["sources"] = {
            "greenhouse": [{"board": "acme", "name": "Acme"}], "lever": [{"company": "beta", "name": "Beta"}],
            "ashby": [{"org": "gamma", "name": "Gamma"}],
            "workday": [{"name": "NVIDIA", "url": "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite"}],
            "amazon": [{"query": "sde", "max_pages": 1}],
        }
        cfg["already_applied"] = [{"match": "greenhouse.io/acme/jobs/111", "date": "2026-04-09"}]
        cfg["output"] = {"data_dir": f"{self.tmp.name}/data", "dashboard": f"{self.tmp.name}/index.html"}
        self.cfg = cfg

    def tearDown(self):
        self.tmp.cleanup()

    def test_end_to_end(self):
        stats = pipeline.run(self.cfg, http=FakeHttp())
        self.assertEqual(stats["sources_failed"], 0)
        store = Store(Path(self.tmp.name) / "data")
        ids = set(store.jobs)
        self.assertIn("greenhouse:acme:111", ids)
        self.assertNotIn("greenhouse:acme:113", ids)            # Account Executive: not relevant
        self.assertIn("clearance", store.jobs["greenhouse:acme:112"]["filtered_reason"])
        self.assertTrue(store.jobs["amazon:amazon:2850001"]["filtered_reason"].startswith("location"))  # India
        self.assertIn("amazon:amazon:2851234", ids)
        self.assertTrue(store.jobs["greenhouse:acme:111"]["applied_at"])  # seeded from already_applied
        self.assertIn("citizenship", store.jobs["ashby:gamma:c-2"]["filtered_reason"])
        self.assertIn("salary", store.jobs["lever:beta:aaa-2"]["filtered_reason"])
        self.assertFalse(store.jobs["lever:beta:aaa-1"]["sponsors"])
        good = store.jobs["ashby:gamma:c-1"]
        self.assertIsNone(good["filtered_reason"])
        self.assertEqual(good["best_resume"], "AI")
        self.assertGreaterEqual(good["score"], 70)  # no Bedrock / prompt-engineering on your resumes

        html = (Path(self.tmp.name) / "index.html").read_text()
        self.assertIn("Agentic AI Engineer", html)
        self.assertNotIn("/*__DATA__*/null", html)

        # Re-running doesn't duplicate, applied state survives, rescore keeps it.
        store.set_applied("ashby:gamma:c-1", True)
        store.save()
        stats2 = pipeline.run(self.cfg, http=FakeHttp())
        self.assertEqual(stats2["new"], 0)
        pipeline.rescore(self.cfg)
        store = Store(Path(self.tmp.name) / "data")
        self.assertEqual(len(store.jobs), len(ids))
        self.assertTrue(store.jobs["ashby:gamma:c-1"]["applied_at"])
        self.assertEqual(len(store.runs), 2)

    def test_failing_board_does_not_stop_run(self):
        class Broken(FakeHttp):
            def get(self, url, **kw):
                if "lever" in url:
                    raise ConnectionError("boom")
                return super().get(url, **kw)
        stats = pipeline.run(self.cfg, http=Broken())
        self.assertEqual(stats["sources_failed"], 1)
        self.assertGreater(stats["relevant"], 0)

    def test_html_escapes_script_breakout(self):
        from radar.dashboard import html
        store = Store(Path(self.tmp.name) / "data")
        store.upsert({"id": "x:y:1", "title": "</script><script>alert(1)</script>", "company": "c", "url": "javascript:alert(1)"}, "2026-12-09")
        out = html(self.cfg, store, load_profile(ROOT / "profile.yaml"))
        self.assertNotIn("</script><script>alert(1)", out)


if __name__ == "__main__":
    unittest.main()


class TestOnePerCompany(unittest.TestCase):
    def test_company_key(self):
        from radar.companies import company_key as k
        self.assertEqual(k("Amazon.com Services LLC"), k("AWS"))
        self.assertEqual(k("The Trade Desk"), k("TradeDesk"))
        self.assertEqual(k("Facebook"), k("Meta"))
        self.assertEqual(k("Schrödinger, Inc."), "schrodinger")
        self.assertEqual(k("Hopper <> HTS"), "hopper")
        self.assertNotEqual(k("Stripe"), k("Strava"))

    def test_gmail_subjects(self):
        from radar.companies import company_key as k
        from radar.gmail import company_from_email as f
        cases = [
            ("Thank you for applying to Acme!", "no-reply@us.greenhouse-mail.io", "acme"),
            ("Acme | Thanks for Applying!", "no-reply@ashbyhq.com", "acme"),
            ("We received your application for Software Engineer II at Acme", "no-reply@ashbyhq.com", "acme"),
            ("Thank you for applying to the Backend Engineer role", "careers-noreply@acmegames.com", "acmegames"),
            ("Thank you for your application for the Senior SWE - R-123", "acme@myworkday.com", "acme"),
            ("Pat, we've received your application for Acme Corp!", "no-reply@ashbyhq.com", "acme"),
            ("We've Received Your Application - Thanks!", "Acme <no-reply@ashbyhq.com>", "acme"),
            ("Update on your Application", "no-reply@acme.com", "acme"),
            ("Pat, your application was sent to Acme", "LinkedIn <jobs-noreply@linkedin.com>", "acme"),
            ("Complete your application: Backend Engineer", "indeedapply@indeed.com", ""),
            ("New jobs for you: Backend Engineer", "jobs@acme.com", ""),
        ]
        for subj, sender, want in cases:
            self.assertEqual(k(f(subj, sender, {"Pat"})), want, subj)

    def _setup(self, tmp):
        cfg = pipeline.load_config(ROOT / "config.yaml")
        cfg["gmail"] = {"enabled": False}
        cfg["one_per_company"] = {"enabled": True, "until": "2099-01-31"}
        cfg["output"] = {"data_dir": f"{tmp}/data", "dashboard": f"{tmp}/index.html"}
        cfg["run"] = {"lookback_hours": 0}
        cfg["already_applied"] = []
        cfg["sources"] = {}
        cfg["use_discovered_boards"] = False
        return cfg

    def _job(self, i, company, title="Backend Software Engineer"):
        return Job(source="t", native_id=str(i), company=company, title=title, url=f"https://x/{i}",
                   description="Java, Kafka, Spring Boot microservices, PostgreSQL, Redis, AWS, Kubernetes. Remote - US.",
                   location="Remote - US", posted_at=datetime.now(timezone.utc).isoformat())

    def test_applied_company_blocks_all_its_roles_and_queue_is_one_per_company(self):
        from radar.exports import queue
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._setup(tmp)
            store = Store(Path(tmp) / "data")
            store.add_company("Acme Inc.", "2026-12-01", "gmail")
            store.save()
            jobs = [self._job(1, "Acme"), self._job(2, "ACME, Inc.", "Platform Engineer"),
                    self._job(3, "Globex"), self._job(4, "Globex", "Senior Backend Engineer"), self._job(5, "Initech")]
            pipeline.run(cfg, jobs=jobs)
            store = Store(Path(tmp) / "data")
            for i in (1, 2):
                self.assertTrue(store.jobs[f"t:acme:{i}" if i == 1 else "t:acme-inc:2"]["filtered_reason"].startswith("already applied"))
            q = queue(store)
            self.assertEqual(sorted(j["company"] for j in q), ["Globex", "Initech"])   # one Globex role only
            self.assertTrue((Path(tmp) / "queue.csv").exists())
            self.assertIn("Acme", (Path(tmp) / "applied_companies.txt").read_text())

            # Apply to Globex from the dashboard: its other role disappears on the next rescore.
            store.set_applied("t:globex:3", True)
            store.save()
            pipeline.rescore(cfg)
            store = Store(Path(tmp) / "data")
            self.assertTrue(store.jobs["t:globex:4"]["filtered_reason"].startswith("already applied"))
            self.assertIsNone(store.jobs["t:globex:3"]["filtered_reason"])        # the one you applied to stays visible
            self.assertEqual([j["company"] for j in queue(store)], ["Initech"])

    def test_block_expires(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._setup(tmp)
            cfg["one_per_company"]["until"] = "2020-01-01"
            store = Store(Path(tmp) / "data")
            store.add_company("Acme", "2019-12-01", "gmail")
            self.assertIsNone(pipeline.company_block(self._job(1, "Acme"), cfg, store))

    def test_closed_roles_drop_out(self):
        from radar.exports import is_open
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(Path(tmp))
            st.runs.append({"at": datetime.now(timezone.utc).isoformat()})
            fresh = {"last_seen": datetime.now(timezone.utc).isoformat()}
            gone = {"last_seen": (datetime.now(timezone.utc) - timedelta(days=4)).isoformat()}
            self.assertTrue(is_open(fresh, st))
            self.assertFalse(is_open(gone, st))

    def test_migration_keeps_old_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "jobs.json").write_text(json.dumps({"a": {"id": "a", "filtered_reason": "clearance: TS/SCI"}}))
            self.assertEqual(Store(Path(tmp)).jobs["a"]["base_reason"], "clearance: TS/SCI")

    def test_discover(self):
        from radar.discover import candidates, probe
        from radar.filters import title_filter
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "c.yaml"
            p.write_text("g:\n  - Acme Labs\n  - Initech: initech-hq\n")
            c = dict(candidates(p))
            self.assertEqual(c["Acme Labs"][:2], ["acmelabs", "acme-labs"])
            self.assertEqual(c["Initech"][0], "initech-hq")

        class H:
            def get(self, url, **kw):
                if "greenhouse" in url and "/acmelabs/" in url:
                    return {"jobs": [{"title": "Backend Engineer", "location": {"name": "Austin, TX"}},
                                     {"title": "Account Executive", "location": {"name": "Austin, TX"}}]}
                raise ConnectionError("404")
        r = probe("Acme Labs", ["acmelabs"], H(), title_filter({"include": [r"\bengineer\b"], "exclude": [r"account"]}))
        self.assertEqual((r["ats"], r["slug"], r["relevant"], r["open"]), ("greenhouse", "acmelabs", 1, 2))
        self.assertIsNone(probe("Nope", ["nope"], H(), lambda t: True))


class TestFastestPath(unittest.TestCase):
    _setup = TestOnePerCompany._setup
    _job = TestOnePerCompany._job

    def test_warm_company_never_blocked_and_ranked_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._setup(tmp)
            cfg["history"] = "nope.yaml"
            store = Store(Path(tmp) / "data")
            store.add_company("Robinhood", "2026-11-01", "gmail")
            store.add_warm("Robinhood", "onsite Aug 2026", "2026-08-01", "history")
            store.save()
            pipeline.run(cfg, jobs=[self._job(1, "Robinhood"), self._job(2, "Initech")])
            st = Store(Path(tmp) / "data")
            rh, it = st.jobs["t:robinhood:1"], st.jobs["t:initech:2"]
            self.assertIsNone(rh["filtered_reason"])
            self.assertIn("onsite", rh["warm"])
            self.assertGreater(rh["priority"], it["priority"])
            today = (Path(tmp) / "today.csv").read_text()
            self.assertLess(today.index("Robinhood"), today.index("Initech"))
            self.assertIn("referral", today.splitlines()[0])

    def test_old_application_outside_window_does_not_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._setup(tmp)
            cfg["one_per_company"]["block_applied_since"] = "2026-06-10"
            store = Store(Path(tmp) / "data")
            store.add_company("Oldco", "2026-02-01", "gmail")
            store.add_company("Newco", "2026-11-01", "gmail")
            self.assertIsNone(pipeline.company_block(self._job(1, "Oldco"), cfg, store))
            self.assertIsNotNone(pipeline.company_block(self._job(2, "Newco"), cfg, store))
            j = self._job(3, "Oldco")
            pipeline.annotate(j, cfg, store)
            self.assertEqual(j.applied_before, "2026-02-01")

    def test_freshness_ranking(self):
        prof = load_profile(ROOT / "profile.yaml")
        now = datetime.now(timezone.utc)
        jobs = []
        for hours in (2, 48, 24 * 40):
            j = self._job(hours, "Initech")
            j.posted_at = (now - timedelta(hours=hours)).isoformat()
            score_job(j, prof)
            jobs.append(j.priority)
        self.assertGreater(jobs[0], jobs[1])
        self.assertGreater(jobs[1], jobs[2])

    def test_interview_emails_classified(self):
        from radar.gmail import classify, company_from_email as f
        self.assertEqual(classify("Interview with Acme - Backend Engineer"), "interview")
        self.assertEqual(classify("Your CodeSignal assessment for Acme"), "interview")
        self.assertEqual(f("Your CodeSignal assessment for Acme", "no-reply@codesignal.com"), "Acme")
        self.assertEqual(classify("Mock interview with Exponent"), "skip")
        self.assertEqual(classify("HackerRank AI Day is here"), "skip")
        self.assertEqual(classify("Unfortunately, we won't be moving forward with your application"), "applied")
        self.assertEqual(classify("Thank you for applying to Acme"), "applied")

    def test_referral_note_fits_linkedin(self):
        from radar.outreach import note
        n = note({"title": "Senior Software Engineer, Distributed Storage Infrastructure Platform", "company": "Acme Corporation",
                  "matched": ["Kafka", "Java", "Distributed Systems"], "best_resume": "Dist"})
        self.assertLessEqual(len(n), 300)
        self.assertIn("Acme Corporation", n)
