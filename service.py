"""One chat turn: duplicate detection, thread, agent loop, persistence. The driver id is an argument from the verified token.
A turn can never be left 'processing' forever: any failure stores a safe reply (and tries to hand the case to a human)."""
from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime

import agent
import capacity
import chat_store
import claims
import degraded
import reconcile
import redact
import db
import guardrails
import status as status_mod
import fleet
import scheduler as sc
import tools
import tracing
import trips
import ui_state
from llm import LLM

log = logging.getLogger("setuhaul.service")
PROCESSING = "Your earlier message is still being handled. Please wait a moment."


def tracking_note(conn, driver_id: str, thread_id: str, now: datetime) -> str | None:
    return tools.focus_tracking_note(conn, driver_id, thread_id, now)


def handle_chat(conn: sqlite3.Connection, llm: LLM, driver_id: str, text: str, now: datetime,
                external_message_id: str | None = None, capture: list | None = None, session_id: str | None = None) -> dict:
    """`capture`, when given, receives the full tool trace of this turn (for the evaluation harness; the HTTP layer never passes it)."""
    trip_id = trips.trip_for_message(conn, driver_id, text) if session_id else None   # one conversation per (session, trip); no session = the legacy per-driver thread
    state, thread_id, ref = chat_store.claim_driver_message(conn, driver_id, text, external_message_id, now,
                                                         stale_reply=agent.FALLBACK, session_id=session_id, trip_id=trip_id)
    if state == "duplicate":   # a replayed message never reaches the model or the tools a second time
        return {"thread_id": thread_id, "status": "duplicate" if ref else "processing", "reply": ref or PROCESSING, "tools": []}
    try:   # no background timer exists: capacity is freed whenever the next message arrives (holds after 10 minutes, 5 in a spike; unconfirmed requests after 30)
        capacity.expire_holds(conn, now)
        reconcile.release_lapsed(conn, now)         # rule a): lapsed pending requests, the supplied one too, and the driver is told
        reconcile.maybe_run_checks(conn, now)       # rules b) and c): unusable pending requests, confirmed appointments that cannot work (throttled)
    except Exception as e:  # noqa: BLE001 - a failed sweep must never block a driver's turn
        log.error("expiry sweep failed: %s", type(e).__name__)
    shown_notices = [n["id"] for n in chat_store.unread_notices(conn, driver_id)]   # told to the driver in THIS reply (case state), then marked read
    ctx = tools.ToolContext(conn=conn, driver_id=driver_id, now=now, thread_id=thread_id, message_id=ref,
                            turn_key=external_message_id or ref, user_text=text)
    status, names, degraded_reply = "ok", [], False
    opts_before = ui_state.options_count(conn, thread_id)
    try:
        if status_mod.is_closing_question(conn, driver_id, text):
            # a case is with operations and the driver says thanks or asks what else to do: the answer comes from the records, not from the model
            reply_text, names = status_mod.closing_reply(conn, driver_id), ["closing_reply"]
            reply = None
        elif (code_hold := degraded.hold_actions(ctx, text)) is not None:
            # 'Option N', 'yes' and 'cancel' about a live hold or the options just shown: the same code path as degraded mode, so a Select click never depends on the model
            reply_text, trace_ = code_hold
            names, reply, degraded_reply = ["code:" + t["name"] for t in trace_], None, True    # a code-only reply does not use up the unread notices
            if capture is not None:
                capture.extend(trace_)
        elif status_mod.is_status_question(text):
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
        log.error("agent turn failed: degraded_reason=%s", type(e).__name__)   # the type only: no message text, no driver data; ModelUnavailable is an outage, anything else is a bug
        handled = None
        try:   # the model is out (or broke): what code can answer alone, it answers (safety, penalty, a yes/no to a hold, an option pick)
            handled = degraded.handle(ctx, text)
        except Exception as e2:  # noqa: BLE001
            log.error("degraded handling failed: %s", type(e2).__name__)
        if handled is not None:
            reply_text, trace = handled
            degraded_reply = True
            names = ["degraded:" + t["name"] for t in trace]
            reply = None
            if capture is not None:
                capture.extend(trace)
        else:   # nothing code can answer: a person gets the driver's own words, and the driver is told so
            status, reply_text = "error", agent.FALLBACK
            res = tools.call_tool(ctx, "escalate_to_human", {"reason_code": "OTHER", "summary": "The assistant was unavailable and could not answer. Driver message: " + redact.mask_phones_in_text(text)[:300]})
            if "error" in res:
                log.error("escalation after a failed turn also failed: %s", res["error"])
    if status == "ok" and reply is not None and reply_text != agent.FALLBACK:   # the fixed fallback is written by the system after it escalated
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
    if status == "ok" and reply is not None:
        # the model was told to relay the tracking sentences (must_tell_driver) but small models drop them: when a tool produced one the reply lacks, the system adds it
        trace = list(reply.tool_trace)
        declared = [t for t in trace if t.get("name") == "declare_eta" and (t.get("result") or {}).get("recorded")]
        if declared and not {"list_options", "hold_option", "escalate_to_human"} & set(names) and any(
                isinstance(m, str) and m.startswith("Our tracking") for m in (declared[-1].get("result") or {}).get("must_tell_driver") or []):
            # the delay was recorded and the tracked position moved the arrival, but the model stopped there (first message of the conversation): the driver must have a next step.
            # CODE looks for slots for the tracked arrival: options appear as cards, or there is no feasible slot and the hand-off is written here (the same as when asked 'can I get a later slot?')
            sid = (declared[-1].get("args") or {}).get("shipment_id") or (conn.execute("SELECT shipment_id FROM chat_threads WHERE thread_id=?", (thread_id,)).fetchone() or [None])[0]
            if sid:
                res = tools.call_tool(ctx, "list_options", {"shipment_id": sid})
                step = {"name": "list_options", "args": {"shipment_id": sid}, "result": res, "by": "code"}
                trace.append(step)
                names = list(names) + ["code:list_options"]
                if capture is not None:
                    capture.append(step)
                live = ui_state.hold_state(conn, driver_id, now)
                if res.get("options") and not (live and live["state"] == "HELD"):      # cards are shown only when nothing is held; 'blocked' (more facts needed) leaves the reply as the model wrote it
                    reply_text = reply_text.rstrip() + "\n\nThere are slots that work with that arrival time, shown below as suggestions. Nothing is reserved until you choose one."
        owed = [m for t in trace for m in ((t.get("result") or {}).get("must_tell_driver") or []) if isinstance(m, str) and (m == tools.NO_SLOT_SENTENCE or m.startswith("Our tracking"))]
        for m in dict.fromkeys(owed):      # distinct, in order: the distance sentence (declare_eta), then the no-slot sentence (list_options)
            if m == tools.NO_SLOT_SENTENCE:
                # one ops sentence plus 'Nothing is promised until they do': repeats of the hand-off are collapsed, the system sentence fills whichever half is missing
                reply_text = guardrails.one_handoff_sentence(reply_text)
                told = bool(guardrails._HANDOFF_SENTENCE.search(reply_text))
                promised = bool(re.search(r"nothing is promised|no slot is promised|nothing is guaranteed", reply_text, re.I))
                if not told:
                    reply_text = reply_text.rstrip() + "\n\n" + (tools.NOTHING_PROMISED if promised else m)
                elif not promised:
                    reply_text = reply_text.rstrip() + " " + tools.NOTHING_PROMISED
            elif not re.search(r"about \d+ km", reply_text):
                reply_text = reply_text.rstrip() + "\n\n" + m
        if not owed and "escalate_to_human" not in names and guardrails.is_about_arrival(text):
            # an 'on time' claim or a plain question: the model may call declare_eta with the ETA on file (ignored: not the driver's words) or no tool at all, so no sentence was produced.
            # If a fresh position says the truck is much later than the ETA on file, the driver is told; the ETA on file is NOT changed here (only the driver's own claim or delay moves it)
            try:
                note = tracking_note(conn, driver_id, thread_id, now)
                if note and not re.search(r"about \d+ km", reply_text):
                    reply_text = reply_text.rstrip() + "\n\n" + note
            except sqlite3.Error as e:
                log.error("tracking note failed: %s", type(e).__name__)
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
            "SELECT 1 FROM driver_exceptions WHERE exception_status='ESCALATED' AND (thread_id=? OR (driver_id=? AND shipment_id IS NOT NULL AND shipment_id="
            "(SELECT shipment_id FROM chat_threads WHERE thread_id=?))) LIMIT 1", (thread_id, driver_id, thread_id)).fetchone():     # an open hand-off for this driver's shipment counts, even if a new thread was opened since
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
            if not degraded_reply:   # a code-only reply does not mention the notices: leave them for the next full reply
                chat_store.mark_notices_read(conn, shown_notices)
        except sqlite3.Error as e:
            log.error("could not mark notices read: %s", type(e).__name__)
    try:   # facts for the screen, read from the database (never from the reply text); a failure here must not lose the reply
        facts = ui_state.structured(conn, driver_id, thread_id, now, opts_before)
    except sqlite3.Error as e:
        log.error("could not read screen state: %s", type(e).__name__)
        facts = {"options": [], "hold": None}
    return {"thread_id": thread_id, "status": status, "reply": reply_text, "tools": names, **facts}
