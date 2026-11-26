"""Run the option-timeout ladder on a work database, on demand (class guidance item 4): nudge once, message again, then a ticket and a queued email.
  python scripts/ladder.py --db data/setuhaul_work.db [--now 2026-08-04T10:40:00+05:30]"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
import ladder  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--now", default="")
    a = ap.parse_args()
    if "SetuHaul_Data_Package" in str(a.db):
        print("Refusing: that is the supplied database.", file=sys.stderr)
        return 2
    from clock import now as clock_now
    conn = db.connect(a.db)
    db.apply_migrations(conn)
    for act in ladder.run(conn, datetime.fromisoformat(a.now) if a.now else clock_now()):
        print(json.dumps(act))
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
