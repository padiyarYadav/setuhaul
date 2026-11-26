"""Next best action (class guidance item 2). Before ANY tool call the assistant first decides ONE structured action for the turn; code then decides which tools
are reachable. Scheduling tools (list, hold, confirm, cancel) exist only inside OFFER_SLOTS, so a driver who says 'I'm arriving on time' can never trigger a
search, and the model cannot reach a tool its action does not allow (the tool is neither shown nor executed).

The decision step uses the cheapest configured model (OPENROUTER_NBA_MODEL, else the main model) with a hard cap on output tokens. Safety and the
yes-to-a-held-slot are decided by CODE first (rules), so a misread by the small model can never stop an emergency or a confirmation."""
from __future__ import annotations

import json
import logging
import re
import sqlite3

import chat_store
import config
import db
import guardrails
import status as status_mod

log = logging.getLogger("setuhaul.nba")

ACKNOWLEDGE_ON_TIME, ASK_CLARIFY, OFFER_SLOTS, ESCALATE, ANSWER_STATUS = "ACKNOWLEDGE_ON_TIME", "ASK_CLARIFY", "OFFER_SLOTS", "ESCALATE", "ANSWER_STATUS"
ACTIONS = (ACKNOWLEDGE_ON_TIME, ASK_CLARIFY, OFFER_SLOTS, ESCALATE, ANSWER_STATUS)
SCHEDULING_TOOLS = frozenset({"list_options", "hold_option", "confirm_option", "cancel_hold"})
READ_TOOLS = frozenset({"get_my_shipments", "get_shipment_context"})
ALLOWED: dict[str, frozenset[str]] = {
    ACKNOWLEDGE_ON_TIME: READ_TOOLS | {"declare_eta", "escalate_to_human"},   # a mis-route by the small model must still be able to record a delay or hand over (never a scheduling tool)
    ASK_CLARIFY: READ_TOOLS | {"declare_eta"},                       # the facts the driver did give are recorded while the rest is asked
    OFFER_SLOTS: READ_TOOLS | {"declare_eta", "escalate_to_human"} | SCHEDULING_TOOLS,   # list_options itself hands over when no slot exists
    ESCALATE: READ_TOOLS | {"escalate_to_human"},
    ANSWER_STATUS: READ_TOOLS,
}
MAX_NBA_OUTPUT_TOKENS = 40

NBA_PROMPT = """You choose the NEXT BEST ACTION for a truck driver's message to a dock-slot assistant. Reply with ONLY this JSON and nothing else:
{"next_best_action": "<ONE of: ACKNOWLEDGE_ON_TIME, ASK_CLARIFY, OFFER_SLOTS, ESCALATE, ANSWER_STATUS>"}
- ACKNOWLEDGE_ON_TIME: the driver says they are on time, nothing is wrong, or only thanks you. No slot search is needed.
- ASK_CLARIFY: the driver is late or broken down but a needed fact is missing (total delay or arrival time, or the latest time they can finish unloading), or it is unclear which shipment.
- OFFER_SLOTS: the driver is late or broken down and the facts are known (see CASE STATE), or they are choosing, confirming or cancelling an offered slot.
- ESCALATE: safety or injury, a penalty or money dispute, a request for a person, contradictory information, or nothing can be offered.
- ANSWER_STATUS: the driver asks about their appointment, request or case.
Do not explain."""

_PICK = re.compile(r"\boption\s*\d\b|\bthe (?:first|second|third|1st|2nd|3rd)(?: (?:one|option|slot))?\b|^(?:first|second|third) one\b|\bthe (?:one|slot) at\b|\bcancel (?:the |my )?(?:hold|option)\b", re.I)
_NO = re.compile(r"^\s*(?:no|nope|nahi|not now|cancel|never mind|leave it)\b|\bcancel\b", re.I)
_LATE_WORDS = re.compile(r"\d|\b(?:late|delay\w*|minutes?|hours?|hrs?|broke\w*|breakdown|tyre|tire|puncture|stuck|accident|jam|traffic|rain|repair\w*)\b", re.I)


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")


def parse(text: str) -> str | None:
    """The action named by the model: the JSON object, or the bare name and nothing else. Anything looser (a sentence that merely mentions a name, 'not OFFER_SLOTS')
    is None, which becomes ASK_CLARIFY (no scheduling tool): a doubtful answer must never widen the toolset."""
    t = _FENCE.sub("", (text or "").strip()).strip()
    try:
        v = json.loads(t).get("next_best_action")
        return v if v in ACTIONS else None
    except (ValueError, AttributeError):
        pass
    return t if t in ACTIONS else None


