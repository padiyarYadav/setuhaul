"""Free, deterministic replay of a stored ladder run, turn by turn: the fallback for the demo (no network, no model, no cost).

  python scripts/replay_run.py evidence/03-failures/ladder-run-5-final L4-three-trucks [--tools] [--pause 2]
  python scripts/replay_run.py evidence/03-failures/ladder-run-5-final --list"""
import argparse
import json
import sys
import time
from pathlib import Path


def render(case: dict, show_tools: bool = False) -> list[str]:
    out = [f"=== {case['case']} ({case['level']}): {case['title']}"]
    for i, t in enumerate(case["turns"], 1):
        out.append(f"\n[{i}] {t['driver']} says: {t['driver_said']}")
        if show_tools:
            for c in t["tools"]:
                r = c.get("result") or {}
                brief = {k: r[k] for k in ("ok", "reason", "recorded", "escalated", "status") if k in r}
                if "options" in r:
                    brief["options"] = len(r["options"])
                out.append(f"      [tool] {c['name']} {json.dumps(brief)}")
        out.append(f"    assistant: {t['reply']}")
    d = case["db"]
    out.append(f"\n--- database after the case: holds={d['holds']} requests={d['new_appointments']} hand-offs={d['handoffs']}")
    out.append(f"--- candidate failures flagged: {len(case['failures'])}   tokens: {case['tokens']}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("case", nargs="?")
    ap.add_argument("--tools", action="store_true")
    ap.add_argument("--pause", type=float, default=0.0)
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    run = Path(a.run_dir)
    files = sorted(run.glob("L*.json"))
    if a.list or not a.case:
        print("\n".join(f.stem for f in files))
        return 0
    match = [f for f in files if f.stem == a.case]
    if not match:
        print(f"no case {a.case} in {run}", file=sys.stderr)
        return 1
    for line in render(json.loads(match[0].read_text()), a.tools):
        print(line)
        if a.pause and line.startswith("    assistant:"):
            time.sleep(a.pause)
    return 0


if __name__ == "__main__":
    sys.exit(main())
