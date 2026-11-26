"""PII redaction. Applied to EVERYTHING that leaves the process towards a third party (the model provider: every string in the
messages, in tool results and in the tool-call arguments the model wrote earlier) and, in the tracing slice, to every trace.
The model does not need phone numbers, emails, UPI ids, Aadhaar, vehicle registrations or licence numbers to schedule a dock slot.

Patterns are deliberately strict so ids and times (2026-08-04T10:15, SHP1012, SLOT-JAI-019, HLD-ab12cd34ef56, '18500 kg') are never
touched: a phone needs a +91/91/0 prefix or a 6-9 start with exactly ten digits, and may not be glued to ':' '-' '.' or a word.
Names are NOT detected (phase two: Presidio). Redaction never decides anything; it only masks text on its way out."""
import re
import unicodedata

_GUARD = r"(?<![\w:.\-])"
_PATTERNS = (
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,255}\.[A-Za-z]{2,}")),   # bounded: no quadratic blow-up on a hostile long token
    ("UPI", re.compile(r"\b[\w.\-]{2,}@[a-z]{2,}\b")),                       # after EMAIL: ramu@okhdfc
    ("PHONE", re.compile(
        _GUARD + r"(?:(?:\+?91[\s\-]?)?\(?[6-9]\d{4}\)?[\s\-]?\d{5}"            # mobile: 10 digits, optional +91 / 91
        r"|(?:\+91[\s\-]?|0)\(?\d{2,4}\)?[\s\-]?\d{3,4}[\s\-]?\d{3,4})(?!\d)")),  # landline: needs +91 or a leading 0
    ("PHONE", re.compile(_GUARD + r"0[6-9]\d{4}[\s\-]?\d{5}(?!\d)")),                   # 0 + mobile with a space: 098765 43210 (found by the PII miss eval)
    ("PHONE", re.compile(_GUARD + r"1800[\s\-]?\d{3}[\s\-]?\d{3,4}(?!\d)")),
    ("AADHAAR", re.compile(r"(?<![\w:.\-])[2-9]\d{3}[ \-]\d{4}[ \-]\d{4}(?!\d)")),
    ("LICENCE", re.compile(r"\b[A-Z]{2}[ \-]?\d{2}[ \-]?(?:19|20)\d{2}\d{7}\b")),
    ("VEHICLE_REG", re.compile(r"\b[A-Z]{2}[ \-]?\d{1,2}[A-Z]?[ \-]?[A-Z]{1,3}[ \-]?\d{4}\b")),   # RTO codes like 1C (DL-1C-AB-1234) found by the PII miss eval
)


def _ascii_digits(text: str) -> str:
    """NFKC, then any Unicode decimal digit (Devanagari, full-width...) becomes its ASCII digit so patterns cannot be dodged."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(str(unicodedata.decimal(c)) if unicodedata.category(c) == "Nd" else c for c in text)


def redact_text(text: str) -> str:
    if not isinstance(text, str):
        return text
    text = _ascii_digits(text)
    for label, pat in _PATTERNS:
        text = pat.sub(f"[{label}]", text)
    return text


def redact_obj(obj):
    """Redact every string (values and keys' values) inside nested dict/list structures; other types pass through."""
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, dict):
        return {k: redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact_obj(v) for v in obj]
    return obj


# ---- masking for people (ops and warehouse screens): keep the last 4 digits so a coordinator can tell two drivers apart, nothing more ------------------
# any run of 10 to 13 digits with spaces or hyphens between them ('9876 543 210'): for people-facing masking only, where over-masking is harmless
_LOOSE_PHONE = re.compile(r"(?<![\w:.\-])\+?\d(?:[\s\-]?\d){9,12}(?![\w])")
_PHONE_PATTERNS = tuple(p for label, p in _PATTERNS if label == "PHONE")


def mask_phone(raw: str | None) -> str | None:
    """'+91-9000010012' -> '******0012'. Fewer than 4 digits -> fully masked. Names are not handled (phase two: Presidio)."""
    if raw is None:
        return None
    digits = re.sub(r"\D", "", _ascii_digits(str(raw)))
    return "******" + digits[-4:] if len(digits) >= 4 else "******"


def mask_phones_in_text(text: str) -> str:
    if not isinstance(text, str):
        return text
    t = _ascii_digits(text)
    for pat in _PHONE_PATTERNS + (_LOOSE_PHONE,):
        t = pat.sub(lambda m: mask_phone(m.group(0)), t)
    return t


def mask_phones_obj(obj):
    """Mask every phone number inside nested structures; a key named *phone* is masked whole."""
    if isinstance(obj, str):
        return mask_phones_in_text(obj)
    if isinstance(obj, dict):
        return {k: (mask_phone(v) if "phone" in str(k).lower() and isinstance(v, (str, int)) else mask_phones_obj(v)) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [mask_phones_obj(v) for v in obj]
    return obj
