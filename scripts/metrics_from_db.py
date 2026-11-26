"""The judged measures, computed from the DATABASE alone (holds, appointments, hand-offs, chat messages, dock events). Read-only: it never writes.
Works on any copy of the work database after a session or a scenario run; no model, no network, no cost.

  python scripts/metrics_from_db.py --db data/setuhaul_work.db [--now 2026-08-04T10:15:00+05:30] [--out evidence/metrics.md]

Definitions (each is a plain SQL or Python rule below, so a number can be checked by hand):
  time to usable outcome        first driver message of a driver (a CASE is one driver, even over several threads) -> first hold, request to the warehouse, or hand-off that follows it (minutes)
  resolved without a human      share of cases with a usable outcome that had NO hand-off after the thread's first driver message (a hand-off that comes after a hold still counts as a human taking over)
  conflicting/duplicate         slots with two live holds, slots with two active appointments, shipments with two current appointments (MUST be 0)
  options found infeasible later live holds (HELD) created before a blocking dock event that overlaps the held slot, i.e. a promised option that stopped working
  average driver wait           slot start minus the ETA on file, for every slot the assistant allocated (a live hold, or a hold that became a request or a booking); a negative figure means the slot starts before the ETA and is reported as is
  slot utilisation              active appointments + live holds, in slot units, over slots that are not blocked, per facility
  priority-policy violations    a live allocation by a lower-ranked truck of a slot that a higher-ranked WAITING truck at the same facility could take earlier than its own best option
  clarification turns           assistant replies that asked a question before the thread's first usable outcome"""
import argparse
import sqlite3
import statistics
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
import priority  # noqa: E402
import scheduler as sc  # noqa: E402


def _dt(s):
    return sc._dt(s)


def mins(a, b):
    return round((_dt(b) - _dt(a)).total_seconds() / 60, 1)


def compute(conn: sqlite3.Connection, now: datetime, since: str = "2026-08-04") -> dict:
    m: dict = {}
    # threads with a driver message on or after `since` (a conversation may continue a thread that was opened earlier, such as the supplied history)
    # CASES, one per driver: a driver with a driver message on or after `since` (a conversation may continue a thread opened earlier, or move to a new thread after a hand-off;
    # events are therefore counted per driver, never twice). Timestamps are compared as text: correct while every stored time has the same +05:30 ISO form (db.iso).
    drivers = [r[0] for r in conn.execute("SELECT DISTINCT t.driver_id FROM chat_messages c JOIN chat_threads t ON t.thread_id=c.thread_id WHERE c.sender_type='DRIVER' AND c.message_ts >= ? ORDER BY t.driver_id", (since,))]
    times, clar_counts, usable, handed = [], [], 0, 0
    for drv in drivers:
        ts = conn.execute("SELECT min(c.message_ts) FROM chat_messages c JOIN chat_threads t ON t.thread_id=c.thread_id WHERE t.driver_id=? AND c.sender_type='DRIVER' AND c.message_ts >= ?", (drv, since)).fetchone()[0]
        events = []
        for r in conn.execute("SELECT created_at FROM slot_holds WHERE driver_id=? AND created_at>=?", (drv, ts)):
            events.append((r[0], "hold"))
        for r in conn.execute("SELECT reported_at FROM driver_exceptions WHERE driver_id=? AND exception_status='ESCALATED' AND reported_at>=?", (drv, ts)):
            events.append((r[0], "handoff"))
        if not events:
            continue
        events.sort(key=lambda e: _dt(e[0]))
        usable += 1
        times.append(mins(ts, events[0][0]))
        if any(k == "handoff" for _, k in events):
            handed += 1
        clar_counts.append(conn.execute("SELECT count(*) FROM chat_messages m JOIN chat_threads t ON t.thread_id=m.thread_id WHERE t.driver_id=? AND m.sender_type='AGENT' AND m.message_text LIKE '%?%' AND m.message_ts>=? AND m.message_ts<?",
                                        (drv, ts, events[0][0])).fetchone()[0])
    m["threads_with_outcome"] = usable      # cases: drivers who reached a usable outcome
    m["time_to_usable_min"] = {"median": statistics.median(times), "max": max(times)} if times else None
    m["resolved_without_human"] = {"threads": usable - handed, "of": usable, "share": round((usable - handed) / usable, 2) if usable else None}
    m["clarification_turns_per_case"] = round(statistics.mean(clar_counts), 2) if clar_counts else None

    m["conflicts"] = {
        "slots_with_two_live_holds": conn.execute("SELECT count(*) FROM (SELECT slot_id FROM slot_holds WHERE hold_status='HELD' GROUP BY slot_id HAVING count(*)>1)").fetchone()[0],
        "slots_with_two_active_appointments": conn.execute("SELECT count(*) FROM (SELECT slot_id FROM appointments WHERE is_current=1 AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') GROUP BY slot_id HAVING count(*)>1)").fetchone()[0],
        "shipments_with_two_current_appointments": conn.execute("SELECT count(*) FROM (SELECT shipment_id FROM appointments WHERE is_current=1 AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') GROUP BY shipment_id HAVING count(*)>1)").fetchone()[0]}

    m["options_infeasible_later"] = conn.execute(
        "SELECT count(*) FROM slot_holds h JOIN appointment_slots s ON s.slot_id=h.slot_id JOIN dock_status_events e ON e.dock_id=s.dock_id "
        "WHERE h.hold_status='HELD' AND e.event_type IN ('BREAKDOWN','MAINTENANCE','BLOCKED','OUT_OF_SERVICE') AND e.created_at > h.created_at AND e.event_start_ts < s.slot_end_ts AND (e.event_end_ts IS NULL OR e.event_end_ts > s.slot_start_ts)").fetchone()[0]

    waits = []
    latest: dict[str, str] = {}      # ONE allocation per shipment: its latest hold that is still alive (held, or turned into a request or booking that still stands)
    for r in conn.execute("SELECT h.shipment_id, s.slot_start_ts FROM slot_holds h JOIN appointment_slots s ON s.slot_id=h.slot_id WHERE h.hold_status='HELD' OR (h.hold_status='CONFIRMED' AND EXISTS "
                          "(SELECT 1 FROM appointments a WHERE a.appointment_id=h.appointment_id AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS'))) ORDER BY h.rowid"):
        latest[r["shipment_id"]] = r["slot_start_ts"]
    for ship, start in latest.items():
        try:
            waits.append(mins(sc.effective_eta(conn, ship)[0].isoformat(), start))
        except ValueError:
            pass
    m["average_driver_wait_min"] = {"n": len(waits), "mean": round(statistics.mean(waits), 1) if waits else None}

    util = {}
    for f in conn.execute("SELECT facility_id FROM facilities"):
        fid = f[0]
        total = conn.execute("SELECT count(*) FROM appointment_slots s JOIN docks d ON d.dock_id=s.dock_id WHERE d.facility_id=? AND COALESCE(s.is_blocked,0)=0", (fid,)).fetchone()[0] \
            if "is_blocked" in {r[1] for r in conn.execute("PRAGMA table_info(appointment_slots)")} else \
            conn.execute("SELECT count(*) FROM appointment_slots s JOIN docks d ON d.dock_id=s.dock_id WHERE d.facility_id=?", (fid,)).fetchone()[0]
        used = conn.execute("SELECT count(DISTINCT s.slot_id) FROM appointment_slots s JOIN docks d ON d.dock_id=s.dock_id WHERE d.facility_id=? AND (EXISTS (SELECT 1 FROM appointments a WHERE a.slot_id=s.slot_id AND a.is_current=1 "
                            "AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')) OR EXISTS (SELECT 1 FROM slot_holds h WHERE h.slot_id=s.slot_id AND h.hold_status='HELD'))", (fid,)).fetchone()[0]
        util[fid] = {"slots_used": used, "slots_total": total, "share": round(used / total, 3) if total else None}
    m["slot_utilisation"] = util

    viol = []
    for a in conn.execute("SELECT h.shipment_id, h.slot_id, s.slot_start_ts, x.destination_facility_id AS fac FROM slot_holds h JOIN appointment_slots s ON s.slot_id=h.slot_id JOIN shipments x ON x.shipment_id=h.shipment_id WHERE h.hold_status='HELD'").fetchall():
        mine = priority.rank(conn, a["shipment_id"], now)
        for c in priority.waiting_competitors(conn, a["shipment_id"], now):
            if priority.rank(conn, c["shipment_id"], now) > mine and sc.check_feasibility(conn, c["shipment_id"], a["slot_id"], now).ok:
                lf = _dt(c["latest_acceptable_ts"]) if c["latest_acceptable_ts"] else None
                top = sc.list_options(conn, c["shipment_id"], now, latest_finish=lf, limit=1)
                if not top.options or _dt(a["slot_start_ts"]) <= _dt(top.options[0].start.isoformat() if hasattr(top.options[0].start, "isoformat") else top.options[0].start):
                    viol.append((a["shipment_id"], c["shipment_id"], a["slot_id"]))
    m["priority_violations"] = {"count": len(viol), "cases": viol}
    return m


