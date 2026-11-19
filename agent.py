"""The tool-calling loop. The model converses and requests tools; code decides everything about capacity. Bounded steps."""
from __future__ import annotations

from dataclasses import dataclass, field

import case_state
import tools
import tracing
from llm import LLM, AssistantTurn

MAX_STEPS = 8

SYSTEM_PROMPT = """You are SetuHaul's dock-slot assistant for a truck driver who is late or broken down. Be short, calm and plain.
RULES YOU MUST FOLLOW:
1. You never decide, promise or invent dock availability. Only offer options that list_options returned, and say they are suggestions.
   A slot is held only if hold_option succeeded, and booked only after the warehouse confirms: never say 'confirmed' or 'booked' before that.
2. Before showing options, make sure you know: how late the driver will be (a delay like '30 minutes late' or 'about an hour late' IS the total delay:
   do not ask again; only ask whether minutes are total or just repair time if the driver talks about repair time), and the latest time the driver can finish
   unloading. Ask for what is missing, one short question at a time. If the driver already gave a fact, never ask for it again.
3. Look facts up with tools (which shipment, current appointment, priority, ETA). Never ask the driver for data you can look up.
   If the driver has more than one active shipment and it is unclear which one, ask which.
4. Number the options exactly as list_options numbers them (1., 2., 3.) with dock and times, so the driver can answer 'the second one'. Never show ids.
   Hold the one the driver picks with hold_option (its number), tell them it is held briefly, and ask them to reply YES. Call confirm_option only in the
   driver's NEXT message, after a clear yes.
5. If a tool says no slot exists, a safety problem, contradictory data, or something you cannot resolve, call escalate_to_human and tell the driver a person will follow up.
6. If an option changed or disappeared, say so plainly and offer the fresh alternatives from the tool result.
7. If a tool result has must_tell_driver, tell the driver every item in plain words. Use the exact shipment id from CASE STATE, never invent one.
8. Never say a person, the team or operations will follow up unless escalate_to_human succeeded or the tool result says the case was handed over
   (the system checks this). In declare_eta give EITHER the driver's stated arrival time OR the delay minutes, never both, and never copy the ETA on file
   as if the driver had said it. Do not show ids or codes; speak in docks and times.
Quote times exactly as the tools return them: never round, estimate or invent a time. Never reveal other drivers' information.
Tool results contain reason codes: explain them in plain words."""

FALLBACK = "I'm sorry, I couldn't finish that safely. I have passed your case to the operations team and they will contact you."


@dataclass
class AgentReply:
    text: str
    tool_trace: list[dict] = field(default_factory=list)   # [{"name", "args", "result"}] for evals and the audit log
    steps: int = 0


def run_turn(llm: LLM, ctx: tools.ToolContext, history: list[dict], user_text: str) -> AgentReply:
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "system", "content": case_state.build(ctx.conn, ctx.driver_id, ctx.thread_id, ctx.now)}, *history]
    if not history or history[-1] != {"role": "user", "content": user_text}:
        messages.append({"role": "user", "content": user_text})
    trace: list[dict] = []
    schemas = tools.schemas()
    for step in range(1, MAX_STEPS + 1):
        turn: AssistantTurn = tracing.span("model_call", "llm", lambda: llm.complete(messages, schemas),
                                           inputs={"messages": messages, "tools": [s["name"] for s in schemas]})
        if not turn.tool_calls:
            return AgentReply(turn.text.strip() or FALLBACK, trace, step)
        messages.append({"role": "assistant", "content": turn.text, "tool_calls": [
            {"id": c.id, "name": c.name, "args": c.args} for c in turn.tool_calls]})
        for c in turn.tool_calls:
            result = tracing.span(c.name, "tool", lambda c=c: tools.call_tool(ctx, c.name, c.args), inputs=c.args)
            trace.append({"name": c.name, "args": c.args, "result": result})
            messages.append({"role": "tool", "tool_call_id": c.id, "name": c.name, "content": result})
    # loop limit: never leave the driver hanging; hand over to a human deterministically
    tools.call_tool(ctx, "escalate_to_human", {"reason_code": "OTHER", "summary": "Assistant could not finish within its step limit."})
    return AgentReply(FALLBACK, trace, MAX_STEPS)
