"""Claim-versus-action check (class guidance item 2): the assistant may not tell the driver something happened unless a tool actually succeeded (or the
database already says so). 'Done', 'held', 'booked', 'confirmed', 'recorded', 'sent to the warehouse', 'passed to operations' are checked against the tool
trace of this turn and the records. A sentence that is a negation or a condition ('not confirmed until the warehouse approves') is not a claim.
Returns the unsupported claims; the caller replaces the reply with a records-based answer."""
from __future__ import annotations

import re
import sqlite3

import db

_SENT = re.compile(r"(?<=[.!?])\s+|\n+|;")
_CLAUSE = re.compile(r",|\bbut\b|\band\b|\bso\b", re.I)
_NOT_A_CLAIM = re.compile(r"\b(?:not|no|never|until|unless|once|if|when|after|before|will be|would|can't|cannot|won't|may|might|should|to confirm|please|reply yes|do you want|would you like)\b", re.I)
CLAIMS = {
    "held": re.compile(r"\b(?:is|are|has been|have been|now|been) (?:now )?(?:held|reserved)\b|\bI(?:'ve| have) (?:held|reserved)\b|\bI(?:'m| am) holding\b|\bholding (?:dock|option|the)\b", re.I),
    "booked": re.compile(r"\b(?:is|are|has been|have been|now) (?:now )?(?:booked|confirmed|approved|all set|locked in|secured)\b|\bI(?:'ve| have) (?:booked|confirmed|secured|locked)\b|\byour (?:slot|appointment) is confirmed\b|\byou(?:'re| are) booked\b|\bdock \w+ is yours\b|\byou have dock\b", re.I),
    "requested": re.compile(r"\b(?:sent|passed|forwarded) (?:your request |it |this )?to the warehouse\b|\brequest (?:has been |was )?sent\b", re.I),
    "recorded": re.compile(r"\bI(?:'ve| have) (?:recorded|noted|updated|saved|logged)\b|\b(?:recorded|noted|updated) your (?:ETA|delay|arrival)\b", re.I),
    "escalated": re.compile(r"\bI(?:'ve| have) (?:escalated|passed|handed|sent)\b[^.]{0,40}\b(?:operations|team|person|human)\b|\b(?:case|request) (?:has been|is) (?:passed|handed|escalated)\b", re.I),
    "done": re.compile(r"\ball done\b|\b(?:it|that)(?:'s| is) done\b|\bdone[.!]|^\s*done\b|\bI(?:'m| am|'ve| have) done\b|\bit(?:'s| is) sorted\b|\ball sorted\b|\bI(?:'ve| have) taken care of\b", re.I),
}


def _ok(trace: list[dict], name: str, key: str = "ok") -> bool:
    return any(t["name"] == name and (t.get("result") or {}).get(key) for t in trace)


def _thread_ship(conn: sqlite3.Connection, thread_id: str | None) -> str | None:
    if not thread_id:
        return None
    r = conn.execute("SELECT shipment_id FROM chat_threads WHERE thread_id=?", (thread_id,)).fetchone()
    return r[0] if r else None


def _supported(kind: str, trace: list[dict], conn: sqlite3.Connection, driver_id: str, now, ship: str | None = None) -> bool:
    scope, sp = ("AND a.shipment_id=? ", (ship,)) if ship else ("", ())
    live_hold = conn.execute("SELECT 1 FROM slot_holds WHERE driver_id=? AND hold_status='HELD' AND hold_expires_at>?", (driver_id, db.iso(now))).fetchone() is not None
    pending = conn.execute("SELECT 1 FROM appointments a JOIN shipments s ON s.shipment_id=a.shipment_id WHERE s.driver_id=? " + scope + "AND a.appointment_status='PENDING_CONFIRMATION' AND a.is_current=1", (driver_id, *sp)).fetchone() is not None
    confirmed = conn.execute("SELECT 1 FROM appointments a JOIN shipments s ON s.shipment_id=a.shipment_id WHERE s.driver_id=? " + scope + "AND a.appointment_status IN ('CONFIRMED','IN_PROGRESS','COMPLETED') AND a.is_current=1", (driver_id, *sp)).fetchone() is not None
    escalated = conn.execute("SELECT 1 FROM driver_exceptions WHERE driver_id=? AND exception_status='ESCALATED'", (driver_id,)).fetchone() is not None
    if kind == "held":
        return _ok(trace, "hold_option") or live_hold
    if kind == "booked":
        return confirmed            # only the warehouse's confirmation makes a booking: a successful confirm_option is a REQUEST, never a booking
    if kind == "requested":
        return _ok(trace, "confirm_option") or pending
    if kind == "recorded":
        return _ok(trace, "declare_eta", "recorded")
    if kind == "escalated":
        return _ok(trace, "escalate_to_human", "escalated") or any(t["name"] == "list_options" and (t.get("result") or {}).get("escalated") for t in trace) or escalated
    if kind == "done":   # 'done' needs SOMETHING that actually succeeded this turn
        return any(t["name"] in ("declare_eta", "hold_option", "confirm_option", "cancel_hold", "escalate_to_human") and
                   ((t.get("result") or {}).get("ok") or (t.get("result") or {}).get("recorded") or (t.get("result") or {}).get("escalated")) for t in trace)
    return True


def unsupported(reply: str, trace: list[dict], conn: sqlite3.Connection, driver_id: str, now, thread_id: str | None = None) -> list[str]:
    """The claim kinds in `reply` that no tool result or record supports. A question is never a claim, and a negation or condition only cancels the CLAUSE it sits in
    ('Dock 3 is held for you, please reply yes' still claims the hold). 'confirmed' is scoped to the shipment of this conversation."""
    ship = _thread_ship(conn, thread_id)
    bad = []
    for sentence in _SENT.split(reply or ""):
        if not sentence.strip() or sentence.strip().endswith("?"):
            continue
        for clause in _CLAUSE.split(sentence):
            if not clause.strip() or _NOT_A_CLAIM.search(clause):
                continue
            for kind, pat in CLAIMS.items():
                if pat.search(clause) and not _supported(kind, trace, conn, driver_id, now, ship) and kind not in bad:
                    bad.append(kind)
    return bad
