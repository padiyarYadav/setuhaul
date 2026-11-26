"""Warehouse and operations console logic (no HTTP here): list and answer slot requests, list and resolve hand-offs, and tell the driver.
SECURITY: nothing in this module checks identity; the API layer checks the ROLE (warehouse or ops) before calling any function here."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime

import capacity as cap
import chat_store
import db
import redact
import scheduler as sc
import tools

SEVERITY_ORDER = "CASE e.severity_code WHEN 'CRITICAL' THEN 0 WHEN 'HIGH' THEN 1 WHEN 'MEDIUM' THEN 2 ELSE 3 END"
PLAIN = {**tools.REASON_TEXT, cap.PENDING_EXPIRED: "the request waited too long for an answer", cap.SLOT_PASSED: "that slot is already over",
         cap.IN_PROGRESS_BLOCK: "the truck is already being unloaded", cap.NOT_PENDING: "the request is no longer pending", sc.SLOT_TAKEN: "the slot is no longer free"}


def _hm(ts: str) -> str:
    return sc._dt(ts).strftime("%H:%M")


def _slot_text(conn, slot_id: str) -> str:
    r = conn.execute("SELECT d.dock_code, s.slot_start_ts, s.slot_end_ts FROM appointment_slots s JOIN docks d ON d.dock_id=s.dock_id WHERE s.slot_id=?", (slot_id,)).fetchone()
    return f"Dock {r['dock_code']}, {_hm(r['slot_start_ts'])} to {_hm(r['slot_end_ts'])}" if r else "the requested slot"


def _driver_of(conn, shipment_id: str) -> str | None:
    r = conn.execute("SELECT driver_id FROM shipments WHERE shipment_id=?", (shipment_id,)).fetchone()
    return r["driver_id"] if r else None


# ---- warehouse -----------------------------------------------------------------------------------------------------------------
def list_requests(conn: sqlite3.Connection, now: datetime) -> list[dict]:
    """Requests waiting for the warehouse, oldest first, with their expiry and whether they have already lapsed (the seed has two stale ones)."""
    out = []
    for r in conn.execute(
        "SELECT a.appointment_id, a.shipment_id, a.slot_id, a.booked_at, a.replaced_appointment_id, s.priority_code, s.temperature_control_required AS reefer "
        "FROM appointments a JOIN shipments s ON s.shipment_id=a.shipment_id WHERE a.appointment_status='PENDING_CONFIRMATION' ORDER BY a.booked_at"):
        booked = sc._dt(r["booked_at"])
        expires = booked + cap.pending_ttl()
        out.append({"appointment_id": r["appointment_id"], "shipment_id": r["shipment_id"], "slot": _slot_text(conn, r["slot_id"]),
                    "priority": r["priority_code"], "perishable": bool(r["reefer"]), "requested_at": booked.isoformat(), "expires_at": expires.isoformat(),
                    "lapsed": expires <= now, "replaces_existing": bool(r["replaced_appointment_id"]),
                    "tentative_times": [f"{t['n']}. Dock {t['dock']} {str(t['start'])[11:16]}-{str(t['end'])[11:16]}" for t in _tentative(conn, r["appointment_id"])],
                    "system_proposal": (lambda m: m["subject"] if m else None)(conn.execute("SELECT subject FROM operational_messages WHERE appointment_id=? AND subject LIKE 'PROPOSED CHANGE%' "
                                                                                           "ORDER BY rowid DESC LIMIT 1", (r["appointment_id"],)).fetchone())})
    return out


def confirm_request(conn, appointment_id: str, now: datetime, ref: str | None = None, alt_slot_id: str | None = None) -> dict:
    a = conn.execute("SELECT shipment_id, slot_id FROM appointments WHERE appointment_id=?", (appointment_id,)).fetchone()
    res = cap.warehouse_confirm(conn, appointment_id, now, ref, alt_slot_id=alt_slot_id)
    if a:
        drv = _driver_of(conn, a["shipment_id"])
        if drv and res.ok and not res.replayed:
            now_slot = conn.execute("SELECT slot_id FROM appointments WHERE appointment_id=?", (appointment_id,)).fetchone()["slot_id"]   # may be another tentative time
            chat_store.notify(conn, drv, f"The warehouse has CONFIRMED your slot: {_slot_text(conn, now_slot)}.", now, "WAREHOUSE")
        elif drv and not res.ok and res.reason not in (cap.NOT_FOUND, cap.NOT_PENDING):
            chat_store.notify(conn, drv, f"The warehouse could not confirm your request for {_slot_text(conn, a['slot_id'])}: "
                                         f"{PLAIN.get(res.reason, 'it is no longer possible')}. Ask me for new options.", now, "WAREHOUSE")
    return {"ok": res.ok, "status": res.status, "reason": res.reason, "replayed": res.replayed}


def _tentative(conn, appointment_id: str) -> list[dict]:
    m = conn.execute("SELECT message_body FROM operational_messages WHERE appointment_id=? AND channel='EMAIL' AND subject LIKE 'Slot request%' ORDER BY rowid DESC LIMIT 1", (appointment_id,)).fetchone()
    try:
        return json.loads(m["message_body"]).get("tentative_times", []) if m else []
    except (ValueError, AttributeError):
        return []


def email_reply(conn, appointment_id: str, choice: int | None, now: datetime) -> dict:
    """The third-party facility's answer to the request email, DUMMY and not event-driven (someone calls this: the endpoint, or scripts/email_reply.py).
    choice 1..n = accept that tentative time; None = decline. Anything else is refused. Unknown, expired and already-answered requests are handled by capacity."""
    times = _tentative(conn, appointment_id)
    if choice is None:
        return reject_request(conn, appointment_id, now, "the facility declined the proposed times")
    if not isinstance(choice, int) or isinstance(choice, bool) or not 1 <= choice <= max(len(times), 1):
        return {"ok": False, "status": "", "reason": "BAD_CHOICE", "replayed": False}
    slot = (times[choice - 1].get("slot_id") if times else None) if choice > 1 else None
    if choice > 1 and not slot:
        return {"ok": False, "status": "", "reason": "BAD_CHOICE", "replayed": False}      # a malformed or hand-edited email body never raises
    return confirm_request(conn, appointment_id, now, f"EMAIL-REPLY-{choice}", alt_slot_id=slot)


def reject_request(conn, appointment_id: str, now: datetime, reason: str = "") -> dict:
    reason = tools._clean(reason)[:120]                                      # free text from an operator: cleaned before it is stored or shown to the model
    a = conn.execute("SELECT shipment_id, slot_id FROM appointments WHERE appointment_id=?", (appointment_id,)).fetchone()
    res = cap.warehouse_reject(conn, appointment_id, now, reason)
    if a and res.ok and not res.replayed:
        drv = _driver_of(conn, a["shipment_id"])
        why = " ".join(reason.split())[:120]
        if drv:
            chat_store.notify(conn, drv, f"The warehouse could not accept your request for {_slot_text(conn, a['slot_id'])}"
                                         + (f" ({why})" if why else "") + ". Ask me for new options.", now, "WAREHOUSE")
    return {"ok": res.ok, "status": res.status, "reason": res.reason, "replayed": res.replayed}


# ---- operations ----------------------------------------------------------------------------------------------------------------
def _reason(description: str) -> str:
    m = re.match(r"\[([A-Z_]+)\]", description or "")
    return m.group(1) if m else "OTHER"


def list_handoffs(conn, limit: int = 50) -> list[dict]:
    rows = conn.execute(
        f"SELECT e.exception_id, e.driver_id, e.shipment_id, e.severity_code, e.reported_at, e.description, d.phone FROM driver_exceptions e "
        f"LEFT JOIN drivers d ON d.driver_id=e.driver_id WHERE e.exception_status='ESCALATED' ORDER BY {SEVERITY_ORDER}, e.rowid DESC LIMIT ?", (limit,)).fetchall()
    return [{"handoff_id": r["exception_id"], "severity": r["severity_code"], "reason": _reason(r["description"]), "driver_id": r["driver_id"],
             "driver_phone": redact.mask_phone(r["phone"]), "shipment_id": r["shipment_id"], "reported_at": r["reported_at"], "summary": r["description"]} for r in rows]


def handoff_detail(conn, exception_id: str) -> dict | None:
    head = next((h for h in list_handoffs(conn, 500) if h["handoff_id"] == exception_id), None)
    if head is None:
        return None
    record = None
    for m in conn.execute("SELECT message_body FROM operational_messages WHERE subject LIKE 'ESCALATION%' ORDER BY rowid DESC"):
        try:
            body = json.loads(m["message_body"])
        except ValueError:
            continue
        if body.get("handoff_id") == exception_id:
            record = body
            break
    return {**head, "record": record}


def resolve_handoff(conn, exception_id: str, now: datetime, note: str, operator: str) -> dict:
    """Operations takes over and closes a hand-off; the driver is told, in the SAME transaction (a crash cannot leave the case closed and the driver
    unaware, and two concurrent resolves notify once). Idempotent."""
    clean = tools._clean(note)
    with db.immediate(conn):
        e = conn.execute("SELECT exception_status, driver_id, thread_id FROM driver_exceptions WHERE exception_id=?", (exception_id,)).fetchone()
        if e is None:
            return {"ok": False, "reason": "NOT_FOUND"}
        if e["exception_status"] == "RESOLVED":
            return {"ok": True, "replayed": True}
        if e["exception_status"] != "ESCALATED":
            return {"ok": False, "reason": "NOT_ESCALATED"}
        cur = conn.execute("UPDATE driver_exceptions SET exception_status='RESOLVED' WHERE exception_id=? AND exception_status='ESCALATED'", (exception_id,))
        if cur.rowcount != 1:
            return {"ok": True, "replayed": True}
        conn.execute("UPDATE chat_threads SET thread_status='RESOLVED', closed_at=? WHERE thread_id=?", (db.iso(now), e["thread_id"]))
        chat_store.system_log(conn, e["thread_id"], "handoff_resolved", {"handoff_id": exception_id, "operator": operator, "note": clean}, now)
        thread = chat_store._open_thread_tx(conn, e["driver_id"], now)       # the closed thread is no longer live: the notice goes to a fresh one
        chat_store.add_message(conn, thread, "OPERATIONS", chat_store.clean_notice(f"Operations: {clean}"), now, sender_ref="operations", intent="NOTICE")
    return {"ok": True, "replayed": False}
