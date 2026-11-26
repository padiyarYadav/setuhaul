"""Write SIMULATED positions for every driver with a trip in progress, deterministically (class guidance item 8: the supplied data has no GPS). The same seed, driver and demo time give
the same point; running it twice at the same instant writes nothing new. Straight line from the origin city to the facility; about 70% of drivers are within 10 minutes of their declared
ETA, 20% behind it, 10% ahead of it, so the fleet map shows a believable mix. Only the latest N points per driver are kept.
  python scripts/simulate_positions.py --db data/setuhaul_work.db [--now 2026-08-04T10:15:00+05:30] [--seed 7]"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
import fleet  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--now", default="")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    if "SetuHaul_Data_Package" in str(a.db):
        print("Refusing: that is the supplied database.", file=sys.stderr)
        return 2
    from clock import now as clock_now
    conn = db.connect(a.db)
    db.apply_migrations(conn)
    n = fleet.simulate(conn, datetime.fromisoformat(a.now) if a.now else clock_now(), a.seed)
    print(f"{n} simulated position(s) written (SIMULATED).")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
