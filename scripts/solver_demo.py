"""The deterministic priority score, shown free (class guidance item 7): the scores of the supplied trucks, then two trucks contending for one slot, first come first served
versus score order. The database transaction is still the only arbiter.
  python scripts/solver_demo.py [--out evidence/solver/01-score-vs-fcfs.md]"""
import argparse
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import chat_store  # noqa: E402
import db  # noqa: E402
import priority  # noqa: E402
import solver  # noqa: E402
import tools  # noqa: E402

NOW = datetime.fromisoformat("2026-08-04T10:15:00+05:30")
OUT: list[str] = []


def say(s=""):
    OUT.append(s)
    print(s)


def table(h, rows):
    say("| " + " | ".join(h) + " |")
    say("|" + "|".join("---" for _ in h) + "|")
    for r in rows:
        say("| " + " | ".join(str(x) for x in r) + " |")
    say()


def waiting(c, ship):
    drv = c.execute("SELECT driver_id FROM shipments WHERE shipment_id=?", (ship,)).fetchone()[0]
    ctx = tools.ToolContext(conn=c, driver_id=drv, now=NOW, thread_id=chat_store.open_thread(c, drv, NOW), message_id=f"S-{ship}")
    tools.call_tool(ctx, "declare_eta", {"shipment_id": ship, "delay_minutes": 60, "latest_finish": "21:00"})
    chat_store.add_message(c, ctx.thread_id, "DRIVER", "late", NOW, sender_ref=drv)
    return ctx


def offered(c, ctx, ship):
    r = tools.call_tool(ctx, "list_options", {"shipment_id": ship})
    return [f"{o['dock']} {o['start'][11:16]}" for o in r["options"]], bool(r.get("must_tell_driver"))


def fresh():
    p = Path(tempfile.mkdtemp(prefix="sol_")) / "s.db"
    db.build_from_seed(p)
    c = db.connect(p)
    db.apply_migrations(c)
    return c


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    say("# Deterministic priority score (class guidance item 7)\n")
    say("score = urgency (CRITICAL 300, HIGH 200, NORMAL 100, LOW 0; a perishable load counts as at least HIGH) + cargo (+15 perishable) + lost appointment (+20) + vehicle's next shipment (+10). "
        "Fixed weights, not tuned. It only orders who is OFFERED a contended slot first; the atomic transaction still commits.\n")
    c = fresh()
    rows = []
    for s in ("SHP1009", "SHP1005", "SHP1006", "SHP1010", "SHP1012", "SHP1003"):
        sc_ = solver.score(c, s, NOW)
        p = c.execute("SELECT priority_code, temperature_control_required FROM shipments WHERE shipment_id=?", (s,)).fetchone()
        rows.append([s, p[0] + (" reefer" if p[1] else ""), sc_.urgency, sc_.cargo, sc_.lost, sc_.vehicle_next, f"**{sc_.total}**"])
    table(["shipment", "priority", "urgency", "cargo", "lost appointment", "vehicle next", "score"], sorted(rows, key=lambda r: -int(r[-1].strip("*"))))
    say("## Two trucks, one slot (SHP1012 NORMAL asks first, SHP1006 HIGH asks second; both writing within the 5-minute window)\n")
    c1 = fresh()
    ctx12, ctx06 = waiting(c1, "SHP1012"), waiting(c1, "SHP1006")
    real = priority.protected_slots
    priority.protected_slots = lambda *a, **k: (frozenset(), 0)       # FCFS: no score ordering
    try:
        f12, _ = offered(c1, ctx12, "SHP1012")
        f06, _ = offered(c1, ctx06, "SHP1006")
    finally:
        priority.protected_slots = real
    c2 = fresh()
    ctx12b, ctx06b = waiting(c2, "SHP1012"), waiting(c2, "SHP1006")
    s06, _ = offered(c2, ctx06b, "SHP1006")
    s12, told = offered(c2, ctx12b, "SHP1012")
    table(["", "SHP1012 (NORMAL, score 100) is offered", "SHP1006 (HIGH, score 230) is offered"],
          [["First come first served (before)", "; ".join(f12), "; ".join(f06)], ["Score order (after)", "; ".join(s12) + ("  (told a higher-priority delivery waits)" if told else ""), "; ".join(s06)]])
    say(f"The slot SHP1006 is waiting for ({s06[0]}) is left out of SHP1012's list in the after case: {'yes' if s06[0] not in s12 else 'no'}. Nothing is held for anyone; whoever takes a slot first, the transaction decides.\n")
    say("Assumptions: the weights are demonstration defaults; 5 operations coordinators per shift are always available (hand-offs are assumed picked up inside the shift; coordinator capacity is not modelled); "
        "a request outside the 5-minute window, or for a slot nobody else wants, is first come first served; the vehicle's next shipment is only known to exist, not its deadline.")
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text("\n".join(OUT) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
