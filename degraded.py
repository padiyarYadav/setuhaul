"""Degraded mode: the assistant WITHOUT the model (not configured, an outage, a spent token budget). A model outage must not look like a dead app, and the paths that never needed
the model must keep working. Code only, no wording from a model, every sentence built from a tool result:

  safety words            -> a SAFETY hand-off (CRITICAL) and the 112 message
  penalty / compensation  -> a PENALTY_DISPUTE hand-off and the fixed reply that nothing is promised
  'yes' to a live hold    -> confirm_option (the request goes to the facility, or books directly at our own facility)
  'no' / 'cancel' on one  -> cancel_hold
  'option 2' after a list -> hold_option
Anything else cannot be answered without the model: the caller makes a hand-off with the driver's own words so a person can reply, and the driver is told so (service.py).
(The status question never needed the model either: it is answered from the records before the model is asked.)"""
from __future__ import annotations

import re

import capacity as cap
import chat_store
import guardrails
import nba
import redact
import scheduler as sc
import tools

_ORD = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3}
# a pick is ONLY a short message that is nothing but the pick: "2", "option 2", "the second one", "option 2 please". "wait a second", "no, option 2 is bad", "option 1 yes" are not picks.
_ON_TIME = re.compile(r"\b(?:on\s+time|on\s+schedule|no\s+delays?|no\s+changes?(?:\s+needed)?)\b", re.I)
_PICK_NUM = re.compile(r"^\s*(?:option\s*)?([1-5])\s*(?:please|pls)?\s*[.!]?\s*$", re.I)
_PICK_ORD = re.compile(r"^\s*(?:the\s+)?(first|second|third|1st|2nd|3rd)(?:\s+(?:one|option|slot))?\s*(?:please|pls)?\s*[.!]?\s*$", re.I)
SAFETY_TEXT = tools.SAFETY_MESSAGE
PENALTY_TEXT = guardrails.COMMERCIAL_SAFE_REPLY


def _hm(ts) -> str:
    return sc._dt(ts).strftime("%H:%M")


def _slot(o: dict) -> str:
    return f"Dock {o.get('dock')}, {_hm(o['start'])} to {_hm(o['end'])}"


def _alternatives(r: dict) -> str:
    alts = r.get("alternatives") or []
    if not alts:
        return "Please tell me again how late you are and I will look for options."
    return "That option is no longer available. Here are new options:\n" + "\n".join(f"{i}. {_slot(a)}" for i, a in enumerate(alts, 1)) + "\nWhich one would you like?"


def _shipment_of_offer(ctx: tools.ToolContext) -> str | None:
    entries = chat_store.system_entries(ctx.conn, ctx.thread_id, "options_shown")
    return entries[-1].get("shipment") if entries else None


def _live_hold_shipment(ctx: tools.ToolContext) -> str | None:
    r = ctx.conn.execute("SELECT shipment_id FROM slot_holds WHERE driver_id=? AND hold_status='HELD' AND hold_expires_at>? ORDER BY rowid DESC LIMIT 1", (ctx.driver_id, ctx.now.isoformat(timespec='seconds'))).fetchone()
    return r["shipment_id"] if r else None


_NEGATED = re.compile(r"\b(?:not|never|cannot|can't|won't|wont|isn't|aren't|wasn't|n't)\b.{0,20}\bon\s+(?:time|schedule)\b|\b(?:can|could|may|might)\s+(?:not|no)\b", re.I)
_ASKS = re.compile(r"\b(?:slot|slots|later|after|earlier|before|reschedul\w*|change\s+my|dock|appointment|but|however|except|although)\b|\?", re.I)


def _is_plain_on_time(text: str | None) -> bool:
    """Only a message that says nothing but 'I am on time / no changes': any negation ('not on time', 'won't be on time'), delay word, number, request about slots, or 'but' goes to the model."""
    t = text or ""
    return bool(t) and len(t) <= 120 and bool(_ON_TIME.search(t)) and not (nba._LATE_WORDS.search(t) or _NEGATED.search(t) or _ASKS.search(t))


