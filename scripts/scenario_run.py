"""Scripted, deterministic run of the seven scenario points of the brief, on a fresh copy of the supplied database. Free: no model, no network.

The driver's WORDS are scripted (a fixed message per step) and the tools are called exactly as the assistant calls them; every decision shown (ETA,
feasible slots, who wins a contested slot, what changed, the hand-off, the status text) is made by the real code. The conversation wording is the one
thing a model adds; the real-model runs are in evidence/03-failures and evidence/06-scenario-run.

  python scripts/scenario_run.py [--out evidence/scenario-run/seven-point-scripted-run.md]"""
import argparse
import dataclasses
import json
import re
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import capacity as cap  # noqa: E402
import chat_store  # noqa: E402
import console  # noqa: E402
import db  # noqa: E402
import metrics_from_db  # noqa: E402
import redact  # noqa: E402
import reconcile  # noqa: E402
import replan  # noqa: E402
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
        chat_store.add_message(self.conn, self.tid, "DRIVER", text, self.now, sender_ref=self.drv)   # the conversation is logged like a real one: the measures read it
        return self

    def replies(self, text: str):
        """What the assistant told the driver (scripted wording, logged so clarification turns can be counted)."""
        chat_store.add_message(self.conn, self.tid, "AGENT", text, self.now, sender_ref="assistant")
        return self

    def call(self, name: str, **args):
        return tools.call_tool(self.ctx, name, {"shipment_id": self.ship, **args} if name != "get_my_shipments" else args)


def hm(ts: str) -> str:
    return sc._dt(ts).strftime("%H:%M")


def slot_text(conn, slot_id: str) -> str:
    r = conn.execute("SELECT d.dock_code, s.slot_start_ts, s.slot_end_ts FROM appointment_slots s JOIN docks d ON d.dock_id=s.dock_id WHERE s.slot_id=?", (slot_id,)).fetchone()
    return f"{r['dock_code']} {hm(r['slot_start_ts'])}-{hm(r['slot_end_ts'])}"


PRINTED: dict = {}     # thread id -> rowid of the last chat message already written to the transcript
TURNS: dict = {}       # thread id -> turn number so far


def opt_text(options) -> str:
    return "; ".join(f"{x['number']}. Dock {(x.get('dock') or x.get('dock_code'))} {hm(x['start'])}-{hm(x['end'])}" for x in options)


def transcript(conn, drivers, title: str) -> None:
    """Write the logged chat of these drivers since the last call: every driver and assistant message, in order, with the time and a turn number."""
    say(f"**Chat transcript, {title}** (the driver's words are scripted; the assistant's wording is built in code from the tool results, no model)\n")
    for d in drivers:
        rows = conn.execute("SELECT rowid, sender_type, message_text, message_ts FROM chat_messages WHERE thread_id=? AND rowid>? ORDER BY rowid", (d.tid, PRINTED.get(d.tid, 0))).fetchall()
        if not rows:
            continue
        say(f"{d.ship} / {d.drv} (conversation {d.tid}):\n")
        for r in rows:
            if re.match(r"^[a-z_]+:[{\[]", r[2]):     # internal log rows (options shown, hold result, hand-off json): not part of the conversation; the hand-off record is printed in full at the end
                continue
            TURNS[d.tid] = TURNS.get(d.tid, 0) + 1
            who = "DRIVER" if r[1] == "DRIVER" else "ASSISTANT"
            seed = " (from the supplied history)" if sc._dt(r[3]) < NOW else ""
            say(f"{TURNS[d.tid]}. [{hm(r[3])}] **{who}:** " + r[2].replace("\n", "\n   ") + seed)
        say()
        PRINTED[d.tid] = rows[-1][0]


def opts_rows(r: dict, eta: datetime) -> list[list]:
    return [[o["number"], o.get("dock") or o.get("dock_code"), o.get("start"), o.get("end"), o.get("wait_min", "")] for o in r.get("options", [])]


