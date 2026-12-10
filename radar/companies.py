"""Company identity: one key per employer, so "Amazon.com Services LLC", "AWS" and
"amazon.jobs" all count as the same company for the one-application-per-company rule."""
from __future__ import annotations

import re
import unicodedata

_SUFFIX = re.compile(
    r"\b(inc|incorporated|llc|l\.l\.c|ltd|limited|corp|corporation|co|company|plc|gmbh|sa|ag|bv|"
    r"holdings|group|technologies|technology|usa|us|u\.s|hq)\b\.?", re.IGNORECASE)

# Different names → one employer. Keys and values are already-normalized keys.
ALIASES = {
    "facebook": "meta", "metaplatforms": "meta", "instagram": "meta", "whatsapp": "meta",
    "aws": "amazon", "amazonwebservices": "amazon", "amazoncom": "amazon", "amazoncomservices": "amazon",
    "amazondevelopmentcenter": "amazon", "amazonjobs": "amazon",
    "alphabet": "google", "googlellc": "google",
    "makenotion": "notion", "tradedesk": "thetradedesk", "bill": "billcom",
    "matchgroup": "match", "tinder": "match", "hinge": "match",
    "doordashusa": "doordash", "scale": "scaleai", "epic": "epicgames",
    "virtu": "virtufinancial", "coalitioninc": "coalition", "skydiohq": "skydio",
}


def company_key(name: str | None) -> str:
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.split(r"\s*(<>|\||\(|—| - )\s*", s)[0]          # "Hopper <> HTS", "Acme (Remote)"
    s = s.replace("&", "and")
    s = re.sub(r"^the\s+", "", s)
    s = _SUFFIX.sub(" ", s)
    key = re.sub(r"[^a-z0-9]+", "", s)
    return ALIASES.get(key, key)
