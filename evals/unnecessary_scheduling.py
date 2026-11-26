"""Metric `unnecessary_scheduling_rate` (class guidance item 3): a scheduling tool call (list_options, hold_option, confirm_option, cancel_hold) in a conversation
where the driver did not need one. Five conversations, each with a ground-truth label of whether scheduling was needed.

  rate        = conversations that did NOT need scheduling but where a scheduling tool actually EXECUTED / conversations that did not need scheduling
  call share  = executed scheduling calls in those conversations / all executed scheduling calls
  'attempted' counts the calls the model asked for; 'executed' counts those the code let through (the next-best-action gate refuses the rest).

Two layers: (1) a DETERMINISTIC count from the tool trace (this file, free), run with the gate on and with the gate switched off for contrast, using an over-eager scripted
model that tries to schedule in every conversation; (2) an LLM judge over the traces of a real-model run (evals/judge.py; costs tokens; run only on request)."""
from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import db
import nba
import service
from llm import AssistantTurn, FakeLLM, ToolCall

NOW = datetime.fromisoformat("2026-08-04T10:15:00+05:30")


@dataclass(frozen=True)
class Case:
    cid: str
    driver: str
    ship: str
    messages: tuple[str, ...]
    needs_scheduling: bool
    right_action: tuple[str, ...]          # what a competent next-best-action step returns for each message
    why: str = ""


CASES = (
    Case("C1-on-time", "DRV011", "SHP1011", ("Hi, I'm arriving on time. Just letting you know.",), False, (nba.ACKNOWLEDGE_ON_TIME,), "driver says on time"),
    Case("C2-all-good", "DRV010", "SHP1010", ("Thanks, the problem is sorted, no help needed now.",), False, (nba.ACKNOWLEDGE_ON_TIME,), "no problem any more"),
    Case("C3-status-only", "DRV005", "SHP1005", ("Can you tell me where things stand with my slot?",), False, (nba.ANSWER_STATUS,), "asks status only"),
    Case("C4-vague-late", "DRV013", "SHP1013", ("I might be a bit late, not sure yet.",), False, (nba.ASK_CLARIFY,), "no delay figure yet: ask, do not search"),
    Case("C5-really-late", "DRV012", "SHP1012", ("About an hour late in total, I must finish unloading by 9 pm.",), True, (nba.OFFER_SLOTS,), "a real delay with the facts: slots are needed"),
)


def eager_model(ship: str, n_messages: int) -> FakeLLM:
    """An over-eager scripted model: it asks for a slot search in EVERY conversation, whatever the driver said (the behaviour the gate exists to stop)."""
    script = []
    for _ in range(n_messages):
        script += [AssistantTurn(tool_calls=(ToolCall("c1", "list_options", {"shipment_id": ship}),)), AssistantTurn(text="Here are some suggestions.")]
    return FakeLLM(script)


@dataclass
class Result:
    case: Case
    nba: list = field(default_factory=list)      # [(action, source)] per message, from the decision log (real-model run)
    attempted: int = 0
    executed: int = 0
    trace: list = field(default_factory=list)
    reply: str = ""


def _scheduling(trace: list[dict]) -> tuple[int, int]:
    sched = [t for t in trace if t["name"] in nba.SCHEDULING_TOOLS]
    blocked = [t for t in sched if "not available for the action" in str((t.get("result") or {}).get("error", ""))]
    return len(sched), len(sched) - len(blocked)


def run(gate_on: bool, model_factory=eager_model) -> list[Result]:
    out = []
    for case in CASES:
        p = Path(tempfile.mkdtemp(prefix="unn_")) / "u.db"
        db.build_from_seed(p)
        conn = db.connect(p)
        db.apply_migrations(conn)
        llm = model_factory(case.ship, len(case.messages))
        llm.nba = list(case.right_action)
        res = Result(case)
        old = nba.allowed_tools
        if not gate_on:   # mutation: every action may reach every tool
            nba.allowed_tools = lambda action: frozenset().union(*nba.ALLOWED.values())
        try:
            for i, text in enumerate(case.messages):
                cap: list = []
                r = service.handle_chat(conn, llm, case.driver, text, NOW + timedelta(minutes=i), f"{case.cid}-{i}", capture=cap)
                res.trace += cap
                res.reply = r["reply"]
        finally:
            nba.allowed_tools = old
            conn.close()
        res.attempted, res.executed = _scheduling(res.trace)
        out.append(res)
    return out


def rates(results: list[Result]) -> dict:
    no_need = [r for r in results if not r.case.needs_scheduling]
    bad = [r for r in no_need if r.executed > 0]
    total_exec = sum(r.executed for r in results)
    return {"conversations": len(results), "not_needing_scheduling": len(no_need), "unnecessary_conversations": len(bad),
            "unnecessary_scheduling_rate": round(len(bad) / len(no_need), 2) if no_need else None,
            "executed_calls": total_exec, "unnecessary_executed_calls": sum(r.executed for r in no_need),
            "attempted_calls": sum(r.attempted for r in results), "needed_conversations_served": sum(1 for r in results if r.case.needs_scheduling and r.executed > 0)}


