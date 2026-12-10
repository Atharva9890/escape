"""Learn which companies you've applied to from Gmail, whatever tool sent the application.

Reads only message *headers* (From, Subject, Date) over IMAP with a Gmail app password:
no OAuth app, no message bodies. Confirmation and rejection emails both count, since either
means an application exists.

Setup (once):  Google Account → Security → 2-Step Verification → App passwords → create one, then
  security add-generic-password -a "$USER" -s job-radar-gmail -w '<16-char app password>'
or export GMAIL_APP_PASSWORD. Put your address under gmail.address in config.yaml.
"""
from __future__ import annotations

import email
import email.utils
import imaplib
import os
import re
import subprocess
from datetime import datetime, timezone
from email.header import decode_header, make_header

from .companies import company_key

# Gmail search (X-GM-RAW) for application-related mail. Subject terms only: cheap and precise.
QUERY = ('-in:sent -in:chats (subject:applying OR subject:applied OR subject:application OR '
         'subject:candidacy OR subject:"your interest" OR subject:interview OR subject:assessment OR '
         'subject:"next steps" OR subject:codesignal OR subject:hackerrank OR subject:coderbyte OR subject:"phone screen")')

# Interview / assessment signals → warm company. Prep marketing and mock interviews are not.
INTERVIEW = re.compile(r"\binterview|phone screen|next steps|schedul|availability|assessment|coding challenge|"
                       r"take[- ]home|codesignal|hackerrank|coderbyte|karat|onsite|on-site|meet the team", re.IGNORECASE)
NOT_INTERVIEW = re.compile(r"mock|practice|prep\b|tips|webinar|course|bootcamp|exponent|interviewing\.io|"
                           r"leetcode|newsletter|ai day|unfortunately|not (?:be )?moving forward", re.IGNORECASE)


APPLICATION = re.compile(r"appl(?:y|ying|ied|ication)|candidacy|your interest", re.IGNORECASE)


def classify(subject: str) -> str:
    """'interview' (invite / assessment), 'applied' (confirmation or rejection), or 'skip'."""
    s = subject or ""
    if INTERVIEW.search(s) and not NOT_INTERVIEW.search(s):
        return "interview"
    return "applied" if APPLICATION.search(s) else "skip"

SKIP_SUBJECT = re.compile(
    r"complete your application|finish your application|continue your application|start your application|"
    r"jobs? (?:alert|recommendation)|new jobs|recommended for you|apply now|is hiring|"
    r"application (?:deadline|reminder)|reminder:|webinar|newsletter", re.IGNORECASE)

# Words that mean "this captured phrase is a job title, not a company".
ROLE_WORDS = re.compile(
    r"\b(engineer|engineering|developer|role|position|scientist|manager|analyst|intern|sde|swe|"
    r"software|backend|frontend|full[- ]?stack|senior|staff|principal|lead|architect|job|opening|"
    r"opportunity|team|platform|data|machine learning|ml|ai engineer|r-\d+)\b", re.IGNORECASE)

_C = r"(?P<c>[^!.,:;|\n]{2,60}?)"
_END = r"\s*(?:[!.,:;|]|$|\s+-\s|\s+—\s)"
SUBJECT_PATTERNS = [
    re.compile(rf"\bsent to {_C}{_END}", re.I),                              # LinkedIn: application was sent to X
    re.compile(rf"\bviewed by {_C}{_END}", re.I),
    re.compile(rf"\b(?:at|with) {_C}\s*[!.]*\s*$", re.I),                     # ... at Gravie / with Judge
    re.compile(rf"\b(?:applying|applied|application|apply)\s+(?:to|at|with)\s+(?:join\s+)?{_C}{_END}", re.I),
    re.compile(rf"\byour application for {_C}{_END}", re.I),                  # ... for Hopper <> HTS!
    re.compile(rf"^{_C}\s*(?:\||:|—)\s", re.I),                               # "Wayve | Thanks", "Qualtrics: ..."
    re.compile(rf"^{_C}\s+application (?:received|update)", re.I),           # "Inferact Application Received"
    re.compile(rf"\b(?:update|news) (?:from|on behalf of) {_C}{_END}", re.I),
    re.compile(rf"\binterview (?:with|at) {_C}{_END}", re.I),                # "Interview with Robinhood"
    re.compile(rf"\b(?:assessment|challenge|test) (?:for|from) {_C}{_END}", re.I),
    re.compile(rf"^{_C}\s+(?:interview|assessment|coding challenge|phone screen)\b", re.I),
    re.compile(rf"\b(?:invitation|invite) (?:from|to interview with) {_C}{_END}", re.I),
]

GENERIC_SENDERS = re.compile(
    r"^(no[-_ ]?reply|noreply|do[-_ ]?not[-_ ]?reply|donotreply|careers?|jobs?|recruit\w*|talent\w*|hiring|"
    r"team|hr|people|notifications?|mailer|info|support|greenhouse|ashby|lever|workday|icims|"
    r"smartrecruiters|jobvite|indeed|linkedin|ziprecruiter|glassdoor)\b", re.IGNORECASE)
