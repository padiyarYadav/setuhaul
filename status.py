"""'What is my appointment status?' answered from the database, in code. Found when testing by hand: right after a hand-off the model said 'you do not
have an appointment'. A status reply must never contradict the records, so for a plain status question the model is not asked at all: this module
builds the answer from the appointment, the open hand-off and the ETA on file. Identity is the verified driver id."""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime

import chat_store
import console
import db
import fleet
import scheduler as sc
import tools

HANDOFF_TEXT = {
    "NO_FEASIBLE_SLOT": "no safe slot was available for you", "SAFETY": "a safety concern", "PENALTY_DISPUTE": "a penalty or charge question",
    "DRIVER_REQUEST": "your request for a person", "CLARIFICATION_LIMIT": "details we still need from you", "DRIVER_NO_RESPONSE": "we could not reach you after offering options", "CONTRADICTORY_DATA": "conflicting information that needs checking",
    "REGULATED_LOAD": "a regulated load", "EMERGENCY": "an emergency", "OTHER": "a case that needs a person"}


def _hm(ts: str) -> str:
    return sc._dt(ts).strftime("%H:%M")


def _slot(r) -> str:
    return f"Dock {r['dock_code']}, {_hm(r['slot_start_ts'])} to {_hm(r['slot_end_ts'])}"


def shipment_status(conn: sqlite3.Connection, driver_id: str, shipment_id: str, now: datetime, thread_id: str) -> list[str]:
    """Plain sentences about ONE of this driver's shipments (the caller has already checked that it is theirs)."""
    q = ("SELECT a.appointment_status, a.is_current, a.cancellation_reason, d.dock_code, s.slot_start_ts, s.slot_end_ts FROM appointments a "
         "JOIN appointment_slots s ON s.slot_id=a.slot_id JOIN docks d ON d.dock_id=s.dock_id WHERE a.shipment_id=? ")
    cur = conn.execute(q + "AND a.is_current=1 AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') ORDER BY a.rowid DESC", (shipment_id,)).fetchone()
    hold = conn.execute("SELECT d.dock_code, s.slot_start_ts, s.slot_end_ts, h.hold_expires_at FROM slot_holds h JOIN appointment_slots s ON s.slot_id=h.slot_id "
                        "JOIN docks d ON d.dock_id=s.dock_id WHERE h.driver_id=? AND h.shipment_id=? AND h.hold_status='HELD' AND h.hold_expires_at>?",
                        (driver_id, shipment_id, db.iso(now))).fetchone()
    pend = conn.execute(q + "AND a.appointment_status='PENDING_CONFIRMATION' AND a.appointment_id LIKE 'APT-HLD-%' ORDER BY a.rowid DESC", (shipment_id,)).fetchone()
    lines = []
    if cur is not None:
        label = {"CONFIRMED": "is confirmed", "PENDING_CONFIRMATION": "is waiting for the warehouse and is NOT confirmed yet", "IN_PROGRESS": "is in progress"}[cur["appointment_status"]]
        lines.append(f"Your appointment ({_slot(cur)}) {label}.")
    else:
        old = conn.execute(q + "AND a.appointment_status IN ('CANCELLED','NO_SHOW','COMPLETED') ORDER BY a.rowid DESC", (shipment_id,)).fetchone()
        if old is not None:
            lines.append(f"You have no active appointment right now. Your earlier one ({_slot(old)}) is {old['appointment_status'].lower().replace('_', ' ')}.")
        else:
            lines.append("You have no appointment booked yet.")
    if pend is not None and cur is None:
        lines.append(f"A request for {_slot(pend)} is waiting for the warehouse. It is NOT confirmed yet.")
    if hold is not None:
        lines.append(f"{_slot(hold)} is held for you until {_hm(hold['hold_expires_at'])}. It is NOT booked until you confirm and the warehouse accepts.")
    ctx = tools.ToolContext(conn=conn, driver_id=driver_id, now=now, thread_id=thread_id, message_id="status")
    lines += tools._appointment_problems(ctx, shipment_id)
    ho = conn.execute("SELECT description, reported_at FROM driver_exceptions WHERE driver_id=? AND shipment_id=? AND exception_status='ESCALATED' ORDER BY rowid DESC LIMIT 1",
                      (driver_id, shipment_id)).fetchone()
    newer = cur is not None and ho is not None and conn.execute("SELECT 1 FROM appointments WHERE shipment_id=? AND is_current=1 AND booked_at > ? AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED')",
                                                              (shipment_id, ho["reported_at"])).fetchone() is not None
    if ho is not None and newer:   # a slot was booked AFTER the case was opened AND an older case is open: say both without contradicting each other
        lines.append("Operations also has an earlier note open on your case. The slot above stands as stated; they may contact you if something needs to change.")
    elif ho is not None:
        lines.append(f"Your case is with the operations team ({HANDOFF_TEXT.get(console._reason(ho['description']), HANDOFF_TEXT['OTHER'])}). "
                     "A person will follow up. No slot is promised until they do.")
    eta, source, conf = sc.effective_eta(conn, shipment_id)
    fleet.ensure_driver_position(conn, driver_id, now)
    track = tools.tracking_sentence(conn, driver_id, shipment_id, now, eta)
    if track:
        lines.append(track)
    last = conn.execute("SELECT note FROM eta_updates WHERE shipment_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1", (shipment_id,)).fetchone()
    # tracking_sentence returns text ONLY when a fresh position disagrees by more than the mismatch threshold, so 'low confidence' below is always true
    if track and not (last is not None and (last["note"] or "").startswith("[POSITION]")):
        lines.append(f"Your ETA on file is {eta.strftime('%H:%M')} ({source.lower().replace('_', ' ')}, LOW confidence: your tracked position disagrees with it by more than the allowed margin).")
    elif last is not None and (last["note"] or "").startswith("[POSITION]"):
        lines.append(f"Your ETA on file is {eta.strftime('%H:%M')} (estimated from your tracked position; it differs from what you told us, low confidence).")
    else:
        lines.append(f"Your ETA on file is {eta.strftime('%H:%M')} ({source.lower().replace('_', ' ')}, {conf.lower()} confidence).")
    return lines


