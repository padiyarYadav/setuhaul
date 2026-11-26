#!/usr/bin/env bash
# One command to try the whole stack on THIS computer (free). Run from the project folder:   bash deploy/local_try.sh
# By default the local trial is plain HTTP at http://localhost/app (no certificate: automated browsers and testers can open it). To try HTTPS locally instead (self-signed
# certificate, the browser warns): bash deploy/local_try.sh --https . The real certificate is issued only on a server with a real name (docs/deploy.md).
# It starts the app and Caddy, waits until the app is healthy, and prints the web address and the logins to use. Run it again any time: it reprints fresh logins
# (the driver code expires after about 5 to 10 minutes). Everything stays on this computer; the secrets are random and live only in deploy/.env (ignored by git).
set -euo pipefail
cd "$(dirname "$0")"

command -v docker >/dev/null 2>&1 || { echo "Docker is not installed. Install Docker Desktop, start it, then run this again."; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker is not running. Open Docker Desktop, wait until it says it is running, then run this again."; exit 1; }

if [ ! -f .env ]; then
  umask 077
  { echo "SETUHAUL_DOMAIN=localhost"; for v in AUTH_SECRET WAREHOUSE_SECRET OPS_SECRET; do echo "$v=$(openssl rand -hex 24)"; done; } > .env
  echo "Created deploy/.env with fresh random secrets (it stays on this computer)."
fi

# the address Caddy serves: plain http://localhost by default, or https://localhost with --https (set on every run, so switching is just running it again)
if [ "${1:-}" = "--https" ]; then DOMAIN="localhost"; URL="https://localhost/app"; else DOMAIN="http://localhost"; URL="http://localhost/app"; fi
umask 077
{ grep -v '^SETUHAUL_DOMAIN=' .env || true; echo "SETUHAUL_DOMAIN=$DOMAIN"; } > .env.tmp && mv .env.tmp .env

DC="docker compose --env-file .env"
$DC up -d --build || { echo; echo "Could not start. If it says a port is already in use, something else is using port 80 or 443: close it and run this again."; exit 1; }

echo "Waiting for the app to become healthy (the first build can take a few minutes)..."
status="starting"
for _ in $(seq 1 60); do
  cid="$($DC ps -q app 2>/dev/null || true)"
  [ -n "$cid" ] && status="$(docker inspect -f '{{.State.Health.Status}}' "$cid" 2>/dev/null || echo starting)"
  [ "$status" = "healthy" ] && break
  sleep 3
done
[ "$status" = "healthy" ] || { echo "The app did not become healthy. Send the output of:   cd deploy && docker compose --env-file .env logs app"; exit 1; }

phone() { $DC exec -T app python -c "import db,sys;print(db.connect().execute('select phone from drivers where driver_id=?',(sys.argv[1],)).fetchone()[0])" "$1"; }
code()  { $DC exec -T app python scripts/issue_token.py --otp "$1"; }
secret() { grep -E "^$1=" .env | cut -d= -f2-; }

echo
echo "=============================================================================="
echo "READY. Open:  $URL"
[ "${1:-}" = "--https" ] && echo "(the browser warns about the certificate: expected on this computer; choose to continue)"
K=""; [ "${1:-}" = "--https" ] && K="k"
echo "Quick check from this terminal:   curl -s$K $URL | head -c 80   (a page starting with <!DOCTYPE html> means it works)"
echo "The model is off unless you put OPENROUTER_API_KEY and OPENROUTER_MODEL in deploy/.env: without it the chat says it is unavailable; the screens still work."
echo
echo "DRIVER with a trip in progress (Driver tab):   phone $(phone DRV012)   code $(code DRV012)   (the code lasts about 5 to 10 minutes: run this script again for a new one)"
echo "DRIVER with NO trip (should be turned away, 403): phone $(phone DRV008)   code $(code DRV008)"
echo "WAREHOUSE tab, access secret:  $(secret WAREHOUSE_SECRET)"
echo "OPS tab, access secret:        $(secret OPS_SECRET)"
echo "=============================================================================="
echo "These are throwaway secrets for this computer only. When finished:   bash deploy/local_stop.sh"
