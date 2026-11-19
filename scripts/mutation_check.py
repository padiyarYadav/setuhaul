"""Integrity proof, live: ten drivers race one slot, with and without the protections (about 10 seconds, no model, no cost).

  python scripts/mutation_check.py [--races 15]

PROTECTED = the real code (BEGIN IMMEDIATE + the partial unique indexes). BROKEN = the same race with the transaction lock and the unique indexes
removed on a throwaway database. The protected run must show exactly one winner every time; the broken run shows how many drivers would have been
promised the same slot. Never touches your databases."""
import argparse
import contextlib
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import capacity as cap  # noqa: E402
import db  # noqa: E402
from conftest import NOW, driver_of, free_slot  # noqa: E402
from test_integrity import RACERS, run_threads  # noqa: E402


def trial(broken: bool) -> tuple[int, int]:
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp) / "t.db"
        db.build_from_seed(d)
        c = db.connect(d)
        db.apply_migrations(c)
        if broken:
            c.execute("DROP INDEX ux_active_hold_per_slot")
            c.execute("DROP INDEX ux_active_hold_per_shipment")
        slot = free_slot(c)
        res = run_threads(d, [lambda cn, s=s: cap.hold_slot(cn, driver_of(cn, s), s, slot, NOW, f"k-{s}") for s in RACERS])
        held = c.execute("SELECT count(*) FROM slot_holds WHERE slot_id=? AND hold_status='HELD'", (slot,)).fetchone()[0]
        c.close()
        return sum(r.ok for r in res), held


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--races", type=int, default=15)
    n = ap.parse_args().races
    real = db.immediate
    try:
        for label, broken in (("PROTECTED (real code)", False), ("BROKEN (no BEGIN IMMEDIATE, no unique index)", True)):
            db.immediate = (lambda conn: contextlib.nullcontext(conn)) if broken else real
            outs = [trial(broken) for _ in range(n)]
            bad = sum(1 for w, h in outs if w > 1 or h > 1)
            print(f"{label}: {n} races, winners per race = {[w for w, _ in outs]}, races with a double booking = {bad}")
    finally:
        db.immediate = real
    return 0


if __name__ == "__main__":
    sys.exit(main())
