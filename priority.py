"""Priority policy (decision 7): OFFER-TIME ordering only. The database transaction stays the only arbiter of who gets a slot.

Rank of a waiting truck, compared as a tuple (higher wins):
  1. effective priority: CRITICAL 3, HIGH 2, NORMAL 1, LOW 0; a perishable (temperature-controlled) load counts as at least HIGH
  2. its current appointment is broken: the truck loses something it already had (1) or not (0)
  Equal rank: first come, first served, decided by the database transaction as before. No rank beats the transaction.

What the policy does: when a driver asks for options, the single earliest slot that a STRICTLY higher-ranked truck at the same facility is waiting for
is left out of their list, so that truck is offered it first. Nothing is reserved or held for anyone. What it never does:
  - it never starves: if leaving the protected slots out would leave a driver with NO option, they are shown the protected ones after all
    (the policy reorders who is offered what first; it does not take capacity away)
  - it never protects forever: a truck is 'waiting' only while its driver is actively messaging (no gap longer than WINDOW) and has been for at most
    MAX_PROTECTION in one stretch (a pause longer than WINDOW resets it), and it has no live hold or request yet. A truck that just chats cannot keep a slot hidden
  - it never decides a booking, never changes a hold, never touches a held or booked slot
ASSUMPTIONS to confirm with the client: perishable counts as HIGH; the window is 15 minutes; one stretch protects for at most 30 minutes; at most the 5 highest-ranked
waiting trucks protect a slot each. Note: up to 5 slots can be left out of a lower-ranked driver's list, and that driver is told so in plain words."""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta

import db
import scheduler as sc

PRIO = {"LOW": 0, "NORMAL": 1, "HIGH": 2, "CRITICAL": 3}
WINDOW = timedelta(minutes=15)
MAX_PROTECTION = timedelta(minutes=30)
MAX_PROTECTORS = 5
MAX_CANDIDATES = 20
CLOSED = ("RESOLVED", "CANCELLED", "DUPLICATE", "ESCALATED")
log = logging.getLogger("setuhaul.priority")


def effective_priority(sh) -> int:
    base = PRIO[sh["priority_code"]]
    return max(base, PRIO["HIGH"]) if sh["temperature_control_required"] else base


def rank(conn: sqlite3.Connection, shipment_id: str, now: datetime) -> tuple[int, int]:
    sh = conn.execute("SELECT * FROM shipments WHERE shipment_id=?", (shipment_id,)).fetchone()
    appt = conn.execute("SELECT appointment_id, slot_id FROM appointments WHERE shipment_id=? AND is_current=1 AND appointment_status IN "
                        "('PENDING_CONFIRMATION','CONFIRMED')", (shipment_id,)).fetchone()
    lost = 0
    if appt:
        lost = 0 if sc.check_feasibility(conn, shipment_id, appt["slot_id"], now, ignore_appointment_id=appt["appointment_id"]).ok else 1
    return effective_priority(sh), lost


def active_stretch_start(conn: sqlite3.Connection, driver_id: str, now: datetime) -> datetime | None:
    """Start of the driver's current stretch of continuous messaging (no gap longer than WINDOW), or None if they are not actively writing.
    Future timestamps never count. Bounded: the caller refuses a stretch older than MAX_PROTECTION."""
    rows = conn.execute("SELECT m.message_ts FROM chat_messages m JOIN chat_threads t ON t.thread_id=m.thread_id "
                        "WHERE t.driver_id=? AND m.sender_type='DRIVER' ORDER BY m.message_ts DESC LIMIT 200", (driver_id,)).fetchall()
    times = [sc._dt(r[0]) for r in rows]
    times = [t for t in times if t <= now]
    if not times or now - times[0] > WINDOW:
        return None
    start = times[0]
    for t in times[1:]:
        if start - t > WINDOW:
            break
        start = t
    return start


