"""The DUMMY email reply of a third-party facility (class guidance item 5): accept tentative time 1 to 3, or decline. Not event-driven: you run it.
  python scripts/email_reply.py --db data/setuhaul_work.db --appointment APT-HLD-... --choice 2      (or --decline)"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import console  # noqa: E402
import db  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--appointment", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--choice", type=int, choices=(1, 2, 3), help="accept that tentative time")
    g.add_argument("--decline", action="store_true", help="decline the proposed times")
    a = ap.parse_args()
    if "SetuHaul_Data_Package" in str(a.db):
        print("Refusing: that is the supplied database.", file=sys.stderr)
        return 2
    from clock import now
    conn = db.connect(a.db)
    db.apply_migrations(conn)
    print(json.dumps(console.email_reply(conn, a.appointment, None if a.decline else a.choice, now())))
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
