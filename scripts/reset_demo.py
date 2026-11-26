"""Reset the demo database to the supplied snapshot (fresh seed, migrations applied) so the demo can be run again from the start.
  python scripts/reset_demo.py --db /data/setuhaul_work.db --yes      (stop the service first; this DELETES the old file)
Refuses to touch anything inside the supplied data package."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--yes", action="store_true", help="really delete the old file")
    a = ap.parse_args()
    p = Path(a.db)
    if "SetuHaul_Data_Package" in str(p.resolve()):
        print("Refusing: that is the supplied database.", file=sys.stderr)
        return 2
    if p.is_symlink() or p.is_dir():
        print("Refusing: the path is a symlink or a directory.", file=sys.stderr)
        return 2
    if p.exists():   # only ever delete something that really is a SQLite database
        with open(p, "rb") as f:
            if f.read(16) != b"SQLite format 3\x00":
                print("Refusing: that file is not a SQLite database.", file=sys.stderr)
                return 2
    if p.exists() and not a.yes:
        print(f"{p} exists. Stop the service, then run again with --yes to replace it with the fresh snapshot.", file=sys.stderr)
        return 2
    for suffix in ("", "-wal", "-shm"):
        Path(str(p) + suffix).unlink(missing_ok=True)
    db.ensure_db(p)
    print(f"Fresh snapshot written to {p}. Start the service now (the demo clock anchors at the first request).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
