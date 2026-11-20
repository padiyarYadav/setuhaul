"""Scripted, deterministic run of the seven scenario points of the brief, on a fresh copy of the supplied database. Free: no model, no network.

The driver's WORDS are scripted (a fixed message per step) and the tools are called exactly as the assistant calls them; every decision shown (ETA,
feasible slots, who wins a contested slot, what changed, the hand-off, the status text) is made by the real code. The conversation wording is the one
thing a model adds; the real-model runs are in evidence/03-failures and evidence/06-scenario-run.

  python scripts/scenario_run.py [--out evidence/scenario-run/seven-point-scripted-run.md]"""
import argparse
import dataclasses
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import capacity as cap  # noqa: E402
import chat_store  # noqa: E402
import db  # noqa: E402
import scheduler as sc  # noqa: E402
import status  # noqa: E402
import tools  # noqa: E402

NOW = datetime.fromisoformat("2026-08-04T10:15:00+05:30")   # the snapshot time (assumption, stated in the docs)
OUT: list[str] = []


def say(line: str = "") -> None:
    OUT.append(line)
    print(line)


def table(headers: list[str], rows: list[list]) -> None:
    rows = [[str(c) for c in r] for r in rows]
    w = [max(len(h), *(len(r[i]) for r in rows)) if rows else len(h) for i, h in enumerate(headers)]
    say("| " + " | ".join(h.ljust(w[i]) for i, h in enumerate(headers)) + " |")
    say("|" + "|".join("-" * (x + 2) for x in w) + "|")
    for r in rows:
        say("| " + " | ".join(c.ljust(w[i]) for i, c in enumerate(r)) + " |")
    say()


class Driver:
    """One driver's session: the id comes from the 'token' (here the shipment's owner), never from an argument to a tool."""
    def __init__(self, conn, ship: str, now: datetime):
        self.conn, self.ship, self.n = conn, ship, 0
        self.drv = conn.execute("SELECT driver_id FROM shipments WHERE shipment_id=?", (ship,)).fetchone()[0]
        self.now = now
        self.tid = chat_store.open_thread(conn, self.drv, now)

    def says(self, text: str, minutes: int = 0):
        self.n += 1
        self.now = self.now + timedelta(minutes=minutes)
        self.ctx = tools.ToolContext(conn=self.conn, driver_id=self.drv, now=self.now, thread_id=self.tid, message_id=f"{self.ship}-M{self.n}",
                                     turn_key=f"{self.ship}-K{self.n}", user_text=text)
        return self

    def call(self, name: str, **args):
        return tools.call_tool(self.ctx, name, {"shipment_id": self.ship, **args} if name != "get_my_shipments" else args)


def hm(ts: str) -> str:
    return sc._dt(ts).strftime("%H:%M")


def slot_text(conn, slot_id: str) -> str:
    r = conn.execute("SELECT d.dock_code, s.slot_start_ts, s.slot_end_ts FROM appointment_slots s JOIN docks d ON d.dock_id=s.dock_id WHERE s.slot_id=?", (slot_id,)).fetchone()
    return f"{r['dock_code']} {hm(r['slot_start_ts'])}-{hm(r['slot_end_ts'])}"


