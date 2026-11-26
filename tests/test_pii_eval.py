"""Class guidance item 9: the PII miss eval is a test, and the SQL policy has a tripwire. Zero paid API calls."""
import re
from pathlib import Path

import pytest

import redact
from evals import pii_eval

ROOT = Path(__file__).resolve().parent.parent


def test_every_supported_class_is_fully_masked_and_nothing_harmless_is_masked():
    r = pii_eval.run()
    for cls in ("phone", "email", "upi", "aadhaar", "vehicle_reg", "licence"):
        ok, n = r["per_class"][cls]
        assert ok == n, (cls, [m for m in r["misses"] if m[0] == cls])
    assert r["false_positives"] == []


def test_names_and_addresses_are_the_documented_known_gap_and_the_eval_says_so():
    r = pii_eval.run()
    assert r["per_class"]["name"][0] == 0 and r["per_class"]["address"][0] == 0           # if this ever changes, update docs and the slide
    md = pii_eval.to_markdown(r)
    assert "KNOWN GAP" in md and "Indian names" in md and "small local model" in md


@pytest.mark.parametrize("text,gone", [("reach me 098765 43210", "43210"), ("DL-1C-AB-1234 stuck", "1234"), ("RJ14GA1234", "RJ14GA1234")])
def test_the_two_misses_the_eval_found_are_fixed(text, gone):
    assert gone not in redact.redact_text(text)
