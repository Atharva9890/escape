"""Generated sample postings (fictional companies) so the dashboard can be tried offline."""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from .models import Job

COMPANIES = ["Northwind Labs", "Bluefin Analytics", "Quillstone", "Arcadia Health AI", "Meridian Pay",
             "Halcyon Robotics", "Cobalt Retail Tech", "Lumen Bio", "Tessellate", "Orchard Data",
             "Pinecrest Capital", "Driftwood AI", "Juniper Systems", "Sable Security", "Kestrel Logistics"]
ROLES = {
    "Software Engineer, Backend": ["Java", "Spring Boot", "microservices", "gRPC", "PostgreSQL", "Redis", "AWS", "Kubernetes", "distributed systems", "REST APIs"],
    "Software Engineer, Payments Infrastructure": ["Java", "Kafka", "event-driven", "distributed systems", "payments", "PostgreSQL", "low-latency", "observability", "Go"],
    "Distributed Systems Engineer": ["Go", "Raft", "distributed systems", "Kafka", "Kubernetes", "concurrency", "C++", "fault tolerance"],
    "Data Engineer": ["Python", "SQL", "Spark", "Airflow", "Kafka", "Flink", "data modeling", "ETL pipelines", "AWS", "dbt", "Snowflake"],
    "Platform Engineer": ["Kubernetes", "Terraform", "Helm", "AWS", "Prometheus", "Grafana", "CI/CD", "Go", "SRE", "Docker"],
    "AI Engineer": ["Python", "LLMs", "RAG", "LangChain", "LangGraph", "vector databases", "evals", "AI agents", "FastAPI", "AWS"],
    "Machine Learning Engineer": ["Python", "PyTorch", "machine learning", "MLOps", "Kubernetes", "feature engineering", "Spark", "model serving"],
    "Full Stack Engineer": ["React", "TypeScript", "Node.js", "Java", "PostgreSQL", "REST APIs", "AWS", "GraphQL"],
    "Site Reliability Engineer": ["Kubernetes", "Terraform", "Prometheus", "on-call", "Linux", "Python", "Go", "incident response"],
}
LEVELS = ["", "Senior ", "Staff ", "", "II", "III", "Principal "]
CLAUSES = {
    "clearance": "Candidates must hold an active TS/SCI clearance.",
    "citizen": "Must be a U.S. citizen due to government contract requirements.",
    "nosponsor": "We are unable to sponsor visas for this role now or in the future.",
    "sponsor": "Visa sponsorship is available for this position.",
}


def sample_jobs(n: int = 80, seed: int = 7) -> list[Job]:
    rnd = random.Random(seed)
    now = datetime.now(timezone.utc)
    jobs = []
    for i in range(n):
        role = rnd.choice(list(ROLES))
        lvl = rnd.choice(LEVELS)
        title = f"{role} {lvl}".strip() if lvl in ("II", "III") else f"{lvl}{role}"
        skills = rnd.sample(ROLES[role], k=min(len(ROLES[role]), rnd.randint(5, 9)))
        yrs = rnd.choice([1, 2, 3, 3, 4, 5, 6, 8])
        lo = rnd.choice([85, 110, 130, 136, 150, 165, 180]) * 1000
        hi = lo + rnd.choice([30, 40, 60, 80, 100]) * 1000
        wp = rnd.choice(["remote", "hybrid", "hybrid", "onsite"])
        extra = rnd.choices(list(CLAUSES) + [None] * 14, k=1)[0]
        desc = (f"About the role\nWe're hiring a {title} to build {rnd.choice(['our core platform', 'customer-facing AI products', 'data infrastructure'])}.\n"
                f"Requirements\n• {yrs}+ years of professional experience\n"
                + "".join(f"• Experience with {s}\n" for s in skills)
                + f"Compensation: ${lo:,} - ${hi:,} per year.\n" + (CLAUSES[extra] if extra else ""))
        jobs.append(Job(
            source="demo", native_id=str(1000 + i), company=rnd.choice(COMPANIES), title=title,
            url=f"https://example.com/jobs/{1000 + i}", description=desc,
            location={"remote": "Remote - US", "hybrid": "New York, NY (Hybrid)", "onsite": "San Francisco, CA"}[wp],
            posted_at=(now - timedelta(hours=rnd.randint(0, 20))).isoformat(), workplace=wp,
            salary_min=lo, salary_max=hi,
        ))
    return jobs