def edge_cases(out_lines: list[str]) -> None:
    """Class guidance item 6: three bad-data edge cases of the supplied snapshot, BEFORE and AFTER, on a fresh copy. All rules are deterministic code."""
    work = Path(tempfile.mkdtemp(prefix="edge_")) / "edge.db"
    db.build_from_seed(work)
    conn = db.connect(work)
    db.apply_migrations(conn)

    def emit(line=""):
        out_lines.append(line)
        print(line)

    def tbl(headers, rows):
        before = len(OUT)
        table(headers, rows)
        out_lines.extend(OUT[before:])

    def state(label):
        emit(f"**{label}**\n")
        rows = conn.execute("SELECT a.appointment_id, a.shipment_id, a.appointment_status, a.is_current, a.slot_id, x.priority_code, substr(coalesce(a.cancellation_reason,''),1,52) FROM appointments a "
                            "JOIN shipments x ON x.shipment_id=a.shipment_id WHERE a.appointment_id IN ('APT1013A','APT1014A','APT1005') OR a.replaced_appointment_id='APT1005' ORDER BY a.appointment_id").fetchall()
        tbl(["appointment", "shipment", "status", "current", "slot", "priority", "reason on record"], [[r[0], r[1], r[2], r[3], slot_text(conn, r[4]), r[5], r[6]] for r in rows])

    emit("# Edge cases from the supplied data (class guidance item 6): before and after\n")
    emit(f"Fresh copy of the supplied snapshot, time {NOW.isoformat()}. Pre-written rules in reconcile.py, no model. The supplied database file is never modified.\n")
    emit("Proof the data is bad (SQL: scripts/audit_bad_data.py, audit/findings.md): no two shipments share a confirmed slot (the supplied unique index forbids it), but the three cases below are real.\n")
    state("BEFORE")
    waiting = Driver(conn, "SHP1003", NOW)
    waiting.says("I will reach by 10:40, finish unloading by 9 pm.").call("declare_eta", stated_eta="10:40", latest_finish="21:00")
    pre = waiting.says("options please").call("list_options")
    emit("The next waiting truck (SHP1003, ETA 10:40) is offered, BEFORE: " + "; ".join(f"{o.get('dock')} {hm(o['start'])}" for o in pre.get("options", [])) + "\n")

    emit("## a) APT1013A, a pending hold that lapsed at 10:02 and still holds D2 11:00: released by the 30-minute rule\n")
    acts = reconcile.release_lapsed(conn, NOW)
    tbl(["rule", "appointment", "action", "reason"], [[x["rule"], x["appointment_id"], x["action"], x["reason"]] for x in acts])
    post = waiting.says("options again", minutes=1).call("list_options")
    emit("The next waiting truck is now offered, AFTER: " + "; ".join(f"{o.get('dock')} {hm(o['start'])}" for o in post.get("options", [])) + "  (D2 11:00 is free again)\n")
    emit("Driver notice to DRV013: " + " | ".join(r[0] for r in conn.execute("SELECT m.message_text FROM chat_messages m JOIN chat_threads t ON t.thread_id=m.thread_id WHERE t.driver_id='DRV013' AND m.parsed_intent='NOTICE'")) + "\n")

    emit("## b) APT1014A, CRITICAL pending, 21,000 kg on D1 (limit 20,000 kg), ETA 11:25 after the 11:00 start: rejected with a reason code, compatible slot offered\n")
    acts = reconcile.reject_unusable_pending(conn, NOW)
    tbl(["rule", "appointment", "action", "reason code", "detail", "compatible option offered"], [[x["rule"], x["appointment_id"], x["action"], x["reason"], x["detail"][:70],
        (f"{x['alternative']['dock']} {hm(x['alternative']['start'])}-{hm(x['alternative']['end'])}" if x.get("alternative") else f"none: hand-off {x.get('handoff_id')}")] for x in acts])
    emit("Driver notice to DRV014: " + " | ".join(r[0] for r in conn.execute("SELECT m.message_text FROM chat_messages m JOIN chat_threads t ON t.thread_id=m.thread_id WHERE t.driver_id='DRV014' AND m.parsed_intent='NOTICE'")) + "\n")

    emit("## c) APT1005, CONFIRMED on D3 (breakdown 09:15-13:00, and the 20,500 kg load is over D3's 20,000 kg limit): flagged, never changed, replacement proposed for approval\n")
    acts = reconcile.flag_confirmed(conn, NOW)
    tbl(["rule", "appointment", "action", "reason code", "problem", "proposed replacement (pending, needs approval)"], [[x["rule"], x["appointment_id"], x["action"], x["reason"], x["detail"][:60],
        f"{x.get('proposed_appointment', '')} {x.get('proposed_slot', '')}".strip() or f"none: hand-off {x.get('handoff_id')}"] for x in acts])
    wr = [r for r in console.list_requests(conn, NOW) if r.get("system_proposal")]
    emit("What the warehouse sees in its request list: " + "; ".join(f"{r['shipment_id']} {r['slot']} (replaces existing booking, flagged: {r['system_proposal'][:60]})" for r in wr) + "\n")
    state("AFTER (rules a, b, c). The confirmed booking APT1005 is exactly as it was until the warehouse approves.")
    again = reconcile.run_all(conn, NOW)
    emit(f"Running the sweep again does nothing: {len(again)} action(s) (idempotent).\n")
    if wr:
        prop = conn.execute("SELECT appointment_id FROM appointments WHERE replaced_appointment_id='APT1005'").fetchone()[0]
        ok = cap.warehouse_confirm(conn, prop, NOW + timedelta(minutes=2)).ok
        emit(f"The warehouse approves the proposal ({prop}): ok={ok}. Only now does APT1005 give way:\n")
        state("AFTER THE WAREHOUSE APPROVES")
    dup_slots = conn.execute("SELECT count(*) FROM (SELECT slot_id FROM appointments WHERE is_current=1 AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED') GROUP BY slot_id HAVING count(*)>1)").fetchone()[0]
    emit(f"Slots with two active appointments at the end: {dup_slots} (must be 0).\n")
    conn.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--edge-out", help="write the edge-case before/after section (class guidance item 6) to this file")
    ap.add_argument("--edge-only", action="store_true", help="run only the edge cases")
    ap.add_argument("--metrics-out", help="write the judged measures of this scripted run (evidence/metrics.md)")
    ap.add_argument("--handoff-out", help="write the one-hand-off-per-shipment-and-reason section")
    ap.add_argument("--replan-out", help="write the facility replan section (point 7)")
    a = ap.parse_args()
    if a.edge_only:
        lines: list[str] = []
        edge_cases(lines)
        if a.edge_out:
            Path(a.edge_out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.edge_out).write_text("\n".join(lines) + "\n")
        return 0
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
    d12.replies(r1["needs_clarification"])
    r2 = d12.says("Tyre burst, the repair takes 40 minutes.").call("declare_eta", delay_minutes=40, delay_kind="REPAIR_ONLY")
    d12.replies(r2["needs_clarification"])
    r3 = d12.says("About 90 minutes late in total. I must finish unloading by 9 pm.", minutes=1).call(
        "declare_eta", delay_minutes=90, delay_kind="TOTAL_DELAY", latest_finish="21:00", reason="BREAKDOWN", approximate=True)
    d12.replies(f"Noted: you should reach the gate about {hm(r3['eta'])} (confidence {r3['confidence']}) and must finish by 21:00. Shall I look for a later slot?")
    plan = sc._dt(conn.execute("SELECT original_eta_ts FROM shipments WHERE shipment_id='SHP1012'").fetchone()[0])
    table(["driver says", "code answers"], [
        ["I'm running late.", f"ASK: {r1['needs_clarification']}"],
        ["Tyre burst, the repair takes 40 minutes.", f"ASK: {r2['needs_clarification']} (no ETA invented)"],
        ["About 90 minutes late in total, finish by 9 pm.",
         f"ETA {hm(r3['eta'])} = max(plan {plan.strftime('%H:%M')}, now {d12.now.strftime('%H:%M')}) + 90 min; confidence {r3['confidence']}; latest finish 21:00"]])
    transcript(conn, [d12], "point 1")

    # (2) later options compared ---------------------------------------------------------------------------------------------------
    say("## 2. Later options, compared\n")
    o = d12.says("What can I get?").call("list_options")
    eta12 = sc._dt(r3["eta"])
    table(["#", "dock", "start", "end", "wait after ETA (min)"],
          [[x["number"], x.get("dock") or x.get("dock_code"), hm(x["start"]), hm(x["end"]), int((sc._dt(x["start"]) - eta12).total_seconds() // 60)] for x in o["options"]])
    say("Suggestions only: nothing is reserved by showing them.\n")
    d12.replies("Here are your later options. " + opt_text(o["options"]) + ". Say the number you want; nothing is held until you do.")
    transcript(conn, [d12], "point 2")

    # (3) several requests on one facility, (4) two compete for the same capacity --------------------------------------------------
    say("## 3. Several requests on one facility, 4. Two drivers compete for the same capacity\n")
    d06, d13 = Driver(conn, "SHP1006", NOW), Driver(conn, "SHP1013", NOW)
    for d, text, delay in ((d06, "About an hour late, finish by 9 pm.", 60), (d13, "40 minutes late, finish by 9 pm.", 40)):
        rr = d.says(text).call("declare_eta", delay_minutes=delay, delay_kind="TOTAL_DELAY", latest_finish="21:00")
        d.replies(f"Noted: you should reach the gate about {hm(rr['eta'])} and must finish by 21:00. Shall I look for a later slot?")
    lists = {}
    for d in (d12, d06, d13):
        lists[d.ship] = d.says("options please").call("list_options")
        d.replies("Here are your later options. " + opt_text(lists[d.ship].get("options", [])[:3]) + ". Say the number you want.")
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
        hr = d.call("hold_option", option_number=1)
        results.append((d.ship, hr))
        if hr.get("ok"):
            d.replies(f"Held for you: Dock {hr['option']['dock']} {hm(hr['option']['start'])}-{hm(hr['option']['end'])}. Say yes to confirm; the warehouse still has to approve it.")
        else:
            d.replies("Sorry, that slot was just taken by another driver. " + (("New options: " + opt_text(hr.get("alternatives") or hr.get("options") or [])) if (hr.get("alternatives") or hr.get("options")) else "A person will look for another slot."))
    table(["shipment", "hold result", "reason", "fresh alternatives offered"],
          [[s, "HELD" if r.get("ok") else "REFUSED", r.get("reason", ""), len(r.get("alternatives") or r.get("options") or [])] for s, r in results])
    rows = conn.execute("SELECT h.shipment_id, h.hold_status, s.slot_id FROM slot_holds h JOIN appointment_slots s ON s.slot_id=h.slot_id WHERE h.hold_status='HELD'").fetchall()
    per_slot = {}
    for r in rows:
        per_slot.setdefault(r["slot_id"], []).append(r["shipment_id"])
    table(["slot", "drivers holding it now"], [[slot_text(conn, k), ", ".join(v)] for k, v in per_slot.items()])
    say(f"Slots with more than one HELD driver: {sum(1 for v in per_slot.values() if len(v) > 1)} (must be 0)\n")
    transcript(conn, [d12, d06, d13], "points 3 and 4 (the three drivers)")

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
        d12.replies(("That option changed: " + str(c.get("detail", c.get("error", ""))) + ". " + (("New options: " + opt_text(c.get("alternatives") or [])) if c.get("alternatives") else "")).strip())
        transcript(conn, [d12], "point 5")
    else:
        say("(SHP1012 lost the contested slot in step 4, so it has nothing to lose here: the loser of step 4 was already told with fresh alternatives.)\n")

    # (6) an escalation with no automatic outcome -----------------------------------------------------------------------------------
    say("## 6. An escalation: reefer SHP1015, no feasible slot\n")
    d15 = Driver(conn, "SHP1015", NOW)
    d15.says("My reefer unit failed. I'll reach by 6:30 pm and must finish by 9 pm.").call("declare_eta", stated_eta="18:30", latest_finish="21:00", reason="BREAKDOWN")
    d15.replies("Noted: you should reach the gate about 18:30 and must finish by 21:00. Let me check the docks.")
    l15 = d15.call("list_options")
    handoff = l15.get("handoff_id") or (l15.get("escalation") or {}).get("handoff_id")
    ho = conn.execute("SELECT exception_id, severity_code, description FROM driver_exceptions WHERE shipment_id='SHP1015' AND exception_status='ESCALATED' ORDER BY rowid DESC LIMIT 1").fetchone()
    table(["shipment", "options found", "outcome", "hand-off", "severity"], [["SHP1015", len(l15.get("options") or []), "ESCALATED to operations, no slot invented", ho["exception_id"] if ho else "MISSING", ho["severity_code"] if ho else ""]])
    say("What the driver reads next (built from the records, in code):\n")
    final_reply = status.reply(conn, d15.drv, d15.tid, d15.now)     # kept for the closing section, taken now: later steps add a safety report to this driver
    final_rec = console.handoff_detail(conn, ho["exception_id"]) if ho else None
    say("> " + final_reply.replace("\n", "\n> ") + "\n")
    d15.replies(final_reply)
    transcript(conn, [d15], "point 6 (the escalation)")

    # (6b) one hand-off per shipment and reason -----------------------------------------------------------------------------------
    h_start = len(OUT)
    say("## 6b. One hand-off per shipment and reason\n")
    say("The same driver reports the same problem again (same conversation, then a NEW conversation after the old one was handed over), and a different problem (safety) comes in.\n")
    d15.says("My reefer is still broken, any slot at all?", minutes=2).call("list_options")
    n15 = Driver(conn, "SHP1015", d15.now)                      # the old thread is ESCALATED: the driver gets a new one
    n15.says("Reefer still down, I will reach by 7 pm, finish by 9 pm.", minutes=3).call("declare_eta", stated_eta="19:00", latest_finish="21:00")
    n15.call("list_options")
    n15.says("I also feel chest pain.", minutes=1).call("escalate_to_human", reason_code="SAFETY", summary="driver reports chest pain")
    rows15 = conn.execute("SELECT substr(description, 2, instr(description, ']') - 2) r, count(*), group_concat(exception_id), severity_code FROM driver_exceptions "
                          "WHERE shipment_id='SHP1015' AND exception_status='ESCALATED' AND exception_id LIKE 'EXC-%' GROUP BY r").fetchall()
    table(["reason", "open hand-offs for SHP1015", "hand-off id", "severity"], [[r[0], r[1], r[2], r[3]] for r in rows15])
    rec = console.handoff_detail(conn, ho["exception_id"])
    say(f"The no-slot case was reported 3 times (twice in one conversation, once in a new one): still ONE open hand-off, refreshed {rec['record'].get('update_count', 0)} time(s) with the newest summary; "
        "the safety report is a NEW reason, so it is a second case with its own CRITICAL severity. The first summary is kept in the record.\n")
    handoff_lines = OUT[h_start:]

    # the rest of the morning: more drivers, so the measures rest on more than a few conversations --------------------------------------
    say("## The rest of the morning (scripted drivers, so the judged measures below are not an empty sample)\n")
    day_rows = []
    for ship, delay in (("SHP1007", 45), ("SHP1009", 30), ("SHP1017", 60), ("SHP1020", 50)):
        d = Driver(conn, ship, NOW + timedelta(minutes=6))
        d.says(f"About {delay} minutes late in total, finish by 9 pm.").call("declare_eta", delay_minutes=delay, delay_kind="TOTAL_DELAY", latest_finish="21:00")
        lo = d.says("what can I get?", minutes=1).call("list_options")
        if not lo.get("options"):
            day_rows.append([ship, "no option", "hand-off to operations", ""])
            continue
        d.replies("Here are some options.")
        hold = d.says("Option 1", minutes=1).call("hold_option", option_number=1)
        if not hold.get("ok"):
            day_rows.append([ship, f"hold refused ({hold.get('reason')})", "fresh alternatives shown", ""])
            continue
        conf = d.says("Yes, confirm it", minutes=1).call("confirm_option")
        final = conf.get("status")
        if final == "CONFIRMED_PENDING" and ship in ("SHP1007", "SHP1009"):
            appt = conn.execute("SELECT appointment_id FROM appointments WHERE shipment_id=? AND appointment_id LIKE 'APT-HLD-%' ORDER BY rowid DESC", (ship,)).fetchone()[0]
            console.confirm_request(conn, appt, d.now + timedelta(minutes=3))
            final = "warehouse CONFIRMED"
        day_rows.append([ship, f"held option 1 ({hold['option']['dock']} {hm(hold['option']['start'])})", final, f"wait {int((sc._dt(hold['option']['start']) - sc.effective_eta(conn, ship)[0]).total_seconds() // 60)} min after ETA"])
    table(["shipment", "what happened", "outcome", "wait"], day_rows)

    # (7) a facility replan: an early, a late and an unloading truck ---------------------------------------------------------------
    r_start = len(OUT)
    say("## 7. A facility replan: an early, a late and an unloading truck, the priority score against first come first served\n")
    say("Point 7 is a facility-level proposal, not a conversation, so there is no chat transcript: the tables below are its full output.\n")
    rp_path = Path(tempfile.mkdtemp(prefix="replan_")) / "rp.db"
    db.build_from_seed(rp_path)
    rpc = db.connect(rp_path)
    db.apply_migrations(rpc)
    writes = rpc.total_changes
    fc, scr = replan.plan(rpc, "FAC-JAI-01", NOW, "fcfs"), replan.plan(rpc, "FAC-JAI-01", NOW, "score")
    say("Facility FAC-JAI-01 at 10:15 on the supplied snapshot. Objective: less waiting for the trucks that matter most, fewer missed appointments, fewer changes to promised schedules. "
        "A PROPOSAL: it reads structured data, writes nothing, and every change would still go through the hold, request and warehouse-confirm path.\n")
    unl = ", ".join(f"{u['shipment_id']} (unloading since {hm(u['slot_start_ts'])}, planned to finish {u['busy_until'].strftime('%H:%M')}: a fixed task, never moved"
                    + ("; on this snapshot that is already over at 10:15, so it blocks nothing now: shown for completeness)" if u['busy_until'] <= NOW else "; its dock stays busy until then)") for u in scr["unloading"]) or "none"
    early = ", ".join(f"{e['shipment_id']} (ETA {e['eta'].strftime('%H:%M')}, slot {hm(e['slot_start_ts'])}: keeps its appointment)" for e in scr["early"]) or "none"
    n_tight = len(scr["tight"])
    say(f"- **Unloading truck (fixed):** {unl}\n- **Early truck (unchanged):** {early}\n- **Late trucks (replanned):** {scr['summary']['late_trucks']}\n"
        f"- On time but tight (kept, not in the plan): {n_tight}. Not in the plan at all: shipments without an active appointment (finished, cancelled, not yet booked).\n")
    say("This step is a COUNTERFACTUAL on the untouched 10:15 snapshot (a separate fresh copy), not on the database the morning above has already changed.\n")
    by_f, by_s = {x["shipment_id"]: x for x in fc["assigned"]}, {x["shipment_id"]: x for x in scr["assigned"]}
    fmt = lambda x: "no slot: hand-off" if not x["dock"] else f"{x['dock']} {x['start'].strftime('%H:%M')} (wait {x['wait_min']} min)"
    why = lambda c: tools.REASON_TEXT.get(c, {"SLOT_TAKEN": "the slot is taken by a spillover or another booking"}.get(c, c))
    table(["late truck", "score", "why its appointment fails", "first come first served", "score order"],
          [[k, by_s[k]["score"], why(by_s[k]["why"]), fmt(by_f[k]), fmt(by_s[k])] for k in sorted(by_s, key=lambda k: -by_s[k]["score"])])
    hp = [k for k in by_s if by_s[k]["score"] >= 200 and by_s[k]["dock"] and by_f[k]["dock"]]
    better = [k for k in hp if by_s[k]["wait_min"] < by_f[k]["wait_min"]]
    same = [k for k in hp if by_s[k]["wait_min"] == by_f[k]["wait_min"]]
    worse = [k for k in hp if by_s[k]["wait_min"] > by_f[k]["wait_min"]]
    table(["", "first come first served", "score order"], [
        ["late trucks placed", f"{fc['summary']['placed']} of {fc['summary']['late_trucks']}", f"{scr['summary']['placed']} of {scr['summary']['late_trucks']}"],
        ["average wait, all placed trucks (min)", fc["summary"]["avg_wait_min"], scr["summary"]["avg_wait_min"]],
        [f"average wait, the {scr['summary']['high_priority_trucks']} high-priority trucks, score 200 or more (min)", fc["summary"]["avg_wait_high_priority_min"], scr["summary"]["avg_wait_high_priority_min"]],
        ["trucks that need a human (no slot)", fc["summary"]["needing_a_human"], scr["summary"]["needing_a_human"]]])
    say(f"Reading it honestly: of the {len(hp)} placed trucks with a score of 200 or more (an arbitrary line), {len(better)} wait less ({', '.join(better) or 'none'}), {len(same)} the same "
        f"({', '.join(same) or 'none'}) and {len(worse)} MORE ({', '.join(f'{k} +{by_s[k]['wait_min'] - by_f[k]['wait_min']} min' for k in worse) or 'none'}): the order helps the very top of the list, "
        "not every truck above the line. The low-priority trucks pay for it, so the overall average wait goes UP. Nobody is dropped (the same trucks are placed) and the reefer with no slot goes to a human either way. "
        "Missed appointments and the number of changes are not measured: the same late trucks are moved in both plans. The weights are demonstration defaults, not tuned. "
        f"Writes made by the replan: {rpc.total_changes - writes} (it only reads).\n")
    rpc.close()
    replan_lines = OUT[r_start:]

    # integrity summary -------------------------------------------------------------------------------------------------------------
    say("## Integrity check at the end of the run\n")
    dup_slots = conn.execute("SELECT count(*) FROM (SELECT slot_id FROM appointments WHERE is_current=1 AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED') GROUP BY slot_id HAVING count(*)>1)").fetchone()[0]
    dup_holds = conn.execute("SELECT count(*) FROM (SELECT slot_id FROM slot_holds WHERE hold_status='HELD' GROUP BY slot_id HAVING count(*)>1)").fetchone()[0]
    table(["check", "result"], [["slots with two active appointments", dup_slots], ["slots with two live holds", dup_holds]])
    metrics_md = metrics_from_db.to_markdown(metrics_from_db.compute(conn, NOW + timedelta(minutes=20), since=NOW.isoformat()), NOW + timedelta(minutes=20))
    conn.close()
    edge_lines: list[str] = []
    say("## Edge cases from the supplied data (class guidance item 6)\n")
    edge_cases(edge_lines)
    OUT.extend(edge_lines)
    say("## Ending: the one escalation, SHP1015 (reefer, no feasible slot)\n")
    say("Everything above ends here. The reefer truck cannot reach before 18:30, the only reefer dock (D5) goes into maintenance at 18:00, so no slot is safe and none is invented. "
        "Code writes this hand-off; a person takes the case.\n")
    if final_rec:
        rec = redact.redact_obj(final_rec.get("record") or {})
        say("```json\n" + json.dumps(rec, indent=2, ensure_ascii=False, default=str) + "\n```\n")
        say(f"Hand-off id {final_rec['handoff_id']}, severity {final_rec.get('severity', '')}. What the driver reads:\n")
        say("> " + final_reply.replace("\n", "\n> ") + "\n")
        say("**On the live site.** Ops hand-off for SHP1015 on the live site: reason NO_FEASIBLE_SLOT, ETA 18:30 (driver-declared, low confidence), priority HIGH, load type temperature-controlled, "
            "latest finish 21:00, appointment APT1015A on SLOT-JAI-066, no options shown, no holds tried, next step for the warehouse planner.\n")
        say("![Ops hand-offs list and the top of the SHP1015 hand-off record](../screenshots/02-shp1015-handoff-record-top.jpg)\n")
        say("![The rest of the SHP1015 hand-off record: holds tried, options shown, reason code, suggested next step](../screenshots/03-shp1015-handoff-record-bottom.jpg)\n")
        say("Note: the seeded row EXC005 for the same shipment exists in the supplied data (reason shown as OTHER, the second row in the list) and carries no hand-off record, so the console shows none for it; "
            "the first row is the complete record written by the code.\n")
    else:
        say("MISSING: no hand-off was written for SHP1015.\n")
    if a.edge_out:
        Path(a.edge_out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.edge_out).write_text("\n".join(edge_lines) + "\n")
    for target, text in ((a.handoff_out, "\n".join(handoff_lines) + "\n"), (a.replan_out, "\n".join(replan_lines) + "\n"),
                         (a.metrics_out, "# Judged measures: scripted scenario on the demo clock, NOT production data\n\n"
                          "Source: `python scripts/scenario_run.py --metrics-out evidence/metrics.md`. A scripted morning (the drivers listed in the run) on a fresh copy of the supplied snapshot, demo clock 2026-08-04 10:15, "
                          "no model, no network. Their words are scripted and every decision (ETA, options, holds, hand-offs, the warehouse's answers) is real code on the real database, so the "
                          "numbers show the mechanics, not real traffic: a driver population of this size is a demonstration, not a statistic. For model-in-the-loop numbers see "
                          "`evidence/06-scenario-run/measures-final-run.md` (real model, 10 cases).\n\n" + metrics_md.split("\n", 2)[2] + "\n"
                          "Definitions are in the header of `scripts/metrics_from_db.py`. Wait = slot start minus the ETA on file, one allocation per shipment (its latest live hold, request or booking); utilisation = slots used over slots in the facility, INCLUDING the supplied snapshot's existing bookings, and the scripted day is small. A case is one driver; 'resolved without a human' only shows that the scripted flows work, it is not a rate. `Resolved without a human` counts the SHP1015 reefer and the safety report as human cases.\n")):
        if target:
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            Path(target).write_text(text)
    if a.out:
        p = Path(a.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join(OUT) + "\n")
    return 0 if dup_slots == 0 and dup_holds == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
