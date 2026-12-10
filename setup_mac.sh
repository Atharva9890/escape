#!/usr/bin/env bash
# Job Radar setup / update on macOS. Safe to re-run: keeps data/, contact.private.yaml and .venv.
set -euo pipefail
cd "$(dirname "$0")"
PY=.venv/bin/python
[ -x "$PY" ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
[ -f contact.private.yaml ] || cp contact.example.yaml contact.private.yaml

# Gmail app password (once) → macOS Keychain. Lets each run learn companies you've applied to.
if ! security find-generic-password -s job-radar-gmail -w >/dev/null 2>&1; then
  echo
  echo "Gmail: create an app password at https://myaccount.google.com/apppasswords (needs 2-Step Verification)."
  read -r -s -p "Paste the 16-character app password (or press Enter to skip): " APW; echo
  if [ -n "${APW}" ]; then
    security add-generic-password -a "$USER" -s job-radar-gmail -w "${APW}" -U
    echo "Saved to Keychain as 'job-radar-gmail'."
  fi
fi

echo "== Learning companies you've applied to from Gmail =="
$PY -m radar gmail-sync --full || true

if [ ! -f boards/discovered.yaml ]; then
  echo "== Discovering more company job boards (a few minutes, once) =="
  $PY -m radar discover
fi

echo "== Scanning every open role =="
$PY -m radar run
$PY -m radar top -n 15

LINE="0 8 * * * cd \"$PWD\" && \"$PWD/$PY\" -m radar run >> \"$PWD/data/cron.log\" 2>&1"
{ crontab -l 2>/dev/null | grep -v "radar run" || true; echo "$LINE"; } | crontab -
echo
echo "== Done. Daily 8 AM scan scheduled. Dashboard: $PY -m radar serve =="
echo "   For your auto-apply tool: site/queue.csv (one role per new company) and site/applied_companies.txt (skip these)."