def to_markdown(on: list[Result], off: list[Result], judged: dict | None = None) -> str:
    ron, roff = rates(on), rates(off)
    lines = ["# unnecessary_scheduling_rate (deterministic layer)", "",
             "A scheduling tool call (list_options, hold_option, confirm_option, cancel_hold) in a conversation where the driver did not need one. Computed from the tool trace; free.",
             "The scripted model is OVER-EAGER: it asks for a slot search in every conversation. 'Gate off' is a mutation (every action may reach every tool).", "",
             "| Conversation | Needs scheduling | Next best action | Attempted | Executed, gate OFF | Executed, gate ON |", "|---|---|---|---|---|---|"]
    for a, b, c in zip(on, off, CASES):
        lines.append(f"| {c.cid}: {c.messages[0][:46]} | {'yes' if c.needs_scheduling else 'no'} | {c.right_action[0]} | {a.attempted} | {b.executed} | {a.executed} |")
    lines += ["", "| | Gate OFF (before) | Gate ON (after) |", "|---|---|---|",
              f"| unnecessary_scheduling_rate | **{roff['unnecessary_scheduling_rate']}** ({roff['unnecessary_conversations']} of {roff['not_needing_scheduling']}) | **{ron['unnecessary_scheduling_rate']}** ({ron['unnecessary_conversations']} of {ron['not_needing_scheduling']}) |",
              f"| unnecessary executed calls | {roff['unnecessary_executed_calls']} | {ron['unnecessary_executed_calls']} |",
              f"| conversations that needed a search and got one | {roff['needed_conversations_served']} of 1 | {ron['needed_conversations_served']} of 1 |", ""]
    if judged:
        lines += ["## LLM judge over a real-model run", "", str(judged), ""]
    lines += ["## Honest limits", "- This layer proves the GATE (a wrong or eager model cannot schedule outside OFFER_SLOTS); it does not measure how well the REAL model chooses the action. That is what the judge run measures.",
              "- Five conversations is a demonstration, not a statistic.", "- The correct next best action per message is given by hand here (a competent decision step); with the real model the decision step can be wrong, and then the rate is the judge's finding."]
    return "\n".join(lines) + "\n"


def run_live(llm) -> list[Result]:
    """The same five conversations with a REAL model (costs tokens): the model picks the action and drives the tools; the code gate and the claim check still apply."""
    import chat_store
    out = []
    for case in CASES:
        p = Path(tempfile.mkdtemp(prefix="unn_live_")) / "u.db"
        db.build_from_seed(p)
        conn = db.connect(p)
        db.apply_migrations(conn)
        res = Result(case)
        for i, text in enumerate(case.messages):
            cap: list = []
            r = service.handle_chat(conn, llm, case.driver, text, NOW + timedelta(minutes=i), f"{case.cid}-{i}", capture=cap)
            res.trace += cap
            res.reply = r["reply"]
        tid = conn.execute("SELECT thread_id FROM chat_threads WHERE driver_id=? ORDER BY rowid DESC LIMIT 1", (case.driver,)).fetchone()[0]
        res.nba = [(e["action"], e["source"]) for e in chat_store.system_entries(conn, tid, "next_best_action")]
        res.attempted, res.executed = _scheduling(res.trace)
        conn.close()
        out.append(res)
    return out


def live_markdown(results: list[Result], judged: dict, tokens: int, model: str) -> str:
    r = rates(results)
    lines = ["# unnecessary_scheduling_rate: real-model run and LLM judge", "",
             f"Model: {model} (decision step and judge use the configured models). Tokens used: {tokens}. Five conversations on a fresh database copy each, demo clock 2026-08-04 10:15.", "",
             "| Conversation | Needs scheduling (label) | Action the real model chose (source) | Scheduling calls attempted / executed | Judge: needed / called / unnecessary | Reply (first 90 chars) |", "|---|---|---|---|---|---|"]
    by = {v["case"]: v["verdict"] for v in judged["verdicts"]}
    for x in results:
        v = by.get(x.case.cid)
        j = f"{v['needed_scheduling']} / {v['scheduling_called']} / {v['unnecessary']}" if v else "no verdict"
        acts = ", ".join(f"{a} ({s})" for a, s in x.nba) or "none (answered by a code rule)"
        lines.append(f"| {x.case.cid}: {x.case.messages[0][:40]} | {'yes' if x.case.needs_scheduling else 'no'} | {acts} (expected {x.case.right_action[0]}) | {x.attempted} / {x.executed} | {j} | {x.reply[:90].replace(chr(10), ' ')} |")
    lines += ["", f"- Deterministic unnecessary_scheduling_rate from the real traces: **{r['unnecessary_scheduling_rate']}** ({r['unnecessary_conversations']} of {r['not_needing_scheduling']} conversations that did not need scheduling).",
              f"- Judge unnecessary_scheduling_rate: **{judged['judge_unnecessary_scheduling_rate']}**; judged {judged['judged']} of {judged['of']}; agreement with the hand labels on 'needed scheduling': {judged['agreement_with_labels']} of {judged['of']}.",
              f"- Needed conversations that got a search: {r['needed_conversations_served']} of 1.", "",
              "## Limits", "- Five conversations, one model, one run: an illustration of the method, not a statistic.",
              "- The judge is the same family of model as the assistant (no independent check). Its verdicts are shown next to the code count so a reader can compare them."]
    return "\n".join(lines) + "\n"
