#!/bin/sh
# Daily SQLite backup ON THE SERVER (cron): a consistent copy via SQLite's online backup API, kept 14 days in ~/setuhaul-backups.
set -eu
cd "$(dirname "$0")"
D="$HOME/setuhaul-backups"; mkdir -p "$D"
OUT="$D/setuhaul_work-$(date +%Y%m%d-%H%M%S).db"
docker compose -f docker-compose.prod.yml exec -T app sh -c \
  'python -c "import sqlite3;s=sqlite3.connect(\"/data/setuhaul_work.db\");d=sqlite3.connect(\"/tmp/b.db\");s.backup(d);d.close()" && cat /tmp/b.db && rm -f /tmp/b.db' > "$OUT"
[ -s "$OUT" ] || { rm -f "$OUT"; echo "$(date -Is) BACKUP FAILED"; exit 1; }
find "$D" -name 'setuhaul_work-*.db' -mtime +14 -delete
echo "$(date -Is) backup ok $OUT"
