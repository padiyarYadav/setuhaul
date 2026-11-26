#!/bin/sh
# Run by cron every 2 minutes ON THE SERVER: pull the app image and recreate the app only if the image changed.
# `up -d` leaves running containers alone when nothing changed, so this is safe to repeat. One log line per run.
set -u
cd "$(dirname "$0")" || exit 1
C="docker compose -f docker-compose.prod.yml"
exec 9>/tmp/setuhaul_update.lock
flock -n 9 || { echo "$(date -Is) skipped: another update is running"; exit 0; }

before=$($C ps -q app 2>/dev/null | xargs -r docker inspect --format '{{.Image}}' 2>/dev/null)
if ! $C pull -q app; then echo "$(date -Is) PULL FAILED (login to ghcr.io expired? registry down?) - running version unchanged"; exit 1; fi
if ! $C up -d >/dev/null 2>&1; then echo "$(date -Is) UP FAILED - check: $C logs --tail=50 app"; exit 1; fi
after=$($C ps -q app 2>/dev/null | xargs -r docker inspect --format '{{.Image}}' 2>/dev/null)
if [ "$before" = "$after" ]; then echo "$(date -Is) unchanged"; else echo "$(date -Is) UPDATED app to ${after:-unknown}"; fi
