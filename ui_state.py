"""Structured facts for the screen, read from the database after each chat turn. The driver's screen draws its option cards, hold strip and countdown
from THIS, never from the model's wording: a model that writes 'confirmed' cannot make the screen say so. Identity is the verified driver id."""
from __future__ import annotations

import sqlite3
from datetime import datetime

import capacity as cap
import chat_store
import db
import scheduler as sc


def _hm(ts: str) -> str:
    return sc._dt(ts).strftime("%H:%M")


def _focus(conn: sqlite3.Connection, driver_id: str, thread_id: str) -> str | None:
    ships = [r["shipment_id"] for r in conn.execute("SELECT shipment_id FROM shipments WHERE driver_id=? AND current_status NOT IN ('COMPLETED','CANCELLED') "
                                                    "ORDER BY shipment_id", (driver_id,))]
    th = conn.execute("SELECT shipment_id FROM chat_threads WHERE thread_id=? AND driver_id=?", (thread_id, driver_id)).fetchone()
    if th and th["shipment_id"] in ships:
        return th["shipment_id"]
    if len(ships) == 1:
        return ships[0]
    last = chat_store.system_entries(conn, thread_id, "options_shown")
    return last[-1].get("shipment") if last and last[-1].get("shipment") in ships else None   # two shipments: the one the latest options were for


def options_count(conn: sqlite3.Connection, thread_id: str) -> int:
    return len(chat_store.system_entries(conn, thread_id, "options_shown"))


def structured(conn: sqlite3.Connection, driver_id: str, thread_id: str, now: datetime, options_before: int) -> dict:
    """{'options': [...], 'hold': {...} | None}. Options are returned only when this turn showed a new list and nothing is held yet."""
    out: dict = {"options": [], "hold": None}
    focus = _focus(conn, driver_id, thread_id)
    if focus is None:
        return out
    hold = conn.execute("SELECT h.hold_expires_at, d.dock_code, s.slot_start_ts, s.slot_end_ts FROM slot_holds h JOIN appointment_slots s ON s.slot_id=h.slot_id "
                        "JOIN docks d ON d.dock_id=s.dock_id WHERE h.driver_id=? AND h.shipment_id=? AND h.hold_status='HELD' AND h.hold_expires_at>?",
                        (driver_id, focus, db.iso(now))).fetchone()
    if hold:   # a live hold: no new cards, the strip is the next step
        out["hold"] = {"state": "HELD", "shipment_id": focus, "dock": hold["dock_code"], "start": _hm(hold["slot_start_ts"]), "end": _hm(hold["slot_end_ts"]),
                       "expires_at": hold["hold_expires_at"],
                       "seconds_left": max(0, int((sc._dt(hold["hold_expires_at"]) - now).total_seconds()))}   # server clock: the browser clock may differ (demo clock)
        return out
    appt = conn.execute("SELECT a.appointment_status, a.booked_at, d.dock_code, s.slot_start_ts, s.slot_end_ts FROM appointments a JOIN appointment_slots s ON s.slot_id=a.slot_id "
                        "JOIN docks d ON d.dock_id=s.dock_id JOIN shipments x ON x.shipment_id=a.shipment_id WHERE a.shipment_id=? AND x.driver_id=? "
                        "AND a.appointment_id LIKE 'APT-HLD-%' AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED') AND s.slot_end_ts > ? "
                        "ORDER BY a.rowid DESC LIMIT 1",     # hold-created appointments only; a confirmed slot that has ended no longer shows
                        (focus, driver_id, db.iso(now))).fetchone()
    if appt:
        state = "REQUESTED" if appt["appointment_status"] == "PENDING_CONFIRMATION" else "CONFIRMED"
        exp = (sc._dt(appt["booked_at"]) + cap.PENDING_TTL).isoformat() if state == "REQUESTED" else None
        out["hold"] = {"state": state, "shipment_id": focus, "dock": appt["dock_code"], "start": _hm(appt["slot_start_ts"]), "end": _hm(appt["slot_end_ts"]), "expires_at": exp,
                       "seconds_left": max(0, int((sc._dt(exp) - now).total_seconds())) if exp else None}
    entries = [e for e in chat_store.system_entries(conn, thread_id, "options_shown")]
    if len(entries) > options_before and entries[-1].get("shipment") == focus:
        for i, ref in enumerate(entries[-1].get("options") or [], 1):
            v = conn.execute("SELECT d.dock_code, s.slot_start_ts, s.slot_end_ts FROM appointment_slots s JOIN docks d ON d.dock_id=s.dock_id WHERE s.slot_id=?", (ref,)).fetchone()
            if v:   # the slot id itself is never sent: the screen only sends 'Option N' back
                out["options"].append({"number": i, "dock": v["dock_code"], "start": _hm(v["slot_start_ts"]), "end": _hm(v["slot_end_ts"])})
    return out