def handle(ctx: tools.ToolContext, text: str) -> tuple[str, list[dict]] | None:
    """(reply, tool trace) for a message the code can answer alone, else None."""
    cls = guardrails.classify_escalation(text)
    trace: list[dict] = []

    def call(name, **args):
        res = tools.call_tool(ctx, name, args)
        trace.append({"name": name, "args": args, "result": res, "by": "degraded"})
        return res

    if cls == "SAFETY":
        call("escalate_to_human", reason_code="SAFETY", shipment_id=None, summary="Safety words in the driver's message while the assistant was unavailable: " + redact.mask_phones_in_text(text)[:200])
        return SAFETY_TEXT, trace
    if cls == "PENALTY_DISPUTE":
        call("escalate_to_human", reason_code="PENALTY_DISPUTE", shipment_id=None, summary="Penalty or compensation raised while the assistant was unavailable: " + redact.mask_phones_in_text(text)[:200])
        return PENALTY_TEXT, trace
    if _is_plain_on_time(text) and not _live_hold_shipment(ctx):
        # 'I am arriving on time' with no model: acknowledged in code, with the tracking cross-check (the same code path as the model-on reply: tools.focus_tracking_note)
        note = tools.focus_tracking_note(ctx.conn, ctx.driver_id, ctx.thread_id, ctx.now)
        trace.append({"name": "ack_on_time", "args": {}, "result": {"tracking_note": bool(note)}, "by": "degraded"})
        return "Thanks, noted. " + (note if note else "Your arrival time on file is unchanged."), trace
    return actions(ctx, text, call, trace)


def hold_actions(ctx: tools.ToolContext, text: str) -> tuple[str, list[dict]] | None:
    """A pick of one of the options just shown ('Option 2', 'the second one'), answered by CODE first (the model is not asked): the screen's Select button must not depend on a model turn
    (found in a manual test: the first Select after a cancel failed with 'I have not been able to hold a slot'). Yes and no still go through the model."""
    if _live_hold_shipment(ctx) or not (re.search(r"\boption\b", text or "", re.I) and _PICK_NUM.match(text or "") or _PICK_ORD.match(text or "")):
        return None      # a bare digit ('2' as an answer to 'how many hours late?') is never a pick here: the screen sends 'Option N'; the model path still handles the rest
    trace: list[dict] = []

    def call(name, **args):
        res = tools.call_tool(ctx, name, args)
        trace.append({"name": name, "args": args, "result": res, "by": "code"})
        return res

    return actions(ctx, text, call, trace)


def actions(ctx, text, call, trace):
    held = _live_hold_shipment(ctx)
    if held and (guardrails.is_affirmative(text) and len(text) <= 60):
        r = call("confirm_option", shipment_id=held)
        if r.get("ok") and r.get("status") == "CONFIRMED":
            return f"Booked: {_slot(r['option'])}. This is our own facility, so no warehouse confirmation is needed.", trace
        if r.get("ok"):
            return f"Your request for {_slot(r['option'])} has been sent to the warehouse. It is not confirmed until the warehouse confirms.", trace
        return _alternatives(r) if r.get("alternatives") else ("I could not confirm that: " + str(r.get("error") or "the option changed") + " Please tell me again how late you are."), trace
    if held and ((nba._NO.search(text or "") and len(text) <= 60) or (re.search(r"\bcancel\b", text, re.I) and len(text) <= 120)):
        call("cancel_hold", shipment_id=held)
        return "I have released the slot that was held for you. Tell me if you want other options.", trace
    m = _PICK_NUM.match(text or "") or _PICK_ORD.match(text or "")
    offered = _shipment_of_offer(ctx)
    if m and offered and not held and len(text) <= 40 and "?" not in text:
        n = int(m.group(1)) if m.group(1).isdigit() else _ORD[m.group(1).lower()]
        r = call("hold_option", shipment_id=offered, option_number=n)
        if r.get("ok"):
            return f"Option {n} ({_slot(r['option'])}) is now held for you for {int(cap.hold_ttl().total_seconds() // 60)} minutes. Please reply YES to confirm.", trace
        return (_alternatives(r) if r.get("alternatives") else "I could not hold that option. Please choose a number from the list I showed you."), trace
    return None
