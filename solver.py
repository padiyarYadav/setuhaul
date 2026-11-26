"""Deterministic priority score (class guidance item 7). SIMPLE ON PURPOSE and NOT TUNED: fixed weights, no learning, no model, the same inputs always give the same score.

  score = urgency + cargo + lost appointment + vehicle's next shipment
    urgency          CRITICAL 300, HIGH 200, NORMAL 100, LOW 0 (the shipment's priority code; a perishable load counts as at least HIGH)
    cargo            +15 for a perishable (temperature-controlled) load
    lost appointment +20 when the truck's current appointment is no longer feasible: it loses something it already had
    vehicle next     +10 when the same vehicle has another active shipment still to depart (the 'I also have another pickup tonight' case): a delay here delays that one too

What the score does: ORDER who is offered a contended slot first (priority.py). It never decides a booking: the atomic database transaction still commits, first writer wins, and
no score beats it. It is used only for requests CONTENDING for the same slot within the batch window (config SETUHAUL_BATCH_WINDOW_MIN, default 5 minutes); a request outside
the window, or for a slot nobody else wants, is first come first served as before. Ties: the longer-waiting truck first, then the shipment id.

ASSUMPTIONS (to say out loud): the weights are demonstration defaults agreed by nobody; 5 operations coordinators per shift are ALWAYS available (the score does not model coordinator
capacity: a hand-off is assumed to be picked up inside the shift); one vehicle can carry only one load at a time; we do not know a truck's next shipment's real deadline, only that it exists."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

import scheduler as sc

URGENCY = {"CRITICAL": 300, "HIGH": 200, "NORMAL": 100, "LOW": 0}
PERISHABLE_FLOOR = URGENCY["HIGH"]
CARGO_PERISHABLE = 15
LOST_APPOINTMENT = 20
VEHICLE_NEXT = 10


@dataclass(frozen=True)
class Score:
    total: int
    urgency: int
    cargo: int
    lost: int
    vehicle_next: int

    def explain(self) -> str:
        return f"{self.total} = urgency {self.urgency} + cargo {self.cargo} + lost appointment {self.lost} + vehicle next shipment {self.vehicle_next}"


def vehicle_has_next_shipment(conn: sqlite3.Connection, shipment_id: str) -> bool:
    """Another shipment of the SAME vehicle that has not departed yet (it needs this truck back on time). Only ASSIGNED or WAITING loads count (the supplied data has no PLANNED status).
    The planned_departure comparison is a text comparison: it is correct only while every timestamp uses the same +05:30 ISO format, as in the supplied data."""
    r = conn.execute("SELECT 1 FROM shipments me JOIN shipments o ON o.vehicle_id=me.vehicle_id AND o.shipment_id<>me.shipment_id "
                     "WHERE me.shipment_id=? AND o.current_status IN ('ASSIGNED','WAITING') AND o.actual_departure_ts IS NULL AND o.planned_departure_ts > me.planned_departure_ts LIMIT 1",
                     (shipment_id,)).fetchone()
    return r is not None


def score(conn: sqlite3.Connection, shipment_id: str, now: datetime) -> Score:
    sh = conn.execute("SELECT * FROM shipments WHERE shipment_id=?", (shipment_id,)).fetchone()
    if sh is None:
        raise ValueError(f"unknown shipment {shipment_id}")
    urgency = URGENCY[sh["priority_code"]]
    perishable = bool(sh["temperature_control_required"])
    if perishable:
        urgency = max(urgency, PERISHABLE_FLOOR)
    appt = conn.execute("SELECT appointment_id, slot_id FROM appointments WHERE shipment_id=? AND is_current=1 AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED')", (shipment_id,)).fetchone()
    lost = 0
    if appt and not sc.check_feasibility(conn, shipment_id, appt["slot_id"], now, ignore_appointment_id=appt["appointment_id"]).ok:
        lost = LOST_APPOINTMENT
    cargo = CARGO_PERISHABLE if perishable else 0
    nxt = VEHICLE_NEXT if vehicle_has_next_shipment(conn, shipment_id) else 0
    return Score(urgency + cargo + lost + nxt, urgency, cargo, lost, nxt)