def waiting_competitors(conn: sqlite3.Connection, shipment_id: str, now: datetime) -> list[dict]:
    """Other trucks at the same facility that are actively waiting for a slot: their NEWEST open exception is OPEN or has had options shown
    (with a recorded ETA), their driver has been messaging continuously for at most MAX_PROTECTION, and they have neither a live hold nor a
    request already with the warehouse. Oldest stretch first (first come, first served among equals)."""
    me = conn.execute("SELECT driver_id, destination_facility_id FROM shipments WHERE shipment_id=?", (shipment_id,)).fetchone()
    ships = conn.execute(
        "SELECT DISTINCT e.shipment_id, e.driver_id FROM driver_exceptions e JOIN shipments s ON s.shipment_id=e.shipment_id "
        "WHERE e.shipment_id IS NOT NULL AND e.shipment_id<>? AND e.driver_id<>? AND s.destination_facility_id=? "
        f"AND s.current_status NOT IN ('COMPLETED','CANCELLED','IN_DOCK') AND e.exception_status NOT IN ({','.join('?' * len(CLOSED))}) "
        "ORDER BY e.shipment_id LIMIT ?", (shipment_id, me["driver_id"], me["destination_facility_id"], *CLOSED, MAX_CANDIDATES)).fetchall()
    out = []
    for c in ships:
        try:
            e = conn.execute(f"SELECT exception_status, latest_acceptable_ts FROM driver_exceptions WHERE driver_id=? AND shipment_id=? AND exception_status "
                             f"NOT IN ({','.join('?' * len(CLOSED))}) ORDER BY reported_at DESC, rowid DESC LIMIT 1", (c["driver_id"], c["shipment_id"], *CLOSED)).fetchone()
            if e is None or e["exception_status"] not in ("OPEN", "SLOT_OPTIONS_SHARED"):
                continue
            start = active_stretch_start(conn, c["driver_id"], now)
            if start is None or now - start > MAX_PROTECTION:
                continue
            if conn.execute("SELECT 1 FROM slot_holds WHERE shipment_id=? AND hold_status='HELD' AND hold_expires_at>?", (c["shipment_id"], db.iso(now))).fetchone():
                continue
            if conn.execute("SELECT 1 FROM appointments WHERE shipment_id=? AND appointment_status='PENDING_CONFIRMATION'", (c["shipment_id"],)).fetchone():
                continue
            out.append({"shipment_id": c["shipment_id"], "driver_id": c["driver_id"], "latest_acceptable_ts": e["latest_acceptable_ts"], "since": start})
        except Exception as exc:  # noqa: BLE001 - one bad row must never break another driver's offers
            log.error("skipping a competitor: %s", type(exc).__name__)
    out.sort(key=lambda c: c["since"])
    return out


def protected_slots(conn: sqlite3.Connection, shipment_id: str, now: datetime) -> tuple[frozenset[str], int]:
    """(slot ids to leave out of THIS truck's offers, number of higher-ranked trucks protecting one). Never raises: on any failure
    nobody is protected and the driver simply sees every feasible slot (the policy can only reorder, never block)."""
    try:
        mine = rank(conn, shipment_id, now)
        higher = []
        for c in waiting_competitors(conn, shipment_id, now):
            try:
                r = rank(conn, c["shipment_id"], now)
            except Exception as exc:  # noqa: BLE001
                log.error("skipping a competitor's rank: %s", type(exc).__name__)
                continue
            if r > mine:
                higher.append((r, c))
        higher.sort(key=lambda x: (-x[0][0], -x[0][1], x[1]["since"]))
        protected: set[str] = set()
        n = 0
        for _, c in higher[:MAX_PROTECTORS]:
            try:
                lf = sc._dt(c["latest_acceptable_ts"]) if c["latest_acceptable_ts"] else None
                top = sc.list_options(conn, c["shipment_id"], now, latest_finish=lf, limit=1)
            except Exception as exc:  # noqa: BLE001
                log.error("skipping a competitor's scan: %s", type(exc).__name__)
                continue
            if top.options:
                protected |= set(top.options[0].slot_ids)
                n += 1
        return frozenset(protected), n
    except Exception as exc:  # noqa: BLE001
        log.error("priority policy skipped: %s", type(exc).__name__)
        return frozenset(), 0