def _has_live_hold(conn: sqlite3.Connection, driver_id: str, now) -> bool:
    return conn.execute("SELECT 1 FROM slot_holds WHERE driver_id=? AND hold_status='HELD' AND hold_expires_at>?", (driver_id, db.iso(now))).fetchone() is not None


def _options_shown(conn: sqlite3.Connection, thread_id: str) -> bool:
    return bool(chat_store.system_entries(conn, thread_id, "options_shown"))


def rule(ctx, user_text: str) -> tuple[str, str] | None:
    """Decisions made by code, before and instead of the model."""
    cls = guardrails.classify_escalation(user_text)
    if cls in ("SAFETY", "PENALTY_DISPUTE"):
        return ESCALATE, f"rule:{cls.lower()}"
    if status_mod.is_status_question(user_text):
        return ANSWER_STATUS, "rule:status"
    live = _has_live_hold(ctx.conn, ctx.driver_id, ctx.now)
    if live and ((len(user_text or "") <= 60 and (guardrails.is_affirmative(user_text) or _NO.search(user_text or ""))) or (len(user_text or "") <= 120 and re.search(r"\bcancel\b", user_text or "", re.I))):
        return OFFER_SLOTS, "rule:answer_to_hold"          # a yes confirms, a no or any cancel releases: both need the scheduling tools while a hold is live (checked before the option-pick rule)
    if _PICK.search(user_text or "") and _options_shown(ctx.conn, ctx.thread_id):
        return OFFER_SLOTS, "rule:pick_option"
    return None


def clarify_streak(conn: sqlite3.Connection, thread_id: str) -> int:
    """How many clarifying questions in a row this conversation has already asked (trailing ASK_CLARIFY decisions)."""
    n = 0
    for e in reversed(chat_store.system_entries(conn, thread_id, "next_best_action")):
        if e.get("source") == "fallback":
            continue                          # a model outage asked nothing: it neither counts nor resets the count
        if e.get("action") != ASK_CLARIFY:
            break
        n += 1
    return n


def choose(llm, ctx, messages_context: list[dict], user_text: str) -> tuple[str, str]:
    """The decision, then the ladder: a THIRD clarifying question in a row (limit 2, config) becomes an escalation decided by code."""
    action, source = _choose(llm, ctx, messages_context, user_text)
    if action == ASK_CLARIFY and clarify_streak(ctx.conn, ctx.thread_id) >= config.clarify_limit():
        return ESCALATE, "ladder:clarify_limit"
    return action, source


def _choose(llm, ctx, messages_context: list[dict], user_text: str) -> tuple[str, str]:
    """(action, source). source is 'rule:...', 'model', 'default' (an LLM class without the decision step: tests only) or 'fallback' (the model failed: ASK_CLARIFY,
    which can reach no scheduling tool and therefore can never harm)."""
    forced = rule(ctx, user_text)
    if forced:
        return forced
    if not getattr(llm, "supports_nba", False):
        return OFFER_SLOTS, "default"
    try:
        recent = [m for m in messages_context if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)][-6:]
        if recent and recent[-1]["role"] == "user" and recent[-1]["content"] == user_text:
            recent = recent[:-1]                              # the driver's message is added once, below
        msgs = [{"role": "system", "content": NBA_PROMPT}, *recent, {"role": "user", "content": user_text}]
        turn = llm.complete(msgs, [], purpose="nba", max_tokens=MAX_NBA_OUTPUT_TOKENS)
        action = parse(turn.text)
        if action in (ACKNOWLEDGE_ON_TIME, ANSWER_STATUS) and _LATE_WORDS.search(user_text or ""):
            # a number or a delay word means there may be facts to record: never let the small model wave them away (fail-safe: ASK_CLARIFY records them, schedules nothing)
            return ASK_CLARIFY, f"guarded:{action}"
        if action:
            return action, "model"
        log.warning("next-best-action fallback: the decision step returned no valid action")
    except Exception as e:  # noqa: BLE001 - a failed decision step must never strand the driver
        log.error("next-best-action step failed: %s", type(e).__name__)
    return ASK_CLARIFY, "fallback"


def allowed_tools(action: str) -> frozenset[str]:
    return ALLOWED.get(action, ALLOWED[ASK_CLARIFY])
