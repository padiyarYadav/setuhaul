#!/usr/bin/env bash
# One command to run SetuHaul locally: ./run_local.sh   (then open http://localhost:8000/app)
# Creates .venv, installs the pinned libraries, builds the database from the committed seed on first start, and serves the app.
# First run writes a throwaway .env (gitignored) with a random AUTH_SECRET and ADMIN_PASSWORD; the admin login is "admin" + that password.
# No model key = the chat answers 503 (the capacity layer, staff screens and Data screen all work). Add OPENROUTER_API_KEY and OPENROUTER_MODEL to .env for the chat.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  if command -v uv >/dev/null 2>&1; then uv venv -q --python 3.12 .venv; else python3.12 -m venv .venv; fi
fi
if command -v uv >/dev/null 2>&1; then uv pip install -q --python .venv/bin/python -r requirements.txt; else .venv/bin/pip install -q -r requirements.txt; fi
if [ ! -f .env ]; then
  { echo "AUTH_SECRET=$(.venv/bin/python -c 'import secrets;print(secrets.token_hex(24))')"
    echo "ADMIN_PASSWORD=$(.venv/bin/python -c 'import secrets;print(secrets.token_urlsafe(18))')"; } > .env
  echo "Wrote .env with a random AUTH_SECRET and ADMIN_PASSWORD (read ADMIN_PASSWORD from that file; it is not printed)."
fi
export DB_PATH="${DB_PATH:-data/setuhaul_work.db}" SETUHAUL_DEMO_SMS="${SETUHAUL_DEMO_SMS:-on}" SETUHAUL_DEMO_START="${SETUHAUL_DEMO_START:-2026-08-04T10:05:00+05:30}"
echo "SetuHaul on http://localhost:8000/app  (demo clock starts 4 Aug 2026 10:05; stop with Ctrl+C)"
exec .venv/bin/python -m uvicorn api:app --port 8000
