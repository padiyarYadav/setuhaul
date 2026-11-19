"""Compute the judged measures from a stored ladder run (no model calls, no cost):
   python scripts/compute_measures.py evidence/03-failures/ladder-run-5-final [--out evidence/06-scenario-run/measures-run-5.md]"""
import argparse
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
from evals import measures  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    seed = Path(tempfile.mkdtemp()) / "seed.db"       # priorities come from the committed seed, never from the work copy
    db.build_from_seed(seed)
    c = db.connect(seed)
    rows = c.execute("SELECT driver_id, priority_code FROM shipments WHERE current_status NOT IN ('COMPLETED','CANCELLED')").fetchall()
    count: dict[str, int] = {}
    for r in rows:
        count[r["driver_id"]] = count.get(r["driver_id"], 0) + 1
    prio = {r["driver_id"]: r["priority_code"] for r in rows if count[r["driver_id"]] == 1}   # only drivers with ONE active shipment have a priority
    m = measures.run_measures(Path(a.run_dir), prio)
    md = measures.to_markdown(m, f"Judged measures: {Path(a.run_dir).name}")
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(md)
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
