#!/usr/bin/env bash
# One-time setup on macOS: venv, dependencies, board check, first run, 8 AM daily schedule.
set -euo pipefail
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
[ -f contact.private.yaml ] || cp contact.example.yaml contact.private.yaml
echo "== Checking job boards (remove any ✗ lines from config.yaml) =="
.venv/bin/python -m radar check || true
echo "== First run =="
.venv/bin/python -m radar run
.venv/bin/python -m radar top -n 10
# Daily 8 AM run via cron (idempotent)
LINE="0 8 * * * cd \"$PWD\" && \"$PWD/.venv/bin/python\" -m radar run >> \"$PWD/data/cron.log\" 2>&1"
{ crontab -l 2>/dev/null | grep -v "radar run" || true; echo "$LINE"; } | crontab -
echo "== Scheduled daily at 8 AM. Open the dashboard with: ./.venv/bin/python -m radar serve =="