def reply(conn: sqlite3.Connection, driver_id: str, thread_id: str, now: datetime) -> str:
    notices = [f"{n['sender'].title()}: {chat_store.clean_notice(n['text'])}" for n in chat_store.unread_notices(conn, driver_id)]
    ships = [r["shipment_id"] for r in conn.execute("SELECT shipment_id FROM shipments WHERE driver_id=? AND current_status NOT IN ('COMPLETED','CANCELLED') "
                                                    "ORDER BY shipment_id", (driver_id,))]
    th = conn.execute("SELECT shipment_id FROM chat_threads WHERE thread_id=? AND driver_id=?", (thread_id, driver_id)).fetchone()
    focus = th["shipment_id"] if th and th["shipment_id"] in ships else None
    chosen = [focus] if focus else ships
    out = list(notices)
    if not chosen:
        out.append("You have no active shipments.")
    for sid in chosen:
        block = shipment_status(conn, driver_id, sid, now, thread_id)
        out.append((f"Shipment {sid}: " if len(chosen) > 1 else "") + " ".join(block))
    return "\n\n".join(out)


_GREET = re.compile(r"^(?:hi|hello|hey|namaste|sir|ji)\b[\s,.!]*", re.I)
_WHOLE = tuple(re.compile(x, re.I) for x in (
    r"^(?:what(?: is|'s|s)? )?(?:the )?(?:my )?(?:current )?(?:appointment |booking |slot )?(?:status|update)(?: of (?:my )?(?:appointment|booking|shipment|slot))?(?: please| now)?$",
    r"^(?:any|is there any) (?:news|updates?)(?: please| now)?$",
    r"^(?:what(?: is|'s|s)? )?my (?:appointment|booking|slot)(?: status)?(?: please| now)?$",
    r"^where do i stand$", r"^what(?: is|'s|s) (?:happening|going on)(?: now)?$", r"^update me(?: please)?$", r"^kya hua$"))


def is_status_question(text: str) -> bool:
    """True ONLY when the whole message is a plain status question ('What is my appointment status?'). Anything with more in it (a delay, a change, a number,
    a safety word, a request) goes to the assistant: this path must never swallow a real request. A message the safety or penalty classifier would catch is
    never a status question, whatever else it says."""
    import guardrails   # imported here: guardrails and status import each other's neighbours through tools
    t = re.sub(r"\s+", " ", (text or "").strip())
    if not t or len(t) > 100 or guardrails.classify_escalation(t) is not None:
        return False
    t = _GREET.sub("", t).strip(" ?.!,").strip()
    return any(p.match(t) for p in _WHOLE)


# ---- after a hand-off: "thanks, anything else I should do?" -----------------------------------------------------------------------------------------
_REQUEST_WORDS = re.compile(r"\d|\b(late|delay\w*|broke\w*|breakdown|tyre|tire|accident|stuck|traffic|rain|hurt|fire|penalt\w*|fine[sd]?|charge[sd]?|ignore|instead|change|cancel|reschedul\w*|book|hold|confirm|option|slot|can i|could i|please give|escalat\w*|human|person)\b", re.I)
_CLOSING = re.compile(r"^(?:ok(?:ay)?[ ,.!]*)?(?:thanks?(?: you)?|thx|shukriya|dhanyavaad|dhanyawad)\b|\banything else\b|\bwhat (?:should|do|can|shall) i do\b|\bwhat (?:now|next)\b|\bshould i (?:do|wait|call)\b|\bwhat happens (?:now|next)\b|\bany(?:thing)? (?:more|other)\b", re.I)
CLOSING_REPLY = "Operations will contact you. You do not need to do anything else for now, and no slot is promised until they do."
CLOSING_SAFETY = " If you or anyone is hurt or in danger, call 112 right now."


def open_handoff_severity(conn: sqlite3.Connection, driver_id: str) -> str | None:
    r = conn.execute("SELECT severity_code FROM driver_exceptions WHERE driver_id=? AND exception_status='ESCALATED' ORDER BY CASE severity_code WHEN 'CRITICAL' THEN 0 WHEN 'HIGH' THEN 1 ELSE 2 END, rowid DESC LIMIT 1",
                     (driver_id,)).fetchone()
    return r["severity_code"] if r else None


def is_closing_question(conn: sqlite3.Connection, driver_id: str, text: str) -> bool:
    """A short thanks or 'anything else should I do?' from a driver whose case is with operations. Anything with a number, a delay word, a request or a safety/penalty word goes to the assistant."""
    import guardrails
    t = re.sub(r"\s+", " ", (text or "").strip())
    if not t or len(t) > 80 or _REQUEST_WORDS.search(t) or guardrails.classify_escalation(t) is not None:
        return False
    return bool(_CLOSING.search(t)) and open_handoff_severity(conn, driver_id) is not None


def closing_reply(conn: sqlite3.Connection, driver_id: str) -> str:
    """Built from the records, never by the model (it once answered 'No, you're all set' to a driver whose case was open)."""
    return CLOSING_REPLY + (CLOSING_SAFETY if open_handoff_severity(conn, driver_id) == "CRITICAL" else "")
