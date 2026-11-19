"""One chat turn: duplicate detection, thread, agent loop, persistence. The driver id is an argument from the verified token.
A turn can never be left 'processing' forever: any failure stores a safe reply (and tries to hand the case to a human)."""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime

import agent
import chat_store
import db
import tools
from llm import LLM

log = logging.getLogger("setuhaul.service")
PROCESSING = "Your earlier message is still being handled. Please wait a moment."


def handle_chat(conn: sqlite3.Connection, llm: LLM, driver_id: str, text: str, now: datetime,
                external_message_id: str | None = None) -> dict:
    state, thread_id, ref = chat_store.claim_driver_message(conn, driver_id, text, external_message_id, now,
                                                         stale_reply=agent.FALLBACK)
    if state == "duplicate":   # a replayed message never reaches the model or the tools a second time
        return {"thread_id": thread_id, "status": "duplicate" if ref else "processing", "reply": ref or PROCESSING, "tools": []}
    ctx = tools.ToolContext(conn=conn, driver_id=driver_id, now=now, thread_id=thread_id, message_id=ref,
                            turn_key=external_message_id or ref, user_text=text)
    status, names = "ok", []
    try:
        reply = agent.run_turn(llm, ctx, chat_store.history(conn, thread_id), text)
        reply_text, names = reply.text, [t["name"] for t in reply.tool_trace]
    except Exception as e:  # noqa: BLE001 - provider outage, database error, bug: never strand the driver
        log.error("agent turn failed: %s", type(e).__name__)   # the type only: no message text, no driver data
        status, reply_text = "error", agent.FALLBACK
        res = tools.call_tool(ctx, "escalate_to_human", {"reason_code": "OTHER", "summary": "The assistant had a technical problem."})
        if "error" in res:
            log.error("escalation after a failed turn also failed: %s", res["error"])
    for attempt in (1, 2):   # the reply row is what makes a retry recover: try twice before giving up
        try:
            with db.immediate(conn):
                chat_store.add_message(conn, thread_id, "AGENT", reply_text, now, sender_ref=f"reply-to:{ref}")
            break
        except sqlite3.Error as e:
            log.error("could not store the reply (attempt %d): %s", attempt, type(e).__name__)
    return {"thread_id": thread_id, "status": status, "reply": reply_text, "tools": names}
