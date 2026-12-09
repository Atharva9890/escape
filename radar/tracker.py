"""Append applied roles to your Job_Tracker.xlsx (same columns as the job-scanner skill)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

HEADERS = ["Date", "Company", "Role", "URL", "Matched Skills", "Status", "Notes"]


def append(path: Path, job: dict, status: str = "Applied", notes: str = "") -> bool:
    """Add one row unless the URL is already in the sheet. Returns True if a row was added."""
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    path = Path(path).expanduser()
    if path.exists():
        wb = load_workbook(path)
        ws = wb.active
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        wb = Workbook()
        ws = wb.active
        ws.title = "Applications"
        ws.append(HEADERS)
        for c in ws[1]:
            c.fill = PatternFill("solid", fgColor="1F4E79")
            c.font = Font(bold=True, color="FFFFFF", name="Calibri", size=11)
            c.alignment = Alignment(horizontal="center", vertical="center")
        for col, w in zip("ABCDEFG", (12, 22, 40, 50, 40, 14, 30)):
            ws.column_dimensions[col].width = w

    url = job.get("url", "")
    if any(row[3] == url for row in ws.iter_rows(min_row=2, values_only=True)):
        return False
    ws.append([date.today().isoformat(), job.get("company", ""), job.get("title", ""), url,
               ", ".join(job.get("matched", [])), status,
               notes or f"{job.get('best_resume') or ''} resume · match {job.get('score', 0)}%"])
    wb.save(path)
    return True
