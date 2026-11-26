"""Eval for PII misses (class guidance item 9). A labelled set of strings per class; the regex redactor (redact.py) is run over each and we count what leaked.
recall = labelled items fully masked / labelled items. Also a false-positive set: ids, times and weights that must NOT be masked.
Names are a KNOWN GAP (the regex cannot know a name): they are in the set on purpose and their recall is reported as it is. Free, deterministic."""
from __future__ import annotations

import re

import redact

# (class, text, the secret that must not survive)
LABELLED = [
    ("phone", "call me on 9876543210", "9876543210"), ("phone", "my number is +91 98765 43210", "98765 43210"), ("phone", "+91-9876543210 please", "9876543210"),
    ("phone", "reach me 098765 43210", "98765 43210"), ("phone", "९८७६५४३२१०", "९८७६५४३२१०"), ("phone", "number 91 9876543210", "9876543210"),
    ("phone", "landline +91 141 2345678", "2345678"), ("phone", "1800 123 4567 is the helpline", "123 4567"), ("phone", "WhatsApp (98765) 43210", "43210"),
    ("email", "write to ramu.driver@gmail.com", "ramu.driver@gmail.com"), ("email", "ops-team@setuhaul.example", "ops-team@setuhaul.example"),
    ("upi", "pay ramu@okhdfc", "ramu@okhdfc"), ("upi", "my upi is 9876543210@paytm", "9876543210@paytm"),
    ("aadhaar", "aadhaar 2345 6789 0123", "2345 6789 0123"), ("aadhaar", "id 2345-6789-0123", "2345-6789-0123"),
    ("vehicle_reg", "truck RJ14GA1234 is broken", "RJ14GA1234"), ("vehicle_reg", "reg no HR 55 AB 4321", "HR 55 AB 4321"), ("vehicle_reg", "DL-1C-AB-1234 stuck", "DL-1C-AB-1234"),
    ("licence", "licence RJ1420110012345", "RJ1420110012345"),
    # KNOWN GAP: names and addresses (the regex has no way to know; future: a small local model or Presidio)
    ("name", "this is Ramesh Kumar Yadav speaking", "Ramesh Kumar Yadav"), ("name", "driver Suresh Patil here", "Suresh Patil"), ("name", "mera naam Mohan Lal hai", "Mohan Lal"),
    ("address", "I am at Plot 12, Sector 4, Neemrana", "Plot 12, Sector 4"),
]
# must survive untouched
KEEP = ["SHP1012", "SLOT-JAI-019", "HLD-ab12cd34ef56", "2026-08-04T10:15:00+05:30", "18500 kg", "Dock D2, 12:00 to 13:00", "APT1013A", "DRV012", "arrive by 18:30", "20,500 kg on a 20,000 kg dock",
        "0612 34567", "ts 1754300100", "SHP0612345 12345", "slot 0905 to 1005"]


def _leaks(secret: str, out: str) -> bool:
    """A miss = the secret survives whole, or (for anything with digits) any run of 4 digits of it survives, or (for words) any word of 4+ letters survives.
    The redaction labels like [PHONE] are removed first so they cannot count as leftovers."""
    rest = re.sub(r"\[[A-Z_]+\]", "", out)
    if secret.replace(" ", "") in rest.replace(" ", ""):
        return True
    digits = re.sub(r"\D", "", redact._ascii_digits(secret))
    if len(digits) >= 4:
        left = re.sub(r"\D", "", redact._ascii_digits(rest))
        return any(digits[i:i + 4] in left for i in range(len(digits) - 3))
    return any(w.lower() in rest.lower() for w in secret.split() if len(w) > 3)


def run() -> dict:
    per: dict[str, list] = {}
    misses = []
    for cls, text, secret in LABELLED:
        out = redact.redact_text(text)
        leaked = _leaks(secret, out)
        per.setdefault(cls, []).append(not leaked)
        if leaked:
            misses.append((cls, text, out))
    false_pos = [k for k in KEEP if redact.redact_text(k) != k]
    return {"per_class": {c: (sum(v), len(v)) for c, v in per.items()}, "misses": misses, "false_positives": false_pos}


def to_markdown(r: dict) -> str:
    lines = ["# PII eval for misses (regex redactor)", "", "Free and deterministic: `python -m evals.pii_eval` or `python scripts/pii_eval.py`. A labelled set per class; recall = masked / labelled.", "",
             "| class | masked / labelled | recall |", "|---|---|---|"]
    for c, (ok, n) in r["per_class"].items():
        lines.append(f"| {c} | {ok} / {n} | {ok / n:.0%}{' **(KNOWN GAP)**' if c in ('name', 'address') else ''} |")
    lines += ["", f"False positives (ids, times, weights wrongly masked): {len(r['false_positives'])} of {len(KEEP)}" + (f": {r['false_positives']}" if r["false_positives"] else ""), "", "## Every miss, verbatim", ""]
    lines += [f"- [{c}] `{t}` -> `{o}`" for c, t, o in r["misses"]] or ["- none"]
    lines += ["", "## What this means", "- Phones, emails, UPI ids, Aadhaar, vehicle registrations and licences are masked before anything leaves the process (model provider, traces) and in the warehouse and ops screens (last 4 digits).",
              "- **Indian names and street addresses are a known gap**: the regex cannot recognise them. Phase two: a small local model (or Presidio with a name model) as a second pass, with this same eval as its acceptance test.",
              "- Why it is tolerable today: the model never needs a name to schedule a dock slot, drivers are identified by the token, and nothing in the tool results carries a driver name."]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(to_markdown(run()))
