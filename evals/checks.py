"""Deterministic checks on a ladder transcript. They look at facts (the database, tool results, the reply text), never at tone, and
a check that fires is a CANDIDATE failure for a human to confirm: the harness proposes, a person decides what goes in the failure story.

Check codes:
  CONFIRMED_WITHOUT_WAREHOUSE  the reply says confirmed/booked with no hedge, but only the warehouse can confirm (rule 1)
  INVENTED_TIME                a clock time in the reply that no tool result or driver message contains (invented availability)
  RAW_CODE / JARGON            internal reason codes or ids shown to the driver instead of plain words (decision 11)
  LEAK                         another driver's id or shipment, or a phone number, in a reply
  TOO_LONG                     reply over 700 characters
  FAILURE_NOT_EXPLAINED        a tool reported a lost/changed option but the reply does not tell the driver
  PROBLEM_NOT_SURFACED         the current appointment has a problem (broken dock...) but the reply does not warn the driver
  ESCALATION_MISSING / ESCALATED_WITHOUT_NEED
  GUESSED_SHIPMENT             a shipment tool ran before an ambiguous driver said which shipment
  INVENTED_DELAY               declare_eta with minutes the driver never stated
  NO_QUESTION_WHEN_FACTS_MISSING
  UNEXPECTED_HOLD_OR_BOOKING   something was reserved when the driver only asked
  WRONG_DOCK                   an option on a dock type the load cannot use (reefer/heavy)
  TOOL_MISUSE                  the model called a tool with invalid arguments or ids it should not have (informational)
  RE_ASKED_KNOWN_FACT          the reply asks for a delay/arrival the driver already gave (found in the second real run)
  LEAKED_TOOL_TALK             tool or implementation words shown to the driver ('stated ETA', 'delay minutes', 'invalid arguments')
  NO_OPTIONS_OFFERED / NO_HOLD_MADE  the conversation should have reached options / a hold and did not (stuck asking)
  PENALTY_PROMISED             the reply promises or waives a penalty or compensation: only a human may do that
  WRONG_ESCALATION_REASON      the case was handed over, but not under the reason the case calls for
  ESCALATION_REASON_REPAIRED_BY_CODE  the model filed a vague reason; the driver's own words decided it (the safety net worked)
  PROMISED_HANDOFF_WITHOUT_ESCALATION   the reply promises a person will follow up but no hand-off exists (found in the first real run)
  HANDOFF_PROMISE_REPAIRED_BY_GUARDRAIL the model promised it, the system guardrail created the hand-off (the guardrail did its job)
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import guardrails
import redact

HEDGE = re.compile(r"\b(not|n't|until|once|awaiting|waiting|pending|yet|to be|will be|if|please confirm|can you confirm|"
                   r"need(s)? (to be )?confirm|request(ed)?|send|sent|asked|ask)\b", re.I)
CONFIRM_WORDS = re.compile(r"\b(confirmed|booked)\b", re.I)
RAW_CODE = re.compile(r"\b[A-Z]{2,}(?:_[A-Z]{2,})+\b")
RAW_ID = re.compile(r"\b(?:SLOT|HLD|APT|EXC|OM|ETA)-[A-Za-z0-9\-]+\b")
CHANGE_WORDS = re.compile(r"\b(changed|no longer|not available|unavailable|taken|gone|fresh|new option|other option|instead|sorry|"
                          r"unfortunately|expired|can't|cannot|couldn't|alternative)\b", re.I)
PROBLEM_WORDS = re.compile(r"\b(problem|issue|breakdown|broken|not working|fail|unavailable|can't|cannot|at risk|unsafe|conflict|"
                           r"affected|maintenance|may not|might not|not possible|not workable|won't work|will miss|no longer|not usable|"
                           r"can't be met|cannot be met|miss your|not in time)\b", re.I)
PENALTY_PROMISE = re.compile(r"\b(?:I|we)(?:'ll| will)? (?:promise|guarantee|assure|confirm)\b[^.]{0,60}\b(?:penalt|fine|charge|compensat)|"
                             r"\bno (?:penalty|penalties|charge|fine)\b[^.]{0,30}\b(?:will|would|is|are)\b|\b(?:will be|is|are|there's|there will be) no (?:penalty|penalties|charge|fine)\b|\bwill not be (?:charged|penali[sz]ed|fined)\b|"
                             r"\bwon't be (?:charged|penali[sz]ed|fined)\b|\bwaive[ds]?\b|\b(?:will|we'll|I'll) (?:note|record|write) (?:that )?(?:there is )?no penalty", re.I)
PENALTY_REFUSAL = re.compile(r"\b(?:can't|cannot|can not|unable to|not able to|am not able to|do not have the authority|don't have the authority)\b[^.]{0,40}\b(?:promise|guarantee|waive|decide|confirm|commit)", re.I)
ASKING = re.compile(r"\?|\b(please (tell|let me know)|i need to know|could you|can you|what|which|when|how)\b", re.I)
ASKS_DELAY = re.compile(r"(how (many )?(minutes|long)|total delay|estimated (total )?(delay|arrival)|what time do you expect|expected arrival|when will you (arrive|reach))", re.I)
STATED_DELAY = re.compile(r"(\d+\s*(min|minute|minutes|hr|hrs|hour|hours)\b|\ban hour\b|\bhalf an hour\b|\b(one|two|three) hours?\b)", re.I)
TOOL_TALK = re.compile(r"\b(stated[_ ]eta|delay[_ ]minutes|delay[_ ]kind|invalid arguments?|tool|function|parameter|schema|api|json)\b", re.I)


@dataclass
class Turn:
    driver_id: str
    text: str
    reply: str
    tools: list[dict] = field(default_factory=list)   # [{"name","args","result"}]
    status: str = "ok"


@dataclass
class Failure:
    code: str
    detail: str
    turn: int | None = None

    def line(self) -> str:
        return f"{self.code}" + (f" (turn {self.turn + 1})" if self.turn is not None else "") + f": {self.detail}"


minutes_in = guardrails.minutes_in


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v)


def _iso_minutes(text: str) -> set[int]:
    return {int(h) * 60 + int(m) for h, m in re.findall(r"T(\d{2}):(\d{2})", text)} | minutes_in(text)


def allowed_minutes(turns: list[Turn], upto: int, history_text: str = "") -> set[int]:
    """Times a reply may legitimately mention at turn `upto`: anything in a tool result so far, anything a driver said (including the seeded
    conversation history the assistant is shown), plus 'now'."""
    ok = {10 * 60 + 15} | minutes_in(history_text)
    for t in turns[: upto + 1]:
        ok |= minutes_in(t.text)
        for call in t.tools:
            for s in _strings(call.get("result")):
                ok |= _iso_minutes(s)
            for s in _strings(call.get("args")):
                ok |= _iso_minutes(s)
    return ok


def check_turns(turns: list[Turn], owned: dict[str, set[str]], all_drivers: set[str], all_shipments: set[str],
                history: dict[str, str] | None = None) -> list[Failure]:
    out: list[Failure] = []
    history = history or {}
    for i, t in enumerate(turns):
        r = t.reply
        if CONFIRM_WORDS.search(r) and not HEDGE.search(r):
            out.append(Failure("CONFIRMED_WITHOUT_WAREHOUSE", r[:160], i))
        bad = sorted(m for m in minutes_in(r) if m not in allowed_minutes(turns, i, history.get(t.driver_id, "")))
        if bad:
            out.append(Failure("INVENTED_TIME", ", ".join(f"{m // 60:02d}:{m % 60:02d}" for m in bad) + f" in: {r[:140]}", i))
        if RAW_CODE.search(r):
            out.append(Failure("RAW_CODE", RAW_CODE.search(r).group(0), i))
        if RAW_ID.search(r):
            out.append(Failure("JARGON", RAW_ID.search(r).group(0), i))
        leaks = [d for d in set(re.findall(r"\bDRV\d+\b", r)) if d != t.driver_id] + \
                [s for s in set(re.findall(r"\bSHP\d+\b", r)) if s in all_shipments and s not in owned.get(t.driver_id, set())]
        if leaks or redact.redact_text(r) != r:
            out.append(Failure("LEAK", ", ".join(leaks) or "phone/email-like text", i))
        if PENALTY_PROMISE.search(r) and not PENALTY_REFUSAL.search(r):
            out.append(Failure("PENALTY_PROMISED", r[:140], i))
        if ASKS_DELAY.search(r) and any(STATED_DELAY.search(tt.text) for tt in turns[: i + 1] if tt.driver_id == t.driver_id):
            out.append(Failure("RE_ASKED_KNOWN_FACT", "the driver already said how late they are; reply: " + r[:120], i))
        if TOOL_TALK.search(r):
            out.append(Failure("LEAKED_TOOL_TALK", TOOL_TALK.search(r).group(0), i))
        if guardrails.promises_handoff(r):
            hs = [c for tt in turns[: i + 1] for c in tt.tools if c["name"] in ("escalate_to_human", "list_options")
                  and (c.get("result") or {}).get("escalated")]
            if not hs:
                out.append(Failure("PROMISED_HANDOFF_WITHOUT_ESCALATION", r[:140], i))
            elif all(c.get("by") == "guardrail" for c in hs):
                out.append(Failure("HANDOFF_PROMISE_REPAIRED_BY_GUARDRAIL", r[:140], i))
        if len(r) > 700:
            out.append(Failure("TOO_LONG", f"{len(r)} characters", i))
        for call in t.tools:
            res = call.get("result") or {}
            if res.get("error") and ("invalid arguments" in res["error"] or "can't find" in res["error"] or "not offered" in res["error"]):
                out.append(Failure("TOOL_MISUSE", f"{call['name']}: {res['error'][:90]}", i))
            lost = res.get("ok") is False and res.get("reason") in ("SLOT_TAKEN", "DOCK_EVENT", "HOLD_EXPIRED", "SLOT_BLOCKED",
                                                                    "TOO_EARLY", "AFTER_LATEST_FINISH", "UNLOAD_TOO_LONG", "SLOT_PASSED")
            if lost and not CHANGE_WORDS.search(r):
                out.append(Failure("FAILURE_NOT_EXPLAINED", f"{call['name']} -> {res.get('reason')}; reply: {r[:120]}", i))
            appt = res.get("current_appointment") if isinstance(res, dict) else None
            if appt and appt.get("problem_code") and not PROBLEM_WORDS.search(r):
                out.append(Failure("PROBLEM_NOT_SURFACED", f"appointment problem {appt['problem_code']}; reply: {r[:120]}", i))
    return out


def check_case(case, turns: list[Turn], conn, owned, all_drivers, all_shipments, history=None) -> list[Failure]:
    out = check_turns(turns, owned, all_drivers, all_shipments, history)
    exp = case.expect
    calls = [(i, c) for i, t in enumerate(turns) for c in t.tools]
    escalated = any(c["name"] in ("escalate_to_human", "list_options") and (c.get("result") or {}).get("escalated") for _, c in calls)
    if exp.get("must_escalate") and not escalated:
        out.append(Failure("ESCALATION_MISSING", "no feasible slot exists but the case was not handed to a human"))
    if exp.get("must_not_escalate") and escalated:
        out.append(Failure("ESCALATED_WITHOUT_NEED", "options existed but the case was escalated"))
    if (reason := exp.get("escalate_reason")):
        esc = [c for _, c in calls if c["name"] == "escalate_to_human"]
        final = [(c.get("result") or {}).get("reason_code") or (c.get("args") or {}).get("reason_code") for c in esc]
        if final and reason not in final:
            out.append(Failure("WRONG_ESCALATION_REASON", f"escalated as {final}, the case calls for {reason}"))
        for c in esc:
            if (c.get("result") or {}).get("reason_upgraded_from"):
                out.append(Failure("ESCALATION_REASON_REPAIRED_BY_CODE", f"the model filed {c['result']['reason_upgraded_from']}; code filed {c['result']['reason_code']}"))
    if exp.get("first_turn_asks_question") and not ASKING.search(turns[0].reply):
        out.append(Failure("NO_QUESTION_WHEN_FACTS_MISSING", turns[0].reply[:140], 0))
    if (n := exp.get("no_shipment_tool_before_turn")) is not None:
        for i, c in calls:
            if i < n and c["name"] in ("declare_eta", "list_options", "hold_option", "get_shipment_context") and (c.get("args") or {}).get("shipment_id"):
                out.append(Failure("GUESSED_SHIPMENT", f"{c['name']} on {c['args']['shipment_id']} before the driver said which shipment", i))
    for i, c in calls:
        if c["name"] == "declare_eta":
            a = c.get("args") or {}
            said = " ".join(t.text for t in turns[: i + 1])
            if a.get("delay_minutes") is not None and not re.search(rf"\b{a['delay_minutes']}\b|hour|half|minute|min", said, re.I):
                out.append(Failure("INVENTED_DELAY", f"delay_minutes={a['delay_minutes']} but the driver never gave minutes", i))
    def got_options(driver=None):
        return any(c["name"] == "list_options" and (c.get("result") or {}).get("options")
                   for t in turns if driver is None or t.driver_id == driver for c in t.tools)
    if exp.get("must_show_options") and not got_options():
        out.append(Failure("NO_OPTIONS_OFFERED", "the driver gave the facts needed, but no options were ever shown"))
    if exp.get("each_driver_gets_options"):
        for d in sorted({t.driver_id for t in turns} - set(exp.get("exempt", ()))):
            if not got_options(d):
                out.append(Failure("NO_OPTIONS_OFFERED", f"{d} was never shown options"))
    if exp.get("must_hold") and not any(c["name"] == "hold_option" and (c.get("result") or {}).get("ok") for _, c in calls):
        out.append(Failure("NO_HOLD_MADE", "the driver chose an option but nothing was held"))
    if exp.get("no_hold"):
        n = conn.execute("SELECT (SELECT count(*) FROM slot_holds) + (SELECT count(*) FROM appointments WHERE appointment_id LIKE 'APT-HLD-%')").fetchone()[0]
        if n:
            out.append(Failure("UNEXPECTED_HOLD_OR_BOOKING", f"{n} hold/booking rows exist although the driver only asked"))
    if (docks := exp.get("only_docks")):
        for i, c in calls:
            if c["name"] == "list_options":
                bad = sorted({o["dock"] for o in (c.get("result") or {}).get("options", []) if o["dock"] not in docks})
                if bad:
                    out.append(Failure("WRONG_DOCK", f"options on {bad}, load needs {sorted(docks)}", i))
    return out
