"""Bad-data reconciliation (class guidance item 6). Three deterministic rules, no model, every action recorded and idempotent. The supplied database FILE is never
touched: these run on the work copy.

 a) A pending request the warehouse did not answer within the 30-minute rule is RELEASED (cancelled, reason PENDING_EXPIRED), including the supplied one that
    still held a slot (APT1013A). The slot is free again for the next waiting request, and the driver is told.
 b) A live pending request on a dock that can NEVER take the load (weight limit, wrong type, blocked, broken) is REJECTED by the system with a reason code.
    The code then looks for a compatible slot (the driver is offered it; 'option 1' works) and, when there is none, hands the case to a human with the full
    hand-off record (APT1014A: CRITICAL, 21,000 kg on a 20,000 kg dock).
 c) A CONFIRMED appointment on a dock that cannot take it is FLAGGED and NEVER changed by the system (APT1005). A compatible replacement is PROPOSED as a pending
    replacement request that the warehouse must approve; until it does, the confirmed booking stays exactly as it is. No replacement: hand-off to operations.
Time-based reasons (arrival after the slot start, finish after the deadline) are not 'bad data': the driver can still re-slot, so they are left alone."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime, timedelta

import logging

import capacity as cap
import chat_store
import config
import db
import scheduler as sc
import tools

STRUCTURAL = frozenset({sc.WRONG_FACILITY, sc.SLOT_BLOCKED, sc.DOCK_UNAVAILABLE, sc.DOCK_TYPE_MISMATCH, sc.DOCK_WEIGHT_LIMIT, sc.DOCK_EVENT})
log = logging.getLogger("setuhaul.reconcile")
MAX_SCAN = 200                                  # a bound on how many appointments one sweep looks at
PROPOSAL_COOLDOWN = timedelta(hours=2)          # a proposal that lapsed unanswered is not repeated every 30 minutes
MIN_INTERVAL_S = 20.0
_last: dict[str, float] = {}
_lock = threading.Lock()


def _slot_text(conn, slot_id: str) -> str:
    r = conn.execute("SELECT d.dock_code, s.slot_start_ts, s.slot_end_ts FROM appointment_slots s JOIN docks d ON d.dock_id=s.dock_id WHERE s.slot_id=?", (slot_id,)).fetchone()
    return f"Dock {r['dock_code']}, {sc._dt(r['slot_start_ts']).strftime('%H:%M')} to {sc._dt(r['slot_end_ts']).strftime('%H:%M')}" if r else "the requested slot"


def _ctx(conn: sqlite3.Connection, ship: str, now: datetime, tag: str) -> tools.ToolContext:
    drv = conn.execute("SELECT driver_id FROM shipments WHERE shipment_id=?", (ship,)).fetchone()[0]
    live = conn.execute(f"SELECT thread_id FROM chat_threads WHERE driver_id=? AND thread_status IN ({','.join('?' * len(chat_store.LIVE))}) "
                        "ORDER BY (shipment_id IS ?) DESC, opened_at DESC, rowid DESC LIMIT 1",
                        (drv, *chat_store.LIVE, ship)).fetchone()      # this trip's thread first, else the newest: where the driver is talking, so 'option 1' resolves there
    tid = live["thread_id"] if live else chat_store.open_thread(conn, drv, now)
    return tools.ToolContext(conn=conn, driver_id=drv, now=now, thread_id=tid, message_id=f"reconcile-{tag}", turn_key=f"reconcile-{tag}", user_text="")


def _structural(conn, appt) -> sc.Feasibility | None:
    f = sc.check_feasibility(conn, appt["shipment_id"], appt["slot_id"], appt["_now"], ignore_appointment_id=appt["appointment_id"], check_arrival=False)
    return f if (not f.ok and f.reason in STRUCTURAL) else None


def _with_now(rows, now):
    return [{**dict(r), "_now": now} for r in rows]


# ---- a) release lapsed pending requests ---------------------------------------------------------------------------------------------
def release_lapsed(conn: sqlite3.Connection, now: datetime, force: bool = False) -> list[dict]:
    """force=True (the ops button, the script) always includes the supplied rows; the per-turn sweep follows SETUHAUL_RECONCILE."""
    out = []
    stale = conn.execute("SELECT 1 FROM appointments WHERE appointment_status='PENDING_CONFIRMATION' AND booked_at IS NOT NULL AND booked_at < ?", (db.iso(now - timedelta(days=1)),)).fetchone()
    if stale and (force or config.reconcile_enabled()):
        log.warning("pending requests older than a day are being released: is the clock far past the data? (set SETUHAUL_DEMO_START for a demo on the supplied snapshot)")
    for appt_id, ship_id in cap.expire_pending(conn, now, include_seeded=force or config.reconcile_enabled()):   # off: only hold-made requests, as before
        drv = conn.execute("SELECT driver_id FROM shipments WHERE shipment_id=?", (ship_id,)).fetchone()
        replaces = conn.execute("SELECT replaced_appointment_id FROM appointments WHERE appointment_id=?", (appt_id,)).fetchone()[0]
        slot = conn.execute("SELECT d.dock_code, s.slot_start_ts FROM appointments a JOIN appointment_slots s ON s.slot_id=a.slot_id JOIN docks d ON d.dock_id=s.dock_id "
                            "WHERE a.appointment_id=?", (appt_id,)).fetchone()
        if drv and slot:
            text = (f"The change to Dock {slot['dock_code']} at {slot['slot_start_ts'][11:16]} was not approved by the warehouse in time and has lapsed. Your current booking is unchanged."
                    if replaces else f"Your request for Dock {slot['dock_code']} at {slot['slot_start_ts'][11:16]} was not confirmed by the "
                                     "warehouse in time and has lapsed. Ask for new options if you still need a slot.")
            chat_store.notify(conn, drv["driver_id"], text, now, "SYSTEM")
        out.append({"rule": "a_release_lapsed", "appointment_id": appt_id, "shipment_id": ship_id, "action": "RELEASED", "reason": "PENDING_EXPIRED"})
    return out


# ---- b) reject a pending request that can never work on its dock ---------------------------------------------------------------------
def reject_unusable_pending(conn: sqlite3.Connection, now: datetime) -> list[dict]:
    out = []
    rows = conn.execute("SELECT a.appointment_id, a.shipment_id, a.slot_id, a.booked_at FROM appointments a JOIN shipments s ON s.shipment_id=a.shipment_id "
                        "WHERE a.appointment_status='PENDING_CONFIRMATION' ORDER BY CASE s.priority_code WHEN 'CRITICAL' THEN 0 WHEN 'HIGH' THEN 1 WHEN 'NORMAL' THEN 2 ELSE 3 END, a.booked_at").fetchall()
    for a in _with_now(rows, now):
        if sc._dt(a["booked_at"]) + cap.pending_ttl() <= now:
            continue                                   # lapsed: rule (a) releases it
        f = _structural(conn, a)
        if f is None:
            continue
        slot = _slot_text(conn, a["slot_id"])
        eta = sc.effective_eta(conn, a["shipment_id"])[0]
        start = conn.execute("SELECT slot_start_ts FROM appointment_slots WHERE slot_id=?", (a["slot_id"],)).fetchone()[0]
        ctx = _ctx(conn, a["shipment_id"], now, a["appointment_id"])
        # order matters for a crash: the offer or the hand-off first (both idempotent), the rejection next, the notice last. A crash can lose a notice, never leave a rejected request with nothing behind it.
        found = tools.call_tool(ctx, "list_options", {"shipment_id": a["shipment_id"]})   # offers a compatible slot, or hands the case to a human with the full record
        res = cap.system_reject_pending(conn, a["appointment_id"], now, f.reason, f.detail)
        if not res.ok or res.replayed:
            continue
        why = tools.REASON_TEXT.get(f.reason, f.reason)
        note = f"{slot}: {why}" + (f" (also: the ETA {eta.strftime('%H:%M')} is after the slot start {sc._dt(start).strftime('%H:%M')})" if eta > sc._dt(start) else "")
        if found.get("options"):
            top = found["options"][0]
            text = f"Your request for {slot} was rejected: {why}. A compatible option: {top.get('dock') or top.get('dock_code')} {str(top['start'])[11:16]} to {str(top['end'])[11:16]}. Say option 1 to hold it."
            action = "REJECTED_ALTERNATIVE_OFFERED"
        else:
            text = f"Your request for {slot} was rejected: {why}. No compatible slot is free, so your case is now with the operations team."
            action = "REJECTED_ESCALATED"
        chat_store.notify(conn, ctx.driver_id, text, now, "SYSTEM")
        out.append({"rule": "b_reject_unusable_pending", "appointment_id": a["appointment_id"], "shipment_id": a["shipment_id"], "action": action, "reason": f.reason,
                    "detail": note, "alternative": (found.get("options") or [None])[0], "handoff_id": found.get("handoff_id")})
    return out


# ---- c) flag a confirmed appointment that cannot work, propose a replacement for approval ----------------------------------------------
def flag_confirmed(conn: sqlite3.Connection, now: datetime) -> list[dict]:
    out = []
    rows = conn.execute("SELECT a.appointment_id, a.shipment_id, a.slot_id FROM appointments a WHERE a.appointment_status='CONFIRMED' AND a.is_current=1 ORDER BY a.appointment_id").fetchall()
    for a in _with_now(rows, now):
        f = _structural(conn, a)
        if f is None:
            continue
        if conn.execute("SELECT 1 FROM appointments WHERE replaced_appointment_id=? AND appointment_status='PENDING_CONFIRMATION'", (a["appointment_id"],)).fetchone():
            continue                                   # a replacement is already waiting for approval
        since = db.iso(now - PROPOSAL_COOLDOWN)
        if conn.execute("SELECT 1 FROM operational_messages WHERE subject LIKE ? AND sent_at>=?", (f"PROPOSED CHANGE {a['appointment_id']}%", since)).fetchone():
            continue                                   # proposed recently and not approved: do not repeat every sweep
        ship, drv = a["shipment_id"], conn.execute("SELECT driver_id FROM shipments WHERE shipment_id=?", (a["shipment_id"],)).fetchone()[0]
        if conn.execute("SELECT 1 FROM slot_holds WHERE shipment_id=? AND hold_status='HELD' AND hold_expires_at>?", (ship, db.iso(now))).fetchone():
            continue                                   # the driver is choosing a slot right now: a proposal would silently release their hold. Try again at the next sweep
        ctx = _ctx(conn, ship, now, a["appointment_id"])
        why = tools.REASON_TEXT.get(f.reason, f.reason)
        current = _slot_text(conn, a["slot_id"])
        best = sc.list_options(conn, ship, now, limit=1)
        if not best.options:                           # genuinely no compatible slot: a human decides; the confirmed booking stays
            r_ = tools.call_tool(ctx, "escalate_to_human", {"shipment_id": ship, "reason_code": "CONTRADICTORY_DATA",
                                                           "summary": f"Confirmed appointment {a['appointment_id']} ({current}) cannot work: {why}. No compatible replacement slot is free. The booking is unchanged."})
            chat_store.notify(conn, drv, f"Your confirmed slot ({current}) has a problem: {why}. Nothing has changed, and your case is with the operations team.", now, "SYSTEM")
            out.append({"rule": "c_flag_confirmed", "appointment_id": a["appointment_id"], "shipment_id": ship, "action": "FLAGGED_ESCALATED", "reason": f.reason,
                        "detail": f"{current}: {why}", "handoff_id": r_.get("handoff_id")})
            continue
        bucket = int(now.timestamp() // PROPOSAL_COOLDOWN.total_seconds())      # a new idempotency key per cooldown window: an old, lapsed proposal never blocks a new one
        h = cap.hold_slot(conn, drv, ship, best.options[0].slot_ids[0], now, f"proposal-{a['appointment_id']}-{bucket}")
        p = cap.confirm_hold(conn, drv, h.hold_id, now) if h.ok else None
        if p is None or not p.ok:                      # lost a race or the key was already used: NOT 'no slot'. Nothing is escalated; the next sweep tries again
            continue
        proposed = (p.appointment_id, _slot_text(conn, best.options[0].slot_ids[0]))
        contact = tools._contact(conn, conn.execute("SELECT destination_facility_id FROM shipments WHERE shipment_id=?", (ship,)).fetchone()[0])
        body = {"confirmed_appointment": a["appointment_id"], "shipment_id": ship, "problem": f.reason, "problem_text": why, "detail": f.detail,
                "current_slot": current, "proposed_appointment": proposed[0], "proposed_slot": proposed[1], "needs": "warehouse approval; the confirmed booking is unchanged until then"}
        with db.immediate(conn):   # one INTERNAL message per proposed appointment, even if two sweeps get here together (the second insert matches nothing)
            cur = conn.execute(
                "INSERT INTO operational_messages(operational_message_id,shipment_id,appointment_id,channel,sender_address,recipient_address,subject,message_body,sent_at,delivery_status) "
                "SELECT ?,?,?,'INTERNAL',?,?,?,?,?,'QUEUED' WHERE NOT EXISTS (SELECT 1 FROM operational_messages WHERE appointment_id=? AND subject LIKE 'PROPOSED CHANGE%')",
                (f"OM-PROP-{proposed[0][-12:]}", ship, proposed[0], tools.AGENT_ADDR, contact["email"] if contact else tools.FALLBACK_OPS,
                 f"PROPOSED CHANGE {a['appointment_id']}: {why}", json.dumps(body, sort_keys=True), db.iso(now), proposed[0]))
            first = cur.rowcount == 1
        if first:
            chat_store.notify(conn, drv, f"Your confirmed slot ({current}) has a problem: {why}. Nothing has changed. We asked the warehouse to approve {proposed[1]} instead.", now, "SYSTEM")
            out.append({"rule": "c_flag_confirmed", "appointment_id": a["appointment_id"], "shipment_id": ship, "action": "FLAGGED_REPLACEMENT_PROPOSED", "reason": f.reason,
                        "detail": f"{current}: {why}", "proposed_appointment": proposed[0], "proposed_slot": proposed[1]})
    return out


def run_checks(conn: sqlite3.Connection, now: datetime) -> list[dict]:
    """Rules (b) and (c); rule (a) runs in the expiry sweep."""
    return reject_unusable_pending(conn, now) + flag_confirmed(conn, now)


def run_all(conn: sqlite3.Connection, now: datetime) -> list[dict]:
    return release_lapsed(conn, now, force=True) + run_checks(conn, now)


def maybe_run_checks(conn: sqlite3.Connection, now: datetime) -> list[dict]:
    """Called on every chat turn: at most once every few seconds per database, and only when enabled (SETUHAUL_RECONCILE, default on)."""
    if not config.reconcile_enabled():
        return []
    key = conn.execute("PRAGMA database_list").fetchone()[2] or "memory"
    with _lock:
        if time.monotonic() - _last.get(key, -1e9) < MIN_INTERVAL_S:
            return []
        _last[key] = time.monotonic()
    return run_checks(conn, now)
