"""One chat turn: duplicate detection, thread, agent loop, persistence. The driver id is an argument from the verified token.
A turn can never be left 'processing' forever: any failure stores a safe reply (and tries to hand the case to a human)."""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime

import agent
import capacity
import chat_store
import claims
import db
import guardrails
import status as status_mod
import tools
import tracing
import trips
import ui_state
from llm import LLM

log = logging.getLogger("setuhaul.service")
PROCESSING = "Your earlier message is still being handled. Please wait a moment."


def handle_chat(conn: sqlite3.Connection, llm: LLM, driver_id: str, text: str, now: datetime,
                external_message_id: str | None = None, capture: list | None = None, session_id: str | None = None) -> dict:
    """`capture`, when given, receives the full tool trace of this turn (for the evaluation harness; the HTTP layer never passes it)."""
    trip_id = trips.trip_for_message(conn, driver_id, text) if session_id else None   # one conversation per (session, trip); no session = the legacy per-driver thread
    state, thread_id, ref = chat_store.claim_driver_message(conn, driver_id, text, external_message_id, now,
                                                         stale_reply=agent.FALLBACK, session_id=session_id, trip_id=trip_id)
    if state == "duplicate":   # a replayed message never reaches the model or the tools a second time
        return {"thread_id": thread_id, "status": "duplicate" if ref else "processing", "reply": ref or PROCESSING, "tools": []}
    try:   # no background timer exists: capacity is freed whenever the next message arrives (holds after 5 minutes, unconfirmed requests after 30)
        capacity.expire_holds(conn, now)
        for appt_id, ship_id in capacity.expire_pending(conn, now):   # a lapsed request is told to its driver (a notice shown at their next message)
            drv = conn.execute("SELECT driver_id FROM shipments WHERE shipment_id=?", (ship_id,)).fetchone()
            slot = conn.execute("SELECT d.dock_code, s.slot_start_ts FROM appointments a JOIN appointment_slots s ON s.slot_id=a.slot_id "
                                "JOIN docks d ON d.dock_id=s.dock_id WHERE a.appointment_id=?", (appt_id,)).fetchone()
            if drv and slot:
                chat_store.notify(conn, drv["driver_id"], f"Your request for Dock {slot['dock_code']} at {slot['slot_start_ts'][11:16]} was not confirmed by the "
                                                         "warehouse in time and has lapsed. Ask for new options if you still need a slot.", now, "SYSTEM")
    except Exception as e:  # noqa: BLE001 - a failed sweep must never block a driver's turn
        log.error("expiry sweep failed: %s", type(e).__name__)
    shown_notices = [n["id"] for n in chat_store.unread_notices(conn, driver_id)]   # told to the driver in THIS reply (case state), then marked read
    ctx = tools.ToolContext(conn=conn, driver_id=driver_id, now=now, thread_id=thread_id, message_id=ref,
                            turn_key=external_message_id or ref, user_text=text)
    status, names = "ok", []
    opts_before = ui_state.options_count(conn, thread_id)
    try:
        if status_mod.is_status_question(text):
            # a plain status question is answered from the records in code (appointment, open hand-off, ETA): the model is not asked, so it cannot contradict them
            reply_text, names = status_mod.reply(conn, driver_id, thread_id, now), ["status_summary"]
            reply = None
        else:
            reply = tracing.span("chat_turn", "chain", lambda: agent.run_turn(llm, ctx, chat_store.history(conn, thread_id), text),
                             inputs={"driver_message": text}, metadata={"driver_id": driver_id, "thread_id": thread_id})
        if reply is not None:
            reply_text, names = reply.text, [t["name"] for t in reply.tool_trace]
            if capture is not None:
                capture.extend(reply.tool_trace)
    except Exception as e:  # noqa: BLE001 - provider outage, database error, bug: never strand the driver
        log.error("agent turn failed: %s", type(e).__name__)   # the type only: no message text, no driver data
        status, reply_text = "error", agent.FALLBACK
        res = tools.call_tool(ctx, "escalate_to_human", {"reason_code": "OTHER", "summary": "The assistant had a technical problem."})
        if "error" in res:
            log.error("escalation after a failed turn also failed: %s", res["error"])
    if status == "ok" and reply is not None:
        # claim versus action: the reply may not say something happened unless a tool succeeded (or the records already say so)
        try:
            bad = claims.unsupported(reply_text, reply.tool_trace, conn, driver_id, now, thread_id)
        except sqlite3.Error as e:
            bad = []
            log.error("claim check failed: %s", type(e).__name__)
        if bad:
            chat_store.system_log(conn, thread_id, "claim_blocked", {"claims": bad, "message_id": ref}, now)
            what = {"held": "hold a slot", "booked": "book or confirm it (only the warehouse can confirm)", "requested": "send the request to the warehouse", "recorded": "record that",
                    "escalated": "hand your case over", "done": "complete that"}
            reply_text = f"I have not been able to {' or '.join(what[k] for k in bad)}, so please do not rely on it. " + status_mod.reply(conn, driver_id, thread_id, now)
    if status == "ok" and guardrails.promises_commercial_outcome(reply_text):
        # the model promised or waived money: only a person may. The driver gets the safe sentence instead, and the case reaches operations as a penalty dispute.
        args = {"shipment_id": (conn.execute("SELECT shipment_id FROM chat_threads WHERE thread_id=?", (thread_id,)).fetchone() or [None])[0], "reason_code": "PENALTY_DISPUTE",
                "summary": "The assistant tried to promise or waive a penalty or compensation; the system replaced the reply. Driver message: " + text[:200]}
        res = tools.call_tool(ctx, "escalate_to_human", args)
        if capture is not None:
            capture.append({"name": "escalate_to_human", "args": args, "result": res, "by": "guardrail"})
        if "error" in res:
            log.error("commercial-promise guardrail hand-off failed: %s", res["error"])
        reply_text = guardrails.COMMERCIAL_SAFE_REPLY
    if status == "ok" and guardrails.promises_handoff(reply_text) and not conn.execute(
            "SELECT 1 FROM driver_exceptions WHERE thread_id=? AND exception_status='ESCALATED' LIMIT 1", (thread_id,)).fetchone():
        # the reply promises a person will follow up but no hand-off exists: create it now, so the promise is true
        th = conn.execute("SELECT shipment_id FROM chat_threads WHERE thread_id=?", (thread_id,)).fetchone()
        args = {"shipment_id": th["shipment_id"] if th else None, "reason_code": "OTHER",
                "summary": "The assistant told the driver a person would follow up; this hand-off was created by the system guardrail."}
        res = tools.call_tool(ctx, "escalate_to_human", args)
        if capture is not None:
            capture.append({"name": "escalate_to_human", "args": args, "result": res, "by": "guardrail"})
        if "error" in res:
            log.error("guardrail hand-off failed: %s", res["error"])
    for attempt in (1, 2):   # the reply row is what makes a retry recover: try twice before giving up
        try:
            with db.immediate(conn):
                chat_store.add_message(conn, thread_id, "AGENT", reply_text, now, sender_ref=f"reply-to:{ref}")
            break
        except sqlite3.Error as e:
            log.error("could not store the reply (attempt %d): %s", attempt, type(e).__name__)
    if status == "ok":
        try:
            chat_store.mark_notices_read(conn, shown_notices)
        except sqlite3.Error as e:
            log.error("could not mark notices read: %s", type(e).__name__)
    try:   # facts for the screen, read from the database (never from the reply text); a failure here must not lose the reply
        facts = ui_state.structured(conn, driver_id, thread_id, now, opts_before)
    except sqlite3.Error as e:
        log.error("could not read screen state: %s", type(e).__name__)
        facts = {"options": [], "hold": None}
    return {"thread_id": thread_id, "status": status, "reply": reply_text, "tools": names, **facts}
