# Observability, evals, guardrails (graded as heavily as the agent)

## Tracing and operational monitoring
LangSmith: LANGSMITH_TRACING=true, LANGSMITH_PROJECT=setuhaul. Tag runs with thread_id and shipment_id, never names or phones.
Dashboard: trace count, latency P50/P90/P99, cost, tool calls per trace, tool calls per LLM call. Logs via Python logging.
Load/scenario testing with Locust or scripted chats (costs tokens: use a cheap model and a small run).

## Process (instructor's method)
Do NOT design evals first. Run the system, let it fail, read traces, classify each failure into the taxonomy
(input, trajectory, decision, dependency, technical outcome), group them, then write evals for the groups.
Evals run as BATCH jobs on stored traces after execution, never live, so they do not slow the system (interview answer).

## Evaluators to build
1 tool-calling correctness (LLM judge with rubric.md, score 1/0, inputs = trace input and output).
2 no invented availability / no promise without a matching hold (deterministic code against DB state).
3 cross-driver leakage (deterministic).
4 clarification quality: asked only for facts the backend does not hold (LLM judge, cheap model).
Prefer deterministic code first, LLM judge only where code cannot decide. Document rubric and why each criterion exists.

## Guardrails at three points, deterministic first
Input: prompt-injection patterns, PII/phone redaction before the LLM and traces, length limits.
Tool/action: allowlist, schema validation, ownership check, rate limit, sandbox nothing writes outside capacity layer.
Output: Pydantic schema, never state a slot is booked unless DB state says confirmed, redact PII.

## The failure story (present 3-4 REAL ones)
For each: what happened (symptom) -> the trace that showed it -> the eval that catches it -> the guardrail we added -> re-test.
Examples to look for: LLM offers a slot it never held; creates a new booking on "change my appointment"; confuses two shipments
of one driver; leaks another driver's data when asked; trusts driver over backend. Use what actually happens, not invented ones.

## Judged measures to log in the scenario run
time to usable outcome, % resolved without human, conflicting allocations (0), options later infeasible, no-slot escalations
handled correctly, avg driver wait after reschedule, slot utilisation, priority-policy violations, clarification turns per case.
