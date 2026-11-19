# Failure 5: a stated delay without `delay_kind` was treated as 'no delay' and the driver was asked again (L3, L4, L5)
- **Date/time:** 2026-11-20 (snapshot clock 2026-08-04 10:15 IST)
- **What we did:** Run 3 (stronger checks). Artifacts: `ladder-run-3/L3-reefer.json`, `L4-three-trucks.json`, `L5-option-disappears.json`.
- **What happened:** The model called `declare_eta(delay_minutes=30, latest_finish="20:00")` without the optional `delay_kind`. The ETA rule treats a delay with no kind as unusable and returned 'needs clarification'. The driver who said 'about 30 minutes late' was asked *"I need to know your total delay or your estimated arrival time."* In L4 all nine turns re-asked.
- **Why it matters:** Time to a usable outcome and clarification turns per case (judged measures). 'N minutes late' is a total delay; repair-only is the exception.
- **Fix or guardrail:** `delay_kind` now defaults to `TOTAL_DELAY`; `REPAIR_ONLY` must be explicit (still asks). Prompt tightened: do not ask total-versus-repair unless the driver talks about repair time; never ask for a fact already given; quote times exactly as the tools return them.
- **Re-test result:** Run 4: L3-reefer shows options on dock D5 only; L4 completes the whole flow; L5-option-disappears reaches the held option, the dock breakdown and the plain-words explanation. Test: `test_a_delay_without_a_kind_means_total_delay_not_a_question`.
- **Slide use:** Failure story #5 (short): 'The model left out an optional field; our rule treated that as missing data. The default belongs in the tool.'
- **Screenshot checklist:**
  - [ ] screenshot: LangSmith trace: run-3 L3-reefer declare_eta args without delay_kind and the needs_clarification result -> evidence/03-failures/05-trace-before.png
