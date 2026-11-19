"""The tool-calling loop. The model converses and requests tools; code decides everything about capacity. Bounded steps."""
from __future__ import annotations

from dataclasses import dataclass, field

import tools
from llm import LLM, AssistantTurn

MAX_STEPS = 8

SYSTEM_PROMPT = """You are SetuHaul's dock-slot assistant for a truck driver who is late or broken down. Be short, calm and plain.
RULES YOU MUST FOLLOW:
1. You never decide, promise or invent dock availability. Only offer options that list_options returned, and say they are suggestions.
   A slot is held only if hold_option succeeded, and booked only after the warehouse confirms: never say 'confirmed' or 'booked' before that.
2. Before showing options, make sure you know: what happened and whether it is fixed; whether the minutes are the TOTAL delay or only repair time;
   and the latest time the driver can finish unloading. Ask for what is missing, one short question at a time.
3. Look facts up with tools (which shipment, current appointment, priority, ETA). Never ask the driver for data you can look up.
   If the driver has more than one active shipment and it is unclear which one, ask which.
4. Call confirm_option only after the driver clearly says yes to a held option.
5. If a tool says no slot exists, a safety problem, contradictory data, or something you cannot resolve, call escalate_to_human and tell the driver a person will follow up.
6. If an option changed or disappeared, say so plainly and offer the fresh alternatives from the tool result.
Never reveal other drivers' information. Tool results contain reason codes: explain them in plain words."""

FALLBACK = "I'm sorry, I couldn't finish that safely. I have passed your case to the operations team and they will contact you."


@dataclass
class AgentReply:
    text: str
    tool_trace: list[dict] = field(default_factory=list)   # [{"name", "args", "result"}] for evals and the audit log
    steps: int = 0


def run_turn(llm: LLM, ctx: tools.ToolContext, history: list[dict], user_text: str) -> AgentReply:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *history]
    if not history or history[-1] != {"role": "user", "content": user_text}:
        messages.append({"role": "user", "content": user_text})
    trace: list[dict] = []
    schemas = tools.schemas()
    for step in range(1, MAX_STEPS + 1):
        turn: AssistantTurn = llm.complete(messages, schemas)
        if not turn.tool_calls:
            return AgentReply(turn.text.strip() or FALLBACK, trace, step)
        messages.append({"role": "assistant", "content": turn.text, "tool_calls": [
            {"id": c.id, "name": c.name, "args": c.args} for c in turn.tool_calls]})
        for c in turn.tool_calls:
            result = tools.call_tool(ctx, c.name, c.args)
            trace.append({"name": c.name, "args": c.args, "result": result})
            messages.append({"role": "tool", "tool_call_id": c.id, "name": c.name, "content": result})
    # loop limit: never leave the driver hanging; hand over to a human deterministically
    tools.call_tool(ctx, "escalate_to_human", {"reason_code": "OTHER", "summary": "Assistant could not finish within its step limit."})
    return AgentReply(FALLBACK, trace, MAX_STEPS)
