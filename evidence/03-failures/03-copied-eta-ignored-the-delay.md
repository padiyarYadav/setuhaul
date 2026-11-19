# Failure 3: the model copied the ETA on file as 'stated' and the driver's hour was ignored (L4)
- **Date/time:** 2026-11-20 (snapshot clock 2026-08-04 10:15 IST)
- **What we did:** Same L4 run. Artifact: `ladder-run-1/L4-three-trucks.json`, turn 2 (DRV012: 'About an hour late').
- **What happened:** `declare_eta` args: `stated_eta: "11:10"` AND `delay_minutes: 60`. 11:10 was the ETA already on file (read from `get_my_shipments`). The rule 'a stated time wins' then recorded 11:10 and the hour was silently dropped. The reply told the driver 'your new ETA is 11:10 AM', which was their old ETA.
- **Why it matters:** Decision 3 (revised ETA rule). A wrong ETA flows into every feasibility check: options would have been computed for the wrong arrival time.
- **Fix or guardrail:** `declare_eta` grounds a stated time in the driver's CURRENT message: a stated arrival only counts if that time is in what the driver just said; otherwise code ignores it and uses the delay. When no delay is given and the stated time is not in the message, nothing is recorded (see failure 7). ETA delays are measured against the plan, so retries and corrections replace and never stack.
- **Re-test result:** Run 4 L4: DRV012 ETA 10:45 (plan 09:45 + 60). Tests: `test_a_stated_time_only_counts_if_the_driver_actually_said_it`, `test_eta_retries_and_corrections_replace_they_never_stack`.
- **Slide use:** Failure story #3 (with the honest follow-up in failure 4).
- **Screenshot checklist:**
  - [ ] screenshot: LangSmith trace: run-1 L4 DRV012 declare_eta args showing stated_eta 11:10 and delay_minutes 60 -> evidence/03-failures/03-trace-before.png
