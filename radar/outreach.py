"""Short referral / hiring-manager note for a role, from your profile + the role's matched skills.
Under 300 characters so it fits a LinkedIn connection request."""
from __future__ import annotations

HOOKS = {   # one proof point per resume track, taken from your own bullets
    "AI": "built LangGraph agents + a 1M-doc RAG system in production",
    "Dist": "run Kafka/Spring Boot services handling $2B+/quarter at 99.95% uptime",
    "Data": "own a 1TB+/day Spark + Airflow pipeline",
    "Platform": "run 45+ services on EKS/Terraform and cut MTTR from 4h to 25min",
    "FullStack": "ship React + Spring Boot apps behind $2B+/quarter of payments",
}


def note(job: dict, first_name: str = "Atharva") -> str:
    skills = ", ".join(job.get("matched", [])[:3])
    hook = HOOKS.get(job.get("best_resume") or "", HOOKS["Dist"])
    title = job.get("title", "the role")
    if len(title) > 60:
        title = title[:57] + "…"
    msg = (f"Hi! I'm {first_name}, SWE II at Freddie Mac. I {hook}. I just applied to {title} at "
           f"{job.get('company')}{f' ({skills} match)' if skills else ''}. Would you be open to a referral "
           f"or pointing me to the hiring manager? Thanks!")
    return msg if len(msg) <= 300 else msg.replace("Would you be open to a referral or pointing me to the hiring manager?",
                                                   "Open to referring me?")
