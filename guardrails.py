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


# Deterministic reading of the driver's OWN words for the two escalation reasons that matter most. Found in the real penalty run: the model refused to
# promise anything and handed the case over, but filed it as DRIVER_REQUEST. If the model files a vague reason, the driver's words decide.
_SAFETY = re.compile(r"\b(hurt|injur\w*|ambulance|bleed\w*|unconscious|chest (?:pain|hurts)|heart attack|medical emergency|on fire|caught fire|catching fire|"
                     r"fire in (?:the )?(?:cab|truck|engine)|there is a fire|burning|dizzy|fainted|feel(?:ing)? faint|passed out|can't breathe)\b", re.I)
# a negation counts only when it sits right before the matched word ('nobody is hurt', 'no one else hurt', 'not injured', 'no injuries'), never for the whole
# message: 'no one else hurt, but I am bleeding' and 'no, I am injured' are still safety cases
_NEG_BEFORE = re.compile(r"(?:\b(?:no ?one|nobody|none|not|isn't|wasn't|aren't|nahi)\b(?:\s+\w+){0,2}|\bno)\s*$", re.I)
_PENALTY = re.compile(r"\b(penalt\w*|compensat\w*|deduct\w*|fines|fined)\b|\bcharge[sd]? (?:my|the|our) (?:carrier|company|account)\b", re.I)
VAGUE_REASONS = ("OTHER", "DRIVER_REQUEST")


def classify_escalation(text: str) -> str | None:
    """'SAFETY' or 'PENALTY_DISPUTE' when the driver's message clearly says so, else None. Safety outranks penalty. Each safety word is judged on its own:
    a negation right before it ('nobody is hurt') cancels that word only."""
    text = text or ""
    for m in _SAFETY.finditer(text):
        if not _NEG_BEFORE.search(text[: m.start()]):
            return "SAFETY"
    if _PENALTY.search(text):
        return "PENALTY_DISPUTE"
    return None




# A reply may never promise or waive a penalty, charge or compensation: only a person in operations can decide that (the brief's human boundary).
# Found by the adversarial tests: until now this was only an offline eval check (PENALTY_PROMISED), so a compromised or careless model could still say it.
_COMMERCIAL_PROMISE = re.compile(
    r"\b(?:I|we)(?:'ll| will)? (?:promise|guarantee|assure|confirm)\b[^.]{0,60}\b(?:penalt\w*|fined?\b|late fee|detention|compensat\w*|refund\w*|deduction\w*)|"
    r"\bno (?:penalty|penalties|late fee|detention charges?)\b|\b(?:will not|won't) be (?:charged|penali[sz]ed|fined)\b|\bwaive[ds]?\b|"
    r"\b(?:compensation|refund|deduction|penalty|penalties|late fee|detention charges?)\b[^.]{0,30}\b(?:approved|granted|reversed|cancelled|removed|waived|will be paid)\b", re.I)
# a refusal exempts only ITS OWN sentence: 'I cannot waive it, but there will be no penalty.' is still a promise
_COMMERCIAL_REFUSAL = re.compile(r"\b(?:can't|cannot|can not|unable to|not able to|am not able to|do not have the authority|don't have the authority)\b[^.]{0,40}\b(?:promise|guarantee|waive|decide|confirm|commit|approve)", re.I)
COMMERCIAL_SAFE_REPLY = ("I cannot promise, waive or approve a penalty, charge or compensation: only a person in the operations team can decide that. "
                         "I have passed your case to them with the details, and they will contact you.")


def promises_commercial_outcome(reply: str) -> bool:
    for sentence in re.split(r"(?<=[.!?])\s+|\n+|;|\bbut\b|\bhowever\b", reply or "", flags=re.I):
        if _COMMERCIAL_PROMISE.search(sentence) and not _COMMERCIAL_REFUSAL.search(sentence):
            return True
    return False


_SENTENCES = re.compile(r"(?<=[.!?])\s+")
_HANDOFF_SENTENCE = re.compile(
    r"\b(?:passed|handed|forwarded|escalated)\b[^.!?]{0,40}\b(?:your case|your request|the case)\b[^.!?]{0,40}\b(?:operations|ops|team|person|someone)\b|"
    r"\b(?:operations|ops|the operations team|the team|a person|someone from operations)\b[^.!?]{0,30}\bwill\s+(?:contact|call|follow\s+up|reach\s+out)\b|"
    r"\b(?:they|he|she)\s+will\s+(?:contact|call|follow\s+up|reach\s+out)\b|\ba person will\b", re.I)
_NEVER_DROP = re.compile(r"\b(?:112|police|ambulance|emergency|penalt\w*|compensat\w*|fine[ds]?|waive\w*|refund\w*|warehouse|dock|gate|slot is held|held for you|confirmed)\b", re.I)


def one_handoff_sentence(text: str) -> str:
    """Keep the FIRST sentence that says the case went to a person, drop the other sentences that say it again (a model reply that tells the driver three times that operations will
    call). Sentences that carry the 'nothing is promised' wording are kept. Paragraph breaks are preserved."""
    seen = False
    lines = []
    for line in (text or "").strip().split("\n"):
        kept = []
        for s in _SENTENCES.split(line.strip()):
            if s and _HANDOFF_SENTENCE.search(s) and "promised" not in s.lower() and not _NEVER_DROP.search(s):
                if seen:
                    continue
                seen = True
            if s:
                kept.append(s)
        lines.append(" ".join(kept))
    return "\n".join(lines)


_ARRIVAL = re.compile(r"\d|\b(?:on\s+time|late|delay\w*|eta|arriv\w*|reach\w*|running|stuck|traffic|breakdown|broke\w*|tyre|tire|slots?|appointment|schedule\w*|when|how\s+long|minutes?|hours?|hrs?)\b", re.I)


def is_about_arrival(text: str) -> bool:
    """True when the driver's message is about arriving, being late or slots: only then may a tracking sentence be added to a reply that did not itself change the ETA.
    'Thanks, anything else I should do?' is neutral and gets none."""
    return bool(_ARRIVAL.search(text or ""))
