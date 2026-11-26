"""Facility replan (scenario point 7, the optional scheduling tool; class guidance item 7). A PROPOSAL, never a commit: it reads structured data only (shipments, appointments,
slots, docks, the deterministic score), never free text, and writes nothing. Any change it suggests still goes through the capacity layer (hold, request, warehouse confirm).

Objective in plain words: less waiting for the trucks that matter most (the 'high priority' line is a score of 200 or more, an arbitrary threshold). Missed appointments and the number of changes are NOT measured here: the same late trucks are moved either way.
One facility, three kinds of truck:
  UNLOADING  an appointment already IN_PROGRESS: a fixed task nobody moves; its dock stays busy (the spillover is already in the scheduler)
  EARLY      a current appointment that still works and the truck is at least 15 minutes ahead of its slot (after the gate-to-dock time): keeps it, nothing changes
  LATE       a current appointment that no longer works (the truck cannot make it, the dock is broken, the load does not fit): needs a new slot
The LATE trucks are placed one after another, each into the EARLIEST slot the scheduler finds that no earlier truck in this plan took. The ORDER is the only thing that differs:
  first come first served  the truck whose request was booked first goes first
  score                    the highest deterministic score (solver.py) goes first; ties: booked first, then shipment id
Simple dispatch rule first, no CP-SAT: an optimiser is only worth adding when it beats this rule by a margin we can explain."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

import scheduler as sc
import solver

EARLY_MARGIN = timedelta(minutes=15)


def classify(conn: sqlite3.Connection, facility_id: str, now: datetime) -> dict:
    rows = conn.execute("SELECT a.appointment_id, a.shipment_id, a.slot_id, a.appointment_status, a.booked_at, s.slot_start_ts FROM appointments a "
                        "JOIN shipments x ON x.shipment_id=a.shipment_id JOIN appointment_slots s ON s.slot_id=a.slot_id "
                        "WHERE x.destination_facility_id=? AND a.is_current=1 AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') "
                        "AND x.current_status NOT IN ('COMPLETED','CANCELLED') ORDER BY a.appointment_id", (facility_id,)).fetchall()
    out = {"unloading": [], "early": [], "late": [], "tight": []}
    for r in rows:
        if r["appointment_status"] == "IN_PROGRESS":
            span = conn.execute("SELECT s.slot_start_ts, x.expected_unload_min FROM appointment_slots s JOIN shipments x ON x.shipment_id=? WHERE s.slot_id=?", (r["shipment_id"], r["slot_id"])).fetchone()
            out["unloading"].append({**dict(r), "busy_until": sc._dt(span["slot_start_ts"]) + timedelta(minutes=span["expected_unload_min"])})
            continue
        f = sc.check_feasibility(conn, r["shipment_id"], r["slot_id"], now, ignore_appointment_id=r["appointment_id"])
        eta = sc.effective_eta(conn, r["shipment_id"])[0]
        if f.ok and sc._dt(r["slot_start_ts"]) - eta >= EARLY_MARGIN:
            out["early"].append({**dict(r), "eta": eta})
        elif not f.ok:
            out["late"].append({**dict(r), "why": f.reason})
        else:
            out["tight"].append(dict(r))       # on time but with less than the early margin: kept as it is, not part of the plan
    return out


def plan(conn: sqlite3.Connection, facility_id: str, now: datetime, order: str) -> dict:
    if order not in ("fcfs", "score"):
        raise ValueError("order must be 'fcfs' or 'score'")
    groups = classify(conn, facility_id, now)
    late = groups["late"]
    scores = {t["shipment_id"]: solver.score(conn, t["shipment_id"], now).total for t in late}
    key = (lambda t: (t["booked_at"], t["shipment_id"])) if order == "fcfs" else (lambda t: (-scores[t["shipment_id"]], t["booked_at"], t["shipment_id"]))
    taken: set[str] = set()
    assigned = []
    for t in sorted(late, key=key):
        res = sc.list_options(conn, t["shipment_id"], now, limit=1, exclude_slots=frozenset(taken))
        if res.options:
            o = res.options[0]
            taken |= set(o.slot_ids)
            wait = int((o.start - res.eta).total_seconds() // 60) if res.eta else None
            assigned.append({"shipment_id": t["shipment_id"], "score": scores[t["shipment_id"]], "why": t["why"], "dock": o.dock_code, "start": o.start, "end": o.end,
                             "slot_ids": tuple(o.slot_ids), "wait_min": wait})
        else:
            assigned.append({"shipment_id": t["shipment_id"], "score": scores[t["shipment_id"]], "why": t["why"], "dock": None, "start": None, "end": None, "slot_ids": (), "wait_min": None})
    placed = [a for a in assigned if a["dock"]]
    top = [a for a in placed if a["score"] >= 200]
    summary = {"late_trucks": len(late), "placed": len(placed), "unplaced": len(assigned) - len(placed),
               "avg_wait_min": round(sum(a["wait_min"] for a in placed) / len(placed), 1) if placed else None,
               "avg_wait_high_priority_min": round(sum(a["wait_min"] for a in top) / len(top), 1) if top else None,
               "high_priority_trucks": len(top), "needing_a_human": len(assigned) - len(placed)}
    return {"order": order, "assigned": assigned, "summary": summary, "unloading": groups["unloading"], "early": groups["early"], "tight": groups["tight"]}
