"""ATS fetchers. Each module exposes fetch(entry: dict, http: Http, ctx: dict) -> list[Job].

`entry` is one item from config.yaml under sources.<ats>. `ctx` carries the
lookback cutoff and the title filter so fetchers that pay per-request (Workday
detail pages, Apify) can skip irrelevant postings early.
"""
from . import amazon, apify, ashby, greenhouse, lever, smartrecruiters, workday

FETCHERS = {
    "greenhouse": greenhouse.fetch,
    "lever": lever.fetch,
    "ashby": ashby.fetch,
    "workday": workday.fetch,
    "smartrecruiters": smartrecruiters.fetch,
    "amazon": amazon.fetch,
    "apify": apify.fetch,
}
