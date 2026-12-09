from __future__ import annotations

import time

import requests


class Http:
    """requests.Session with timeouts and retry/backoff on 429/5xx."""

    def __init__(self, timeout: float = 30, retries: int = 3):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "job-radar/1.0 (personal job search)"
        self.timeout = timeout
        self.retries = retries

    def _do(self, method: str, url: str, **kw):
        kw.setdefault("timeout", self.timeout)
        last = None
        for attempt in range(self.retries + 1):
            try:
                r = self.s.request(method, url, **kw)
                if r.status_code in (429, 500, 502, 503, 504) and attempt < self.retries:
                    time.sleep(2 ** attempt)
                    continue
                r.raise_for_status()
                return r.json()
            except requests.RequestException as e:
                last = e
                if attempt < self.retries and not (
                    isinstance(e, requests.HTTPError) and e.response is not None and e.response.status_code < 500
                ):
                    time.sleep(2 ** attempt)
                    continue
                raise
        raise last  # pragma: no cover

    def get(self, url: str, **kw):
        return self._do("GET", url, **kw)

    def post(self, url: str, **kw):
        return self._do("POST", url, **kw)
