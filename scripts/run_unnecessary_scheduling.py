"""unnecessary_scheduling_rate. Default: the free deterministic layer, written to evidence/evals/.
  python scripts/run_unnecessary_scheduling.py [--out evidence/evals/01-unnecessary-scheduling-rate.md]
The LLM judge needs a REAL model and spends tokens: it runs only with --run-judge (about 5 short judge calls plus 5 conversations of 2-3 model calls each: roughly 30-60k tokens),
and only after Yadi says 'run judge'."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from evals import unnecessary_scheduling as u  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    ap.add_argument("--run-judge", action="store_true", help="REAL model calls: only after Yadi says 'run judge'")
    a = ap.parse_args()
    on, off = u.run(True), u.run(False)
    judged = None
    if a.run_judge:
        print("The LLM judge is not wired to a live run in this script yet: it needs the real-model conversations first. Refusing to spend tokens.", file=sys.stderr)
        return 2
    md = u.to_markdown(on, off, judged)
    print(md)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(md)
    r = u.rates(on)
    return 0 if r["unnecessary_scheduling_rate"] == 0 and u.rates(off)["unnecessary_scheduling_rate"] > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
