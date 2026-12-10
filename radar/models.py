from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Optional


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


@dataclass
class Job:
    source: str              # greenhouse | lever | ashby | workday | apify
    native_id: str
    company: str
    title: str
    url: str
    description: str = ""    # plain text
    location: str = ""
    posted_at: Optional[str] = None   # ISO-8601 (UTC) when known
    workplace: Optional[str] = None   # remote | hybrid | onsite
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_currency: str = "USD"

    # Filled in by the pipeline
    skills: list[str] = field(default_factory=list)
    scores: dict[str, float] = field(default_factory=dict)   # resume short name -> 0..100
    best_resume: Optional[str] = None
    score: float = 0.0
    matched: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    years: Optional[int] = None
    sponsors: Optional[bool] = None   # True / False (explicitly no) / None (not stated)
    filtered_reason: Optional[str] = None
    base_reason: Optional[str] = None
    applied_at: Optional[str] = None
    warm: Optional[str] = None          # note if you've interviewed / done an OA at this company
    applied_before: Optional[str] = None  # date of an older application here (outside the block window)  # job-level filter result (clearance, salary, location...)
    level: str = "mid"                 # junior | mid | senior | staff | principal
    preferred: bool = False            # on the preferred-companies list
    priority: float = 0.0              # match adjusted for company / sponsorship / level / freshness

    @property
    def id(self) -> str:
        return f"{self.source}:{slug(self.company)}:{self.native_id}"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["id"] = self.id
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Job":
        names = cls.__dataclass_fields__.keys()
        return cls(**{k: v for k, v in d.items() if k in names})
