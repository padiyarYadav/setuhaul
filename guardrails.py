"""Deterministic guardrails (code, not prompt). More are added in the guardrails/evals slice, each from a REAL failure.

is_affirmative: a booking request may only follow a clear yes in the driver's CURRENT message. Deliberately conservative:
it errs towards NOT confirming (the assistant simply asks again), because a missed yes costs one extra message while a
wrong yes sends a slot request to the warehouse the driver never agreed to. Found by code review/threat modelling, not yet
by a trace: say so honestly in the failure story."""
import re

YES = {"yes", "yeah", "yep", "yup", "ya", "yess", "ok", "okay", "okey", "sure", "confirm", "confirmed", "book", "done", "fine",
       "haan", "han", "haa", "ji", "theek", "thik", "accha", "achha", "kardo", "हाँ", "हां", "ठीक", "ओके", "जी", "बुक"}
YES_PHRASES = ("go ahead", "kar do", "that works", "sounds good", "book it", "do it", "theek hai", "thik hai", "ठीक है", "कर दो")
NO = {"no", "not", "dont", "don't", "nahi", "nahin", "never", "cancel", "wait", "stop", "later", "instead", "but", "however",
      "or", "nope", "नहीं", "नही", "रुको", "लेकिन"}


def is_affirmative(text: str) -> bool:
    t = re.sub(r"\s+", " ", (text or "").lower()).strip()
    if not t or len(t) > 160 or "?" in t or "？" in t:      # a question or a long message is not a plain yes
        return False
    words = set(re.findall(r"[\w']+", t))
    if words & NO:
        return False
    return bool(words & YES) or any(p in t for p in YES_PHRASES)


# A reply that PROMISES a person will follow up must be backed by a real hand-off record. Found in the first real ladder run (L6): the
# model told the driver 'I will escalate this to a human, someone will contact you' but never called escalate_to_human.
_PROMISE = re.compile(
    r"\b(hand(?:ed|ing)?|pass(?:ed|ing)?|forward(?:ed|ing)?|refer(?:red|ring)?)\b[^.]{0,30}\b(?:to|on to)\b[^.]{0,25}\b(?:team|person|human|operations|ops|planner|coordinator|someone)\b"
    r"|\b(?:person|human|someone|team|operations|ops|planner|coordinator)\b[^.]{0,50}\b(?:will|shall|is going to)\b[^.]{0,30}\b(?:contact|call|follow|reach|get back|help|assist)\b"
    r"|\bI(?:'ll| will| am going to)\b[^.]{0,20}\b(?:escalate|contact|call|alert|notify|inform)\b[^.]{0,25}\b(?:team|person|human|operations|ops|planner|coordinator|someone|them)\b"
    r"|\b(?:I(?:'ll| will| am going to)|have|has|we(?:'ll| will)) escalat\w*|\bescalat(?:ed|ing) (?:this|your|the)\b", re.I)
_NEGATED = re.compile(r"\b(no need to|not|n't|never|without|don't need to) (?:\w+ ){0,2}(?:escalat|contact|call|follow)", re.I)


def promises_handoff(reply: str) -> bool:
    """True when the reply promises that a person will take over. Deliberately NOT triggered by 'the warehouse will contact you to
    confirm' (that is the normal booking flow) or by a negation such as 'no need to escalate'."""
    reply = reply or ""
    return bool(_PROMISE.search(reply)) and not _NEGATED.search(reply)


_TIME_24 = re.compile(r"(?<![\d:.])([01]?\d|2[0-3]):([0-5]\d)\s*(am|pm)?\b", re.I)
_TIME_12 = re.compile(r"(?<![\d:.])(1[0-2]|0?[1-9])\s*(am|pm)\b", re.I)
_TIME_DOT = re.compile(r"(?<![\d:.])(1[0-2]|0?[1-9])\.([0-5]\d)\s*(am|pm)\b", re.I)
_BAJE = re.compile(r"(?<![\d:.])(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*baje\b", re.I)


def minutes_in(text: str) -> set[int]:
    """Every clock time in `text` as minutes since midnight (24h and am/pm forms)."""
    out = set()
    for h, m, ap in _TIME_24.findall(text or ""):
        h = int(h)
        if ap:
            h = (h % 12) + (12 if ap.lower() == "pm" else 0)
        out.add(h * 60 + int(m))
    for h, ap in _TIME_12.findall(text or ""):
        out.add((int(h) % 12 + (12 if ap.lower() == "pm" else 0)) * 60)
    for h, m, ap in _TIME_DOT.findall(text or ""):
        out.add((int(h) % 12 + (12 if ap.lower() == "pm" else 0)) * 60 + int(m))
    for h, m in _BAJE.findall(text or ""):           # '7 baje' has no am/pm: accept both readings
        out |= {(int(h) % 12) * 60 + int(m or 0), (int(h) % 12 + 12) * 60 + int(m or 0)}
    low = (text or "").lower()
    if re.search(r"\bnoon\b|\bdopahar\b", low):
        out.add(12 * 60)
    if re.search(r"\bmidnight\b", low):
        out.add(0)
    return out
