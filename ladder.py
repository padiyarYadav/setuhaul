"""Option timeout ladder (class guidance item 4). A driver was offered options and went silent. The step length is the option timeout (10 minutes normally, 5 in a spike):
   at 1 x timeout   NUDGE once            (a notice: the options timed out, do you still need a slot)
   at 2 x timeout   MESSAGE AGAIN         (a second notice: the case will go to operations if there is no answer)
   at 3 x timeout   TICKET AND EMAIL      (a hand-off, reason DRIVER_NO_RESPONSE, with the full record, and the queued email to operations)
It stops the moment the driver answers, books, or already has an open hand-off. There is no background timer: it runs when someone triggers it (the ops screen button
'Run escalation ladder', POST /ops/ladder, scripts/ladder.py); in production a scheduler would call the same function. Every step is idempotent: a step is logged in the
thread once per offer, so a second sweep does nothing."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

import json
import logging

import capacity as cap
import chat_store
import config
import db
import scheduler as sc
import tools

log = logging.getLogger("setuhaul.ladder")
MAX_AGE = timedelta(hours=12)   # an offer older than this is history, not a driver to chase

STEP_TEXT = {
    1: "Your options for {ship} timed out. Do you still need a slot? Reply and I will look again.",
    2: "I have not heard from you. If I get no answer soon, your case will go to the operations team. Reply any time to carry on.",
}


def _stalled_offers(conn: sqlite3.Connection, now: datetime) -> list[dict]:
    """Live conversations whose LAST word is an offer: options shown, nothing from the driver (in ANY of their threads) since, no live hold, no case open."""
    out = []
    threads = conn.execute(f"SELECT thread_id, driver_id FROM chat_threads WHERE thread_status IN ({','.join('?' * len(chat_store.LIVE))})", chat_store.LIVE).fetchall()
    for t in threads:
        offer = conn.execute("SELECT message_text, message_ts FROM chat_messages WHERE thread_id=? AND sender_type='SYSTEM' AND message_text LIKE 'options_shown:%' ORDER BY rowid DESC LIMIT 1",
                             (t["thread_id"],)).fetchone()
        if offer is None:
            continue
        try:
            ship = json.loads(offer["message_text"][len("options_shown:"):]).get("shipment")
        except ValueError:
            continue
        if not ship:
            continue
        anchor = sc._dt(offer["message_ts"])
        if now - anchor > MAX_AGE:
            continue                                             # old news
        if conn.execute("SELECT 1 FROM shipments WHERE shipment_id=? AND driver_id=? AND current_status IN ('COMPLETED','CANCELLED')", (ship, t["driver_id"])).fetchone():
            continue
        hold = conn.execute("SELECT created_at, hold_status, hold_expires_at FROM slot_holds WHERE driver_id=? AND shipment_id=? ORDER BY rowid DESC LIMIT 1", (t["driver_id"], ship)).fetchone()
        if hold and sc._dt(hold["created_at"]) > anchor:
            anchor = sc._dt(hold["created_at"])
        if hold and hold["hold_status"] == "HELD" and sc._dt(hold["hold_expires_at"]) > now:
            continue                                             # the driver's hold is still live: nothing has timed out
        last_driver = conn.execute("SELECT max(m.message_ts) FROM chat_messages m JOIN chat_threads x ON x.thread_id=m.thread_id WHERE x.driver_id=? AND m.sender_type='DRIVER'", (t["driver_id"],)).fetchone()[0]
        if last_driver and sc._dt(last_driver) > anchor:
            continue                                             # the driver wrote after the offer, in this or any other conversation
        if conn.execute("SELECT 1 FROM appointments a JOIN shipments s ON s.shipment_id=a.shipment_id WHERE a.shipment_id=? AND s.driver_id=? AND a.is_current=1 "
                        "AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED') AND a.booked_at>=?", (ship, t["driver_id"], db.iso(anchor))).fetchone():
            continue                                             # they chose something after the offer
        if conn.execute("SELECT 1 FROM driver_exceptions WHERE driver_id=? AND shipment_id=? AND exception_status='ESCALATED'", (t["driver_id"], ship)).fetchone():
            continue                                             # a person already has the case
        out.append({"thread_id": t["thread_id"], "driver_id": t["driver_id"], "shipment_id": ship, "anchor": anchor})
    return out


def _notice(conn: sqlite3.Connection, o: dict, text: str, now: datetime) -> None:
    """The notice goes into the conversation the offer was made in (system text only; the driver sees it at their next message)."""
    with db.immediate(conn):
        chat_store.add_message(conn, o["thread_id"], "SYSTEM", chat_store.clean_notice(text), now, sender_ref="system", intent="NOTICE")


def _claim(conn: sqlite3.Connection, o: dict, step: int, now: datetime, due: int) -> list[int] | None:
    """Claim the due step under the write lock, exactly once even if two sweeps run together: re-read what is done INSIDE the transaction, log the skipped earlier steps,
    log this one. Returns the steps that were skipped, or None when someone else already did this step."""
    key = db.iso(o["anchor"])
    with db.immediate(conn):
        done = sum(1 for e in chat_store.system_entries(conn, o["thread_id"], "ladder") if e.get("anchor") == key)
        if due <= done:
            return None
        skipped = list(range(done + 1, due))
        for s in skipped:
            chat_store.system_log(conn, o["thread_id"], "ladder", {"step": s, "anchor": key, "action": "SKIPPED_LATE_SWEEP"}, now)
        chat_store.system_log(conn, o["thread_id"], "ladder", {"step": due, "anchor": key, "action": ("NUDGE", "MESSAGE_AGAIN", "TICKET_AND_EMAIL")[due - 1]}, now)
        return skipped


def _unclaim(conn: sqlite3.Connection, o: dict) -> None:
    with db.immediate(conn):
        conn.execute("DELETE FROM chat_messages WHERE chat_message_id=(SELECT chat_message_id FROM chat_messages WHERE thread_id=? AND message_text LIKE 'ladder:%' ORDER BY rowid DESC LIMIT 1)", (o["thread_id"],))


def _process(conn: sqlite3.Connection, o: dict, now: datetime, step_len: timedelta) -> list[dict]:
    elapsed = now - o["anchor"]
    due = min(3, int(elapsed // step_len))
    if due < 1:
        return []
    if _claim(conn, o, due, now, due) is None:
        return []
    minutes = int(elapsed.total_seconds() // 60)
    if due in STEP_TEXT:
        _notice(conn, o, STEP_TEXT[due].format(ship=o["shipment_id"]), now)
        return [{"rule": "ladder", "shipment_id": o["shipment_id"], "driver_id": o["driver_id"], "step": due, "action": "NUDGE" if due == 1 else "MESSAGE_AGAIN", "minutes_since_offer": minutes, "handoff_id": None}]
    ctx = tools.ToolContext(conn=conn, driver_id=o["driver_id"], now=now, thread_id=o["thread_id"], message_id=f"ladder-{o['thread_id']}", turn_key=f"ladder-{o['thread_id']}", user_text="")
    res = tools.call_tool(ctx, "escalate_to_human", {"shipment_id": o["shipment_id"], "reason_code": "DRIVER_NO_RESPONSE",
                                                     "summary": f"Options were offered to the driver at {o['anchor'].strftime('%H:%M')}; two reminders went unanswered ({minutes} minutes). Try to reach the driver."})
    if "error" in res:   # no ticket was made: say nothing false, keep nothing logged, try again at the next sweep
        _unclaim(conn, o)
        log.error("ladder ticket failed: %s", str(res.get("error"))[:80])
        return []
    _notice(conn, o, "I could not reach you, so I have passed your case to the operations team. Reply any time to carry on.", now)
    return [{"rule": "ladder", "shipment_id": o["shipment_id"], "driver_id": o["driver_id"], "step": 3, "action": "TICKET_AND_EMAIL", "minutes_since_offer": minutes, "handoff_id": res.get("handoff_id")}]


def run(conn: sqlite3.Connection, now: datetime) -> list[dict]:
    cap.expire_holds(conn, now)                       # holds are freed here too: there is no timer, so the sweep makes the timeout real
    step_len = timedelta(minutes=config.hold_ttl_minutes())
    actions: list[dict] = []
    for o in _stalled_offers(conn, now):
        try:                                          # one bad row never stops the sweep
            actions += _process(conn, o, now, step_len)
        except Exception as e:  # noqa: BLE001
            log.error("ladder skipped one offer: %s", type(e).__name__)
    return actions
