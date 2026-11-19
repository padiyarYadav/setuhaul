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