def opts_rows(r: dict, eta: datetime) -> list[list]:
    return [[o["number"], o.get("dock") or o.get("dock_code"), o.get("start"), o.get("end"), o.get("wait_min", "")] for o in r.get("options", [])]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="scenario_")) / "scenario.db"
    db.build_from_seed(work)
    conn = db.connect(work)
    db.apply_migrations(conn)
    say(f"# Scripted seven-point scenario run ({NOW.isoformat()}, fresh copy of the supplied database)\n")
    say("Words are scripted, decisions are code. Zero model calls, zero cost.\n")

    # (1) a delay with clarifying questions ----------------------------------------------------------------------------------------
    say("## 1. A delay, with clarifying questions\n")
    d12 = Driver(conn, "SHP1012", NOW)
    r1 = d12.says("I'm running late.").call("declare_eta")
    r2 = d12.says("Tyre burst, the repair takes 40 minutes.").call("declare_eta", delay_minutes=40, delay_kind="REPAIR_ONLY")
    r3 = d12.says("About 90 minutes late in total. I must finish unloading by 9 pm.", minutes=1).call(
        "declare_eta", delay_minutes=90, delay_kind="TOTAL_DELAY", latest_finish="21:00", reason="BREAKDOWN", approximate=True)
    plan = sc._dt(conn.execute("SELECT original_eta_ts FROM shipments WHERE shipment_id='SHP1012'").fetchone()[0])
    table(["driver says", "code answers"], [
        ["I'm running late.", f"ASK: {r1['needs_clarification']}"],
        ["Tyre burst, the repair takes 40 minutes.", f"ASK: {r2['needs_clarification']} (no ETA invented)"],
        ["About 90 minutes late in total, finish by 9 pm.",
         f"ETA {hm(r3['eta'])} = max(plan {plan.strftime('%H:%M')}, now {d12.now.strftime('%H:%M')}) + 90 min; confidence {r3['confidence']}; latest finish 21:00"]])

    # (2) later options compared ---------------------------------------------------------------------------------------------------
    say("## 2. Later options, compared\n")
    o = d12.says("What can I get?").call("list_options")
    eta12 = sc._dt(r3["eta"])
    table(["#", "dock", "start", "end", "wait after ETA (min)"],
          [[x["number"], x.get("dock") or x.get("dock_code"), hm(x["start"]), hm(x["end"]), int((sc._dt(x["start"]) - eta12).total_seconds() // 60)] for x in o["options"]])
    say("Suggestions only: nothing is reserved by showing them.\n")

    # (3) several requests on one facility, (4) two compete for the same capacity --------------------------------------------------
    say("## 3. Several requests on one facility, 4. Two drivers compete for the same capacity\n")
    d06, d13 = Driver(conn, "SHP1006", NOW), Driver(conn, "SHP1013", NOW)
    for d, text, delay in ((d06, "About an hour late, finish by 9 pm.", 60), (d13, "40 minutes late, finish by 9 pm.", 40)):
        d.says(text).call("declare_eta", delay_minutes=delay, delay_kind="TOTAL_DELAY", latest_finish="21:00")
    lists = {d.ship: d.says("options please").call("list_options") for d in (d12, d06, d13)}
    table(["shipment", "facility", "options shown (#1 .. #3)"], [[s, conn.execute("SELECT destination_facility_id FROM shipments WHERE shipment_id=?", (s,)).fetchone()[0],
          "; ".join(f"{x.get('dock') or x.get('dock_code')} {hm(x['start'])}" for x in l.get("options", [])[:3]) or l.get("note", l.get("escalated", ""))] for s, l in lists.items()])
    first = {}
    for sid, l in lists.items():
        if l.get("options"):
            first.setdefault((l["options"][0].get("dock") or l["options"][0].get("dock_code"), l["options"][0]["start"]), []).append(sid)
    shared = {k: v for k, v in first.items() if len(v) > 1}
    say("Same slot offered as option 1 to more than one driver at once: "
        + (", ".join(f"{k[0]} {hm(k[1])} -> {v}" for k, v in shared.items()) or "none") + ". All of them say 'Option 1' next.\n")
    results = []
    for d in (d12, d06, d13):
        d.says("Option 1", minutes=1)
        results.append((d.ship, d.call("hold_option", option_number=1)))
    table(["shipment", "hold result", "reason", "fresh alternatives offered"],
          [[s, "HELD" if r.get("ok") else "REFUSED", r.get("reason", ""), len(r.get("alternatives") or r.get("options") or [])] for s, r in results])
    rows = conn.execute("SELECT h.shipment_id, h.hold_status, s.slot_id FROM slot_holds h JOIN appointment_slots s ON s.slot_id=h.slot_id WHERE h.hold_status='HELD'").fetchall()
    per_slot = {}
    for r in rows:
        per_slot.setdefault(r["slot_id"], []).append(r["shipment_id"])
    table(["slot", "drivers holding it now"], [[slot_text(conn, k), ", ".join(v)] for k, v in per_slot.items()])
    say(f"Slots with more than one HELD driver: {sum(1 for v in per_slot.values() if len(v) > 1)} (must be 0)\n")

    # (5) an option changes or disappears and the driver is told --------------------------------------------------------------------
    say("## 5. An option changes or disappears, and the driver is told\n")
    held = conn.execute("SELECT h.slot_id, s.dock_id, s.slot_start_ts, s.slot_end_ts FROM slot_holds h JOIN appointment_slots s ON s.slot_id=h.slot_id "
                        "WHERE h.shipment_id='SHP1012' AND h.hold_status='HELD'").fetchone()
    if held:
        conn.execute("INSERT INTO dock_status_events(dock_event_id,dock_id,event_type,event_start_ts,event_end_ts,reason,created_at) VALUES ('E-SCENARIO',?,'BREAKDOWN',?,?,'scenario: dock breakdown',?)",
                     (held["dock_id"], held["slot_start_ts"], held["slot_end_ts"], d12.now.isoformat()))
        say(f"Event: the dock of the held slot ({slot_text(conn, held['slot_id'])}) breaks down while the driver decides.\n")
        c = d12.says("Yes, confirm it", minutes=2).call("confirm_option")
        table(["driver says", "result", "what the driver is told", "new options"], [["Yes, confirm it", "REFUSED" if not c.get("ok") else "BOOKED", c.get("detail", c.get("error", "")), len(c.get("alternatives") or [])]])
    else:
        say("(SHP1012 lost the contested slot in step 4, so it has nothing to lose here: the loser of step 4 was already told with fresh alternatives.)\n")

    # (6) an escalation with no automatic outcome -----------------------------------------------------------------------------------
    say("## 6. An escalation: reefer SHP1015, no feasible slot\n")
    d15 = Driver(conn, "SHP1015", NOW)
    d15.says("My reefer unit failed. I'll reach by 6:30 pm and must finish by 9 pm.").call("declare_eta", stated_eta="18:30", latest_finish="21:00", reason="BREAKDOWN")
    l15 = d15.call("list_options")
    handoff = l15.get("handoff_id") or (l15.get("escalation") or {}).get("handoff_id")
    ho = conn.execute("SELECT exception_id, severity_code, description FROM driver_exceptions WHERE shipment_id='SHP1015' AND exception_status='ESCALATED' ORDER BY rowid DESC LIMIT 1").fetchone()
    table(["shipment", "options found", "outcome", "hand-off", "severity"], [["SHP1015", len(l15.get("options") or []), "ESCALATED to operations, no slot invented", ho["exception_id"] if ho else "MISSING", ho["severity_code"] if ho else ""]])
    say("What the driver reads next (built from the records, in code):\n")
    say("> " + status.reply(conn, d15.drv, d15.tid, d15.now).replace("\n", "\n> ") + "\n")

    # (7) the optional replan -------------------------------------------------------------------------------------------------------
    say("## 7. Optional: a scheduling-tool replan\n")
    say("NOT BUILT (decision 8, a stated gap): no facility-level replan or dispatch score. The offer-time priority policy (priority.py) is the only ordering logic. "
        "This step is shown as not built, not faked.\n")

    # integrity summary -------------------------------------------------------------------------------------------------------------
    say("## Integrity check at the end of the run\n")
    dup_slots = conn.execute("SELECT count(*) FROM (SELECT slot_id FROM appointments WHERE is_current=1 AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED') GROUP BY slot_id HAVING count(*)>1)").fetchone()[0]
    dup_holds = conn.execute("SELECT count(*) FROM (SELECT slot_id FROM slot_holds WHERE hold_status='HELD' GROUP BY slot_id HAVING count(*)>1)").fetchone()[0]
    table(["check", "result"], [["slots with two active appointments", dup_slots], ["slots with two live holds", dup_holds]])
    conn.close()
    if a.out:
        p = Path(a.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join(OUT) + "\n")
    return 0 if dup_slots == 0 and dup_holds == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
