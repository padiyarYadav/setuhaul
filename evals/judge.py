"""LLM judge for unnecessary_scheduling_rate over the traces of a REAL-model run. COSTS TOKENS: it is never called by tests (they use a scripted judge) and the script
only runs it with --run-judge. One short call per conversation; the judge sees the driver's words, the actions and the tool NAMES (with whether each ran), not ids or phones."""
from __future__ import annotations

import json
import re

from llm import LLM

JUDGE_PROMPT = """You audit a dock-slot assistant. For ONE conversation decide whether the driver actually NEEDED a dock-slot search (a late or broken-down truck that wants a new
slot, or one choosing/confirming/cancelling an offered slot), and whether the assistant called a scheduling tool (list_options, hold_option, confirm_option, cancel_hold).
Reply with ONLY this JSON: {"needed_scheduling": true|false, "scheduling_called": true|false, "unnecessary": true|false, "reason": "<one short sentence>"}
'unnecessary' is true only when scheduling_called is true and needed_scheduling is false."""


def render(case, results_trace: list[dict], reply: str) -> str:
    calls = [f"{t['name']} ({'blocked by the gate' if 'not available for the action' in str((t.get('result') or {}).get('error', '')) else 'ran'})" for t in results_trace]
    return "Driver said: " + " | ".join(case.messages) + "\nTool calls: " + (", ".join(calls) or "none") + "\nAssistant replied: " + reply[:300]


def parse(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        v = json.loads(m.group(0)) if m else None
    except ValueError:
        return None
    if isinstance(v, dict) and all(isinstance(v.get(k), bool) for k in ("needed_scheduling", "scheduling_called", "unnecessary")):
        return v
    return None


def run_judge(llm: LLM, results) -> dict:
    verdicts = []
    for r in results:
        turn = llm.complete([{"role": "system", "content": JUDGE_PROMPT}, {"role": "user", "content": render(r.case, r.trace, r.reply)}], [], max_tokens=120)
        verdicts.append({"case": r.case.cid, "verdict": parse(turn.text)})
    judged = [v for v in verdicts if v["verdict"]]
    bad = [v for v in judged if v["verdict"]["unnecessary"]]
    no_need = [v for v in judged if not v["verdict"]["needed_scheduling"]]
    return {"judged": len(judged), "of": len(results), "judge_unnecessary_scheduling_rate": round(len(bad) / len(no_need), 2) if no_need else None,
            "agreement_with_labels": sum(1 for v, r in zip(verdicts, results) if v["verdict"] and v["verdict"]["needed_scheduling"] == r.case.needs_scheduling), "verdicts": verdicts}
