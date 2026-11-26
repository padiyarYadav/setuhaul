"""Run the bad-data sweep (class guidance item 6) on a database copy, on demand: release lapsed pending requests, reject unusable ones, flag confirmed appointments that
cannot work and propose replacements for warehouse approval. Writes to the DB you name (a work copy, never the supplied file).
  python scripts/reconcile.py --db data/setuhaul_work.db [--now 2026-08-04T10:15:00+05:30]"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
import reconcile  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--now", default="")
    a = ap.parse_args()
    if "SetuHaul_Data_Package" in str(a.db):
        print("Refusing: that is the supplied database. Use a work copy.", file=sys.stderr)
        return 2
    conn = db.connect(a.db)
    db.apply_migrations(conn)
    from clock import now as clock_now
    now = datetime.fromisoformat(a.now) if a.now else clock_now()
    for act in reconcile.run_all(conn, now):
        print(json.dumps(act, default=str))
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
