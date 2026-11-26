#!/usr/bin/env bash
# Stop the local trial. The data volume stays; add --wipe to delete the data and certificates too:   bash deploy/local_stop.sh --wipe
set -euo pipefail
cd "$(dirname "$0")"
if [ "${1:-}" = "--wipe" ]; then docker compose --env-file .env down -v; else docker compose --env-file .env down; fi
echo "Stopped."
