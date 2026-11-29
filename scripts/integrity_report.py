"""Integrity proof, summarised: repeat the competing-requests race and total the outcome. Free (scripted model, no network).
   python scripts/integrity_report.py [--repeats 30] [--out evidence/integrity/03-integrity-report.md]
Each repeat: 8 drivers race for ONE slot through the real POST /chat route, once with the bad-data sweep off and once on (tests/test_concurrency_http.py),
and the capacity-layer race of 10 drivers for one slot plus the duplicate/expiry/spillover cases run once (tests/test_integrity.py)."""
import argparse
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def pytest(*args):
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-s", "-p", "no:cacheprovider", *args], cwd=ROOT, capture_output=True, text=True)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--repeats", type=int, default=30); ap.add_argument("--out")
    a = ap.parse_args()
    runs = []
    for _ in range(a.repeats):
        r = pytest("tests/test_concurrency_http.py")
        runs += [tuple(int(x) for x in m) for m in re.findall(r"RACE-SUMMARY requests=(\d+) winners=(\d+) double_bookings=(\d+) server_errors=(\d+)", r.stdout)]
        if r.returncode != 0:
            print(r.stdout[-1500:])
    cap = pytest("tests/test_integrity.py")
    tail = [l for l in cap.stdout.splitlines() if re.search(r"\d+ passed|failed|error", l)][-1:]
    n = len(runs)
    req, win, dbl, err = (sum(r[i] for r in runs) for i in range(4))
    ok = n == 2 * a.repeats and win == n and dbl == 0 and err == 0 and cap.returncode == 0
    lines = [f"# Integrity proof run, {datetime.now().strftime('%Y-%m-%d %H:%M')} (zero paid calls, scripted model)", "",
             f"Race through POST /chat: {a.repeats} repeats x 2 variants (bad-data sweep off, on) = {n} races, each with N drivers answering 'option 1' at the same instant for ONE slot.", "",
             "| measure | result |", "|---|---|",
             f"| races | {n} |", f"| requests sent | {req} ({req // n if n else 0} per race) |",
             f"| holds granted on the contested slot (the booking step the race decides) | {win} (one per race) |", f"| double bookings | {dbl} |", f"| server errors (HTTP 5xx) | {err} |",
             f"| repeats | {a.repeats} |", f"| capacity-layer suite (10 drivers on one slot, churn, spillover, duplicate holds/confirms, hold racing expiry, unique-index backstop) | {tail[0].strip() if tail else 'n/a'} |",
             "", f"**Verdict: {'PASS' if ok else 'FAIL'}.** Every loser got fresh alternatives in the conversation and wrote nothing (asserted inside the tests).", "",
             "Files: `tests/test_concurrency_http.py`, `tests/test_integrity.py`. Mutation check (same race without the protections): `evidence/02-integrity/01-mutation-check.md`."]
    out = "\n".join(lines) + "\n"
    print(out)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True); Path(a.out).write_text(out)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
