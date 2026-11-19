"""Run the difficulty-ladder conversations against the REAL model and write transcripts + candidate failures.

  python scripts/run_ladder.py [--cases L1,L6,L2-vague-delay] [--budget 150000] [--out evidence/03-failures/ladder-run-1]

Costs real tokens (printed). The run uses a FRESH database per case (never your work copy), caps the token budget, and prints only
whether settings are PRESENT, never their values. Transcripts are PII-redacted before they are written."""
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402,F401  (loads .env)
import redact  # noqa: E402
from evals import runner  # noqa: E402
from llm import NotConfigured  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default="", help="comma-separated case ids or levels (default: all)")
    ap.add_argument("--budget", type=int, default=150000)
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    os.environ["LLM_MAX_TOTAL_TOKENS"] = str(args.budget)
    present = {k: bool(os.environ.get(k)) for k in ("OPENROUTER_API_KEY", "OPENROUTER_MODEL", "LANGSMITH_API_KEY", "LANGSMITH_TRACING")}
    print("settings present:", present)
    import api
    try:
        llm = api.get_llm()
    except NotConfigured:
        print("No model configured: set OPENROUTER_API_KEY and OPENROUTER_MODEL in .env. Nothing was run, nothing was spent.")
        return 2
    import tracing
    print(f"model: {llm.model} | token budget: {args.budget} | tracing: {'ON (redacted)' if tracing.enabled() else 'off'}")
    only = {c.strip() for c in args.cases.split(",") if c.strip()} or None
    out = Path(args.out or f"evidence/03-failures/ladder-{datetime.now():%Y%m%d-%H%M}")
    out.mkdir(parents=True, exist_ok=True)
    results = runner.run_all(llm, only)
    summary = [f"# Ladder run ({datetime.now():%Y-%m-%d %H:%M}), model `{llm.model}`", "",
               f"Tokens used: {llm.tokens_used} of budget {args.budget}. Candidate failures need human review before they go in the failure story.", ""]
    for r in results:
        data = {"case": r.case.id, "level": r.case.level, "title": r.case.title, "tokens": r.tokens,
                "failures": [f.line() for f in r.failures], "db": r.db_rows,
                "turns": [{"driver": t.driver_id, "driver_said": t.text, "reply": t.reply, "status": t.status,
                           "tools": [{"name": c["name"], "args": c["args"], "result": c["result"]} for c in t.tools]} for t in r.turns]}
        (out / f"{r.case.id}.json").write_text(json.dumps(redact.redact_obj(data), indent=2, default=str))
        flag = "FAIL candidates: " + str(len(r.failures)) if r.failures else "no candidate failures"
        summary += [f"## {r.case.id} ({r.case.level}) - {flag} - {r.tokens} tokens", r.case.title, ""]
        for t in r.turns:
            summary += [f"- **{t.driver_id}**: {redact.redact_text(t.text)}", f"  - tools: {', '.join(c['name'] for c in t.tools) or 'none'}",
                        f"  - reply: {redact.redact_text(t.reply)}"]
        summary += [f"- {f.line()}" for f in r.failures] + [""]
        print(f"{r.case.id:24} {len(r.failures)} candidate failure(s)  {r.tokens} tokens")
    (out / "summary.md").write_text("\n".join(summary))
    print(f"wrote {out}/ ; total tokens {llm.tokens_used}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
