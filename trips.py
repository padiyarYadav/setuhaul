"""A TRIP is a shipment that is under way (config.active_trip_statuses). A driver with no trip in progress has nothing for this assistant to do and is
turned away at login. One conversation per (session, trip). All reads are scoped by the verified driver id."""
from __future__ import annotations

import re
import sqlite3

import config

_SHP = re.compile(r"\bSHP\d{3,6}\b", re.I)


def active_trip_ids(conn: sqlite3.Connection, driver_id: str) -> list[str]:
    st = config.active_trip_statuses()
    return [r[0] for r in conn.execute(f"SELECT shipment_id FROM shipments WHERE driver_id=? AND current_status IN ({','.join('?' * len(st))}) ORDER BY shipment_id",
                                       (driver_id, *st))]


def has_trip_in_progress(conn: sqlite3.Connection, driver_id: str) -> bool:
    return bool(active_trip_ids(conn, driver_id))


def trip_for_message(conn: sqlite3.Connection, driver_id: str, text: str) -> str | None:
    """The trip this message is about, decided by code: a shipment id the driver wrote that is one of THEIR trips, else their only trip, else None
    (the conversation then continues the session's latest one, or the assistant asks which shipment)."""
    trips = active_trip_ids(conn, driver_id)
    named = [m.upper() for m in _SHP.findall(text or "")]
    for n in named:
        if n in trips:
            return n
    return trips[0] if len(trips) == 1 else None
