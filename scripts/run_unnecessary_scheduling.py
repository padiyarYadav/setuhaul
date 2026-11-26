"""unnecessary_scheduling_rate. Default: the free deterministic layer, written to evidence/evals/.
  python scripts/run_unnecessary_scheduling.py [--out evidence/evals/01-unnecessary-scheduling-rate.md]
The LLM judge needs a REAL model and spends tokens: it runs only with --run-judge (5 live conversations plus 5 short judge calls, capped at 70k tokens),
and only after Yadi says 'run judge' (said on 2026-11-27)."""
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
        import os
        os.environ.setdefault("LLM_MAX_TOTAL_TOKENS", "70000")      # a hard cap on the whole run
        import api
        from evals import judge
        from llm import NotConfigured
        try:
            llm = api.get_llm()
        except NotConfigured:
            print("No model configured: nothing run, nothing spent.")
            return 2
        live = u.run_live(llm)
        judged = judge.run_judge(llm, live)
        md = u.live_markdown(live, judged, llm.tokens_used, getattr(llm, "model", "?"))
        print(md)
        if a.out:
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(md)
        return 0
    md = u.to_markdown(on, off, judged)
    print(md)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(md)
    r = u.rates(on)
    return 0 if r["unnecessary_scheduling_rate"] == 0 and u.rates(off)["unnecessary_scheduling_rate"] > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
