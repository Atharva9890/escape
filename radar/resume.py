"""One-page tailored DOCX resume, built from profile.yaml (same layout as the job-scanner skill).

Tailoring only *reorders* what's already true: the chosen track's bullets and skill groups
that mention the job's key skills move to the top. Nothing is invented or added.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from .skills import extract_skills

BLUE, GREY = (31, 78, 121), (89, 89, 89)


def _relevance(text: str, wanted: set[str]) -> int:
    return len(set(extract_skills(text)) & wanted)


def tailor(profile_raw: dict, track_id: str, job_skills: list[str]) -> dict:
    """Pick the track and order its content by relevance to the job. Pure; easy to test."""
    track = next((t for t in profile_raw["tracks"] if t["id"] == track_id or t["short"] == track_id),
                 profile_raw["tracks"][0])
    wanted = set(job_skills)
    groups = [g.strip() for g in track["skills_line"].split("|")]
    groups = sorted(groups, key=lambda g: -_relevance(g, wanted))
    bullets = {k: sorted(v, key=lambda b: -_relevance(b, wanted)) for k, v in track["bullets"].items()}
    projects = sorted(profile_raw.get("projects", []), key=lambda p: -_relevance(p, wanted))
    return {"track": track, "skills_line": " | ".join(groups), "bullets": bullets, "projects": projects}


def safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")[:40]


def build_docx(profile_raw: dict, contact: dict, track_id: str, job_skills: list[str], out: Path) -> Path:
    from docx import Document  # pip install python-docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    t = tailor(profile_raw, track_id, job_skills)
    doc = Document()
    for s in doc.sections:
        s.top_margin = s.bottom_margin = Inches(0.5)
        s.left_margin = s.right_margin = Inches(0.55)

    def para(before=0, after=0, align=None):
        p = doc.add_paragraph()
        p.paragraph_format.space_before, p.paragraph_format.space_after = Pt(before), Pt(after)
        if align:
            p.alignment = align
        return p

    def run(p, text, size=10, bold=False, color=None):
        r = p.add_run(text)
        r.font.name, r.font.size, r.font.bold = "Calibri", Pt(size), bold
        if color:
            r.font.color.rgb = RGBColor(*color)
        return r

    def section(title):
        p = para(5, 1)
        run(p, title.upper(), bold=True, color=BLUE)
        pbdr, bottom = OxmlElement("w:pBdr"), OxmlElement("w:bottom")
        for k, v in (("val", "single"), ("sz", "8"), ("space", "1"), ("color", "1F4E79")):
            bottom.set(qn(f"w:{k}"), v)
        pbdr.append(bottom)
        p._p.get_or_add_pPr().append(pbdr)

    def bullet(text):
        p = para(0.5, 0.5)
        p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Inches(0.15), Inches(-0.12)
        run(p, "• " + text)

    run(para(0, 2, WD_ALIGN_PARAGRAPH.CENTER), contact.get("name", profile_raw.get("name", "")), 15, True, BLUE)
    for line in (contact.get("line1"), contact.get("line2")):
        if line:
            run(para(0, 1, WD_ALIGN_PARAGRAPH.CENTER), line, 9, color=GREY)

    section("Technical Skills")
    run(para(1, 1), t["skills_line"], 9.5)

    section("Professional Experience")
    for e in profile_raw["experience"]:
        p = para(3, 1)
        run(p, e["title"], bold=True)
        run(p, f"  —  {e['company']}  ·  {e['dates']}  |  {e['location']}", color=GREY)
        for b in t["bullets"].get(e["key"], []):
            bullet(b)

    section("Key Projects")
    for pr in t["projects"]:
        bullet(pr)

    section("Education")
    for degree, school, grad, note in profile_raw.get("education", []):
        p = para(2, 0)
        run(p, f"{degree}, {school}", bold=True)
        run(p, f"  ·  {grad}  ·  {note}", 9.5, color=GREY)

    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    return out


def load_contact(root: Path) -> dict:
    p = root / "contact.private.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
