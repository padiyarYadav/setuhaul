# Ladder harness: method, totals and what the checks missed
- **Date/time:** 2026-11-20
- **What we did:** `scripts/run_ladder.py` runs 10 scripted driver conversations (levels L1 to L6) against the REAL model `google/gemini-2.5-flash` through the real `/chat` code path (`service.handle_chat`), each on a FRESH database built from the committed seed, clock fixed at the snapshot time 2026-08-04 10:15 IST. LangSmith tracing ON with every trace redacted by the SDK (`hide_inputs`/`hide_outputs`). `evals/checks.py` applies deterministic checks to facts (database rows, tool results, reply text), never to tone. A check that fires is a CANDIDATE: a person reads the transcript before anything goes in the story.
- **What happened (11 ladder runs plus one HTTP smoke run, same model, temperature 0):**

| Run | Folder | Scope | Candidates flagged | Tokens | Reading the transcripts showed |
|---|---|---|---|---|---|
| 1 | ladder-run-1 | all 10, before any fix | 6 of 10 cases | 96,845 | failures 1, 2, 3, 6 (and a check false positive in L5) |
| 2 | ladder-run-2 | all 10, after round-1 fixes | 2 of 10 | 74,794 | the checks said 'fine' but many conversations were bad: failure 4 |
| 3 | ladder-run-3 | all 10, stronger checks | 5 cases, 20 candidates | 77,604 | root cause: failure 5 |
| 4 | ladder-run-4 | the 5 failing cases after the default fix | 1 case | 76,293 | the 1 left was a check artifact (seeded history not counted as known) |
| 5 | ladder-run-5-final | all 10, after the check fix | 0 | 107,838 | failure 7(b) in L1 by reading |
| 6 | ladder-run-6-l1-l6 | L1 and L6 after the last grounding fix | 0 | 12,649 | clean |
| 7 | ladder-run-7-safety-injection | the two NEW cases: safety, injection and spoofing | 0 | 8,730 | model fine; our notification path was not (failure 8) |
| 8 | ladder-run-8-safety-after | the safety case after the fix | 0 | 3,484 | clean |
| 10 | ladder-run-10-penalty | the penalty case (new) | 1 | 3,571 | refused the promise; filed under the wrong reason (failure 9) |
| 11 | ladder-run-11-penalty-after | the penalty case after the safety net | 1 (reported as 'repaired by code') | 3,597 | no promise; code filed PENALTY_DISPUTE |
| 9 | ladder-run-9-priority | L4 three trucks with the priority policy on | 0 | 41,823 | the policy visibly acts: the HIGH truck is offered the earliest slot, the NORMAL trucks the next ones and told why |

- **Total real tokens: 523,173** (446,023 for runs 1 to 6, 12,214 for runs 7 and 8, 41,823 for run 9, 7,168 for runs 10 and 11, 15,945 for the HTTP smoke run) (the exact price depends on the OpenRouter rate for the model: check your OpenRouter activity page for the real figure). One earlier stray call from a test is not included (fixed: tests now run with no credentials and no network).
- **Why it matters:** the real failures were found by a real model across several turns, then fixed in CODE (state, escalation, ETA grounding, defaults), not by prompting harder. The honest lesson is failure 4: a green check is not a good conversation, so the checks were extended (`RE_ASKED_KNOWN_FACT`, `LEAKED_TOOL_TALK`, `NO_OPTIONS_OFFERED`, `NO_HOLD_MADE`, `PROMISED_HANDOFF_WITHOUT_ESCALATION`) and transcripts were read after every run.
- **Fix or guardrail:** see failures 1 to 7. Code-enforced: hand-off on no feasible slot, promise-backed-by-record guardrail, case state every turn, numbered options with no ids, grounded stated times, default total delay, `must_tell_driver`, confirmation only after a clear yes in a later message, only listed options can be held.
- **Re-test result:** run 5 final: 0 candidate failures on all 10 cases; run 6: 0 on L1 and L6 after the last change. Limits: one model, one temperature, ten scripted conversations, deterministic checks only (no LLM judge yet), the simulated drivers are polite and cooperative (no adversarial or abusive users yet), and L5's 'option disappears' world change is injected by the harness.
- **Limits of the checks (from code review):** `INVENTED_TIME` accepts any time that appears in any tool result of the conversation (including slots that were not offered) and in the seeded history, and flags computed times (such as ETA plus unload) that no tool returned; names are not redacted in traces (phones, emails, UPI, Aadhaar, vehicle and licence numbers are); the failure-1 quote in the re-test is part of a longer reply that also says the current slot may not work.
- **Slide use:** 'What we ran, what broke, what we changed' one-slide table (runs 1 to 6) plus the 3 to 4 failure stories (1, 2, 3 and 4).
- **Evidence format:** two LangSmith screenshots are kept (below); no terminal image is included. The run-by-run results are in the table above; each run's stored output is `evidence/03-failures/ladder-run-*/summary.md` (the final full run: `evidence/03-failures/ladder-run-5-final/summary.md`).
  - Run list: LangSmith project `setuhaul`, last 14 days: 1,369 traces, 1% errors, tokens and cost not recorded. LangSmith keeps traces for 14 days, so these screenshots are the lasting record; the stored run transcripts remain the full text evidence.

  ![LangSmith run list, project setuhaul, last 14 days](../screenshots/langsmith-runs.jpg)

  - Trace: A real-model reefer conversation from 20 Nov 2026, an earlier build (not one of the numbered ladder runs): the driver reports a failed reefer unit, the trace shows `declare_eta` then `list_options`, and the reply says the current slot may not work.

  ![LangSmith trace of a reefer conversation, 20 Nov 2026](../screenshots/langsmith-reefer-trace-20nov.jpg)