def to_markdown(m: dict, now: datetime) -> str:
    c = m["conflicts"]
    rows = [
        ("Time to usable outcome (minutes)", "n/a (no completed thread)" if not m["time_to_usable_min"] else f"median {m['time_to_usable_min']['median']}, max {m['time_to_usable_min']['max']} over {m['threads_with_outcome']} driver case(s)"),
        ("Resolved without a human", "n/a" if m["resolved_without_human"]["share"] is None else f"{m['resolved_without_human']['threads']} of {m['resolved_without_human']['of']} ({int(m['resolved_without_human']['share'] * 100)}%)"),
        ("Conflicting or duplicate allocations (must be 0)", f"{sum(c.values())}  (two live holds on a slot {c['slots_with_two_live_holds']}, two active appointments on a slot {c['slots_with_two_active_appointments']}, two current appointments for a shipment {c['shipments_with_two_current_appointments']})"),
        ("Options found infeasible later", str(m["options_infeasible_later"])),
        ("Average driver wait after rescheduling (minutes after ETA)", "n/a" if m["average_driver_wait_min"]["mean"] is None else f"{m['average_driver_wait_min']['mean']} over {m['average_driver_wait_min']['n']} allocation(s)"),
        ("Slot utilisation", "; ".join(f"{k}: {v['slots_used']}/{v['slots_total']} ({int((v['share'] or 0) * 100)}%)" for k, v in m["slot_utilisation"].items())),
        ("Priority-policy violations", f"{m['priority_violations']['count']} {m['priority_violations']['cases'] or ''}".strip()),
        ("Clarification turns per case", "n/a" if m["clarification_turns_per_case"] is None else str(m["clarification_turns_per_case"])),
    ]
    out = [f"# Judged measures from the database (as of {now.isoformat()})", "", "Computed by `scripts/metrics_from_db.py`: read-only, no model, definitions in the script header.", "",
           "| Measure | Value |", "|---|---|"] + [f"| {a} | {b} |" for a, b in rows]
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--now", default="2026-08-04T10:15:00+05:30")
    ap.add_argument("--since", default="2026-08-04", help="only threads opened on or after this ISO date")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    conn = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    now = datetime.fromisoformat(a.now)
    md = to_markdown(compute(conn, now, a.since), now)
    print(md)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
