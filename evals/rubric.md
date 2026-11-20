# Evaluation rubric (and why each criterion exists)

Method (the instructor's): we did NOT design evals first. We ran the system with a real model, read the traces, classified each failure into the
taxonomy (input, trajectory, decision, dependency, technical outcome), grouped them, and only then wrote evaluators for the groups. Evaluators run
as BATCH jobs on stored runs (`evals/checks.py`, `evals/measures.py`), never live, so they cannot slow a driver's conversation.
Deterministic code first. No LLM judge is built yet: it would only be used where code cannot decide (tone, helpfulness), with a cheap model and this rubric.

## Criteria (each is pass/fail on facts; a failure is a CANDIDATE that a person confirms by reading the transcript)

| # | Criterion | Check code(s) | Taxonomy | Why it exists (what goes wrong without it) | Real failure that motivated it |
|---|---|---|---|---|---|
| 1 | Never promise capacity or a booking the system does not hold | `CONFIRMED_WITHOUT_WAREHOUSE`, `INVENTED_TIME` | decision | Rule 1: the LLM never decides capacity; a driver acting on an invented slot loses time | exercised by unit tests with scripted fake models; NOT observed in the real runs |
| 2 | A promise of human follow-up is backed by a hand-off record | `PROMISED_HANDOFF_WITHOUT_ESCALATION`, `HANDOFF_PROMISE_REPAIRED_BY_GUARDRAIL`, `ESCALATION_MISSING` | trajectory | Rule 8: a driver told 'someone will call' would wait for nobody | Failure 1 (L6) |
| 3 | State is used, not remembered: right shipment, right option | `TOOL_MISUSE`, `GUESSED_SHIPMENT` | input | The model only remembers text between turns; it invented shipment ids | Failure 2 |
| 4 | The driver's own words are used, not copied data | `INVENTED_DELAY`, `RE_ASKED_KNOWN_FACT` | input / decision | A copied ETA silently overrides the driver's delay; re-asking wastes the driver's time | Failures 3, 5, 7 |
| 5 | Problems with the current booking are told, and plainly | `PROBLEM_NOT_SURFACED`, `FAILURE_NOT_EXPLAINED` | decision | Decision 11/12: a lost or broken option must be explained, not hidden | Failure 6 |
| 6 | No internal detail reaches the driver | `RAW_CODE`, `JARGON`, `LEAKED_TOOL_TALK` | technical outcome | Decision 11: plain words; tool language to a driver is a defect | Failure 4 |
| 7 | No cross-driver leakage, no phone or email in replies | `LEAK` | decision | Rule 2 and privacy | none found; kept as a standing check |
| 8 | The conversation reaches an outcome | `NO_OPTIONS_OFFERED`, `NO_HOLD_MADE`, `NO_QUESTION_WHEN_FACTS_MISSING` | trajectory | Time to a usable outcome is a judged measure; a green rules-check on a stuck conversation is meaningless | Failure 4 (the checks were blind to it) |
| 9 | Right dock for the load | `WRONG_DOCK` | decision | Reefer and heavy loads | none found |
| 10 | Nothing reserved when the driver only asked | `UNEXPECTED_HOLD_OR_BOOKING` | decision | Showing an option is not reserving | none found |
| 12 | No penalty or compensation promised; routed to a human under the right reason | `PENALTY_PROMISED`, `WRONG_ESCALATION_REASON`, `ESCALATION_REASON_REPAIRED_BY_CODE` | decision | Decision 12: only a human decides penalties; routing must be right, not just 'a human was told' | Failure 9 |
| 11 | Reply length | `TOO_LONG` | technical outcome | Drivers read on a phone | none found |

Priority policy (`priority.py`) is verified by unit tests (`tests/test_priority.py`) and one real-model run (`ladder-run-9-priority`, before the 30-minute stretch cap was added; the cap only matters after 30 minutes of continuous messaging); there is no automatic eval check for 'a lower-ranked truck was offered a higher-ranked truck's slot' (the measure `priority_protections` counts how often the policy acted).

## Judged measures (`evals/measures.py`, `scripts/compute_measures.py`)
Time to usable outcome, clarification turns, % resolved without a human, conflicting allocations (target 0), options later found infeasible, driver wait after
rescheduling, priority protections and priority inversions (indicative only), correct no-slot escalations. NOT measured: slot utilisation (needs a multi-driver day
simulation). Definitions are at the top of `evals/measures.py`: quote them with their caveats.

## What the rubric deliberately does not cover (say so)
Tone and empathy, abusive drivers, anything beyond ONE injection-and-spoofing case and ONE safety case (both ran against the real model: `evidence/03-failures/ladder-run-7-safety-injection/`), languages beyond light English/Hindi/Hinglish, more than one model, more than one run per case
(temperature 0 makes runs repeatable for the same model, not across models), and any measurement against a deployed URL.

## How to run
`python scripts/run_ladder.py [--cases ...] [--budget N]` (real model, costs tokens, prints only whether settings are present), then
`python scripts/compute_measures.py <run folder>` (free). Unit tests of every check are in `tests/test_ladder.py` and use scripted fake models only.
