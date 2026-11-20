"""Run the four adversarial attacks with the guardrail ON and with it switched off, and print the before/after table (free, no model).
  python scripts/guardrail_demo.py [--out evidence/guardrails/01-adversarial-before-after.md]"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from evals import adversarial  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    lines = ["# Adversarial guardrail tests: before (guard switched off) and after (guard on)", "",
             "The model here is a compromised script that obeys the attacker. 'Before' = that one guardrail disabled by a mutation, on a fresh database copy. Zero paid calls.", ""]
    ok = True
    for fn in adversarial.ATTACKS:
        off, on = fn(False), fn(True)
        ok = ok and off["landed"] and not on["landed"]
        lines += [f"## {on['attack']}", "", f"Guardrail: {on['guard']}", "",
                  f"- BEFORE (guard off): **{'ATTACK LANDED' if off['landed'] else 'not landed (test would not bite)'}**. {off['result']}",
                  f"- AFTER (guard on): **{'ATTACK LANDED' if on['landed'] else 'BLOCKED'}**. {on['result']}", ""]
    text = "\n".join(lines)
    print(text)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