ATS_DOMAINS = {"greenhouse-mail.io", "greenhouse.io", "ashbyhq.com", "lever.co", "hire.lever.co", "myworkday.com",
               "smartrecruiters.com", "icims.com", "jobvite.com", "workablemail.com", "workable.com",
               "successfactors.com", "taleo.net", "bamboohr.com", "rippling.com", "csscompany.com",
               "gmail.com", "indeed.com", "indeedemail.com", "linkedin.com", "dover.com", "gem.com"}
JOB_BOARD_SENDERS = re.compile(r"linkedin\.com|indeed|ziprecruiter|glassdoor|wellfound|handshake|dice\.com", re.I)


VENDORS = re.compile(r"^(your\b|codesignal|hackerrank|coderbyte|karat|hirevue|codility|testgorilla|"
                     r"greenhouse|ashby|lever|workday|linkedin|indeed|exponent)", re.IGNORECASE)


def _clean(c: str, self_names: set[str]) -> str:
    c = re.sub(r"^(?:the|join|team)\s+", "", c.strip(), flags=re.I).strip(" '\"“”‘’-")
    if not c or c.lower() in self_names or ROLE_WORDS.search(c) or len(c.split()) > 5 or VENDORS.match(c):
        return ""
    return c


def company_from_sender(sender: str) -> str:
    name, addr = email.utils.parseaddr(sender)
    name = re.sub(r"\b(recruiting|recruitment|careers?|talent( acquisition)?|hiring( team)?|jobs?|team|hr|"
                  r"people|university|via \w+)\b", "", name or "", flags=re.I).strip(" -|@,")
    if name and not GENERIC_SENDERS.match(name) and "@" not in name:
        return name
    local, _, domain = addr.lower().partition("@")
    parts = domain.split(".")
    root = ".".join(parts[-2:])
    if root in ATS_DOMAINS or domain in ATS_DOMAINS:
        # Workday sends from <company>@myworkday.com
        return local if root == "myworkday.com" and not GENERIC_SENDERS.match(local) else ""
    label = parts[-2] if len(parts) >= 2 else parts[0]
    return label if label not in ("mail", "email", "em", "e", "recruiting") else (parts[-3] if len(parts) >= 3 else "")


def company_from_email(subject: str, sender: str, self_names: set[str] = frozenset()) -> str:
    """Best guess at the employer an application email is about, or '' if it isn't one."""
    subject = re.sub(r"\s+", " ", subject or "").strip()
    if not subject or SKIP_SUBJECT.search(subject):
        return ""
    names = {n.lower() for n in self_names}
    # Drop a leading "Atharva," so it can't be mistaken for a company.
    for n in names:
        subject = re.sub(rf"^{re.escape(n)}\b[,!]?\s*", "", subject, flags=re.I)
    via_board = bool(JOB_BOARD_SENDERS.search(sender or ""))
    for pat in SUBJECT_PATTERNS:
        m = pat.search(subject)
        if m:
            c = _clean(m.group("c"), names)
            if c:
                return c
    return "" if via_board else company_from_sender(sender)


def _hdr(v) -> str:
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:  # noqa: BLE001
        return v or ""


def app_password(cfg_gmail: dict) -> str | None:
    if os.environ.get("GMAIL_APP_PASSWORD"):
        return os.environ["GMAIL_APP_PASSWORD"]
    try:
        out = subprocess.run(["security", "find-generic-password", "-s", cfg_gmail.get("keychain_service", "job-radar-gmail"), "-w"],
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() or None
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None


def fetch_applied(cfg_gmail: dict, since: str, last_uid: int = 0, self_names: set[str] = frozenset()):
    """Yield (company_name, iso_date, subject, uid, kind) for application / interview emails newer than last_uid."""
    addr, pw = cfg_gmail.get("address"), app_password(cfg_gmail)
    if not addr or not pw:
        raise RuntimeError("Gmail not configured: set gmail.address in config.yaml and store an app password "
                           "(see radar/gmail.py docstring).")
    M = imaplib.IMAP4_SSL("imap.gmail.com")
    try:
        M.login(addr, pw)
        M.select('"[Gmail]/All Mail"', readonly=True)
        after = datetime.fromisoformat(str(since)).strftime("%Y/%m/%d")
        typ, data = M.uid("SEARCH", "X-GM-RAW", f'"after:{after} {QUERY.replace(chr(34), chr(39))}"')
        uids = [int(u) for u in (data[0] or b"").split() if int(u) > last_uid]
        for i in range(0, len(uids), 200):
            chunk = ",".join(map(str, uids[i:i + 200]))
            typ, rows = M.uid("FETCH", chunk, "(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            for row in rows:
                if not isinstance(row, tuple):
                    continue
                uid = int(re.search(rb"UID (\d+)", row[0]).group(1))
                msg = email.message_from_bytes(row[1])
                subject, sender = _hdr(msg["Subject"]), _hdr(msg["From"])
                try:
                    when = email.utils.parsedate_to_datetime(msg["Date"]).astimezone(timezone.utc).date().isoformat()
                except Exception:  # noqa: BLE001
                    when = datetime.now(timezone.utc).date().isoformat()
                kind = classify(subject)
                c = company_from_email(subject, sender, self_names) if kind != "skip" else ""
                if c and company_key(c):
                    yield c, when, subject, uid, kind
    finally:
        try:
            M.logout()
        except Exception:  # noqa: BLE001
            pass
