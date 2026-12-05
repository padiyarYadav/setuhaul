"""Conversation memory and audit log on the supplied chat_threads / chat_messages tables (no schema change).
Duplicate or replayed driver messages are detected by external_message_id inside one BEGIN IMMEDIATE transaction."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime

import db

LIVE = ("OPEN", "WAITING_FOR_DRIVER", "WAITING_FOR_WAREHOUSE")


def _ts(dt: datetime) -> str:
    return db.iso(dt)


def _open_thread_tx(conn: sqlite3.Connection, driver_id: str, now: datetime, session_id: str | None = None, trip_id: str | None = None) -> str:
    """The driver's live thread, or a new one. Caller owns the transaction.
    Without a session (scripts, tests, the supplied history): the driver's newest live thread, as before.
    With a session: ONE conversation per (session, trip). A live thread of this session for this trip is continued; with no trip known yet the session's newest
    live thread is continued; a live thread with no session (the supplied history) is adopted once and stamped with this session; otherwise a new thread is made."""
    live = conn.execute(f"SELECT thread_id, shipment_id, session_id FROM chat_threads WHERE driver_id=? AND thread_status IN ({','.join('?' * len(LIVE))}) "
                        "ORDER BY opened_at DESC, rowid DESC", (driver_id, *LIVE)).fetchall()
    if session_id is None:   # legacy (no session): only threads that belong to no session, so a login session's conversation is never mixed into it
        legacy = next((r for r in live if r["session_id"] is None), None)
        if legacy is not None:
            return legacy["thread_id"]
    else:
        mine = [r for r in live if r["session_id"] == session_id]
        pick = None
        if trip_id:
            pick = next((r for r in mine if r["shipment_id"] == trip_id), None) or next((r for r in mine if r["shipment_id"] is None), None)
        elif mine:
            pick = mine[0]
        if pick is None:   # adopt a thread that belongs to no session (the supplied chat history), if it is about this trip or about none yet
            pick = next((r for r in live if r["session_id"] is None and (trip_id is None or r["shipment_id"] in (None, trip_id))), None)
        if pick is not None:
            conn.execute("UPDATE chat_threads SET session_id=COALESCE(session_id, ?), shipment_id=COALESCE(shipment_id, ?) WHERE thread_id=?", (session_id, trip_id, pick["thread_id"]))
            return pick["thread_id"]
    tid = f"THR-{uuid.uuid4().hex[:10]}"
    conn.execute("INSERT INTO chat_threads(thread_id,driver_id,shipment_id,opened_at,thread_status,thread_intent,session_id) "
                 "VALUES (?,?,?,?, 'OPEN','UNKNOWN',?)", (tid, driver_id, trip_id, _ts(now), session_id))
    return tid


def open_thread(conn: sqlite3.Connection, driver_id: str, now: datetime) -> str:
    with db.immediate(conn):
        return _open_thread_tx(conn, driver_id, now)


def add_message(conn, thread_id: str, sender_type: str, text: str, now: datetime, *, sender_ref: str | None = None,
                external_id: str | None = None, intent: str | None = None) -> str:
    mid = f"MSG-{uuid.uuid4().hex[:12]}"
    conn.execute("INSERT INTO chat_messages(chat_message_id,thread_id,sender_type,sender_reference,message_text,message_ts,"
                 "external_message_id,parsed_intent) VALUES (?,?,?,?,?,?,?,?)",
                 (mid, thread_id, sender_type, sender_ref, text, _ts(now), external_id, intent))
    return mid


def claim_driver_message(conn, driver_id: str, text: str, external_id: str | None, now: datetime, *,
                         stale_after_s: int = 120, stale_reply: str | None = None, session_id: str | None = None, trip_id: str | None = None):
    """('new', thread_id, message_id) or ('duplicate', thread_id, stored_reply_or_None).
    One transaction, so two copies cannot both be 'new'. Duplicates are found across ALL of this driver's threads (an
    escalation closes the live thread, but a retry of the same message must still be recognised) and the reply is looked up
    by the id of the message it answers, so two in-flight messages can never swap replies."""
    with db.immediate(conn):
        if external_id:
            prior = conn.execute(
                "SELECT m.thread_id, m.chat_message_id, m.message_ts FROM chat_messages m JOIN chat_threads t ON t.thread_id=m.thread_id "
                "WHERE t.driver_id=? AND m.sender_type='DRIVER' AND m.external_message_id=? ORDER BY m.rowid LIMIT 1",
                (driver_id, external_id)).fetchone()
            if prior:
                rep = conn.execute("SELECT message_text FROM chat_messages WHERE sender_type='AGENT' AND sender_reference=?",
                                   (f"reply-to:{prior['chat_message_id']}",)).fetchone()
                if rep is None and stale_reply and (now - datetime.fromisoformat(prior["message_ts"])).total_seconds() > stale_after_s:
                    # the first attempt died before replying (crash, restart): give it the safe reply so retries recover
                    add_message(conn, prior["thread_id"], "AGENT", stale_reply, now, sender_ref=f"reply-to:{prior['chat_message_id']}")
                    return "duplicate", prior["thread_id"], stale_reply
                return "duplicate", prior["thread_id"], (rep["message_text"] if rep else None)
        thread_id = _open_thread_tx(conn, driver_id, now, session_id, trip_id)
        return "new", thread_id, add_message(conn, thread_id, "DRIVER", text, now, sender_ref=driver_id, external_id=external_id)


def history(conn, thread_id: str, limit: int = 12) -> list[dict]:
    rows = conn.execute("SELECT sender_type, message_text FROM chat_messages WHERE thread_id=? AND sender_type IN ('DRIVER','AGENT') "
                        "ORDER BY rowid DESC LIMIT ?", (thread_id, limit)).fetchall()
    return [{"role": "user" if r["sender_type"] == "DRIVER" else "assistant", "content": r["message_text"]} for r in reversed(rows)]


def system_log(conn, thread_id: str, kind: str, payload: dict, now: datetime) -> None:
    add_message(conn, thread_id, "SYSTEM", f"{kind}:{json.dumps(payload, default=str, sort_keys=True)}", now)


def system_entries(conn, thread_id: str, kind: str) -> list[dict]:
    out = []
    for r in conn.execute("SELECT message_text FROM chat_messages WHERE thread_id=? AND sender_type='SYSTEM' AND message_text LIKE ? "
                          "ORDER BY rowid", (thread_id, f"{kind}:%")).fetchall():
        try:
            out.append(json.loads(r["message_text"][len(kind) + 1:]))
        except ValueError:
            pass
    return out


def set_thread(conn, thread_id: str, *, status: str | None = None, shipment_id: str | None = None, intent: str | None = None) -> None:
    if status:
        conn.execute("UPDATE chat_threads SET thread_status=? WHERE thread_id=?", (status, thread_id))
    if shipment_id:
        conn.execute("UPDATE chat_threads SET shipment_id=? WHERE thread_id=? AND shipment_id IS NULL", (shipment_id, thread_id))
    if intent:
        conn.execute("UPDATE chat_threads SET thread_intent=? WHERE thread_id=?", (intent, thread_id))


# ---- notices to the driver (warehouse answers, operations messages, lapsed requests) -------------------------------------------
# Stored as chat messages with parsed_intent NOTICE (unread) / NOTICE_READ. There is no push channel (WhatsApp/SMS) yet: the assistant tells the
# driver at the start of their next reply (case state), and each notice is marked read once that reply is stored.
def clean_notice(text: str, limit: int = 200) -> str:
    """Notice text reaches the model prompt, so it is stripped of control characters, flattened to one line and capped."""
    import re
    return re.sub(r"[\x00-\x1f\x7f]+", " ", text or "").strip()[:limit]


def notify(conn, driver_id: str, text: str, now: datetime, sender: str = "WAREHOUSE") -> str:
    if sender not in ("WAREHOUSE", "OPERATIONS", "SYSTEM"):
        raise ValueError("bad sender")
    with db.immediate(conn):
        thread_id = _open_thread_tx(conn, driver_id, now)
        return add_message(conn, thread_id, sender, clean_notice(text), now, sender_ref=sender.lower(), intent="NOTICE")


def unread_notices(conn, driver_id: str) -> list[dict]:
    rows = conn.execute("SELECT m.chat_message_id AS id, m.sender_type AS sender, m.message_text AS text FROM chat_messages m "
                        "JOIN chat_threads t ON t.thread_id=m.thread_id WHERE t.driver_id=? AND m.parsed_intent='NOTICE' ORDER BY m.rowid LIMIT 5", (driver_id,)).fetchall()
    return [dict(r) for r in rows]


def mark_notices_read(conn, ids: list[str]) -> None:
    if not ids:
        return
    with db.immediate(conn):
        conn.execute(f"UPDATE chat_messages SET parsed_intent='NOTICE_READ' WHERE parsed_intent='NOTICE' AND chat_message_id IN ({','.join('?' * len(ids))})", ids)


def screen_notices(conn, driver_id: str) -> list[dict]:
    """Unread notices for the driver SCREEN (polled). Same rows the chat turn reads; nothing is marked read here (the screen acknowledges after it has drawn them)."""
    return unread_notices(conn, driver_id)


def ack_notices(conn, driver_id: str, ids: list[str]) -> int:
    """Mark notices read, only if they belong to this driver's threads (an id that is not theirs changes nothing)."""
    ids = [i for i in ids if isinstance(i, str)][:20]
    if not ids:
        return 0
    n = 0
    with db.immediate(conn):
        for i in ids:   # one constant statement per id (at most 20): no SQL is built from input
            n += conn.execute("UPDATE chat_messages SET parsed_intent='NOTICE_READ' WHERE parsed_intent='NOTICE' AND chat_message_id=? "
                              "AND thread_id IN (SELECT thread_id FROM chat_threads WHERE driver_id=?)", (i, driver_id)).rowcount
    return n
