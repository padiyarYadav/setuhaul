# Failure 7: two smaller state errors found only by reading transcripts (L2, L1)
- **Date/time:** 2026-11-20 (snapshot clock 2026-08-04 10:15 IST)
- **What we did:** Reading `ladder-run-2/L2-vague-delay.json` and `ladder-run-5-final/L1-ask-only.json`.
- **What happened:** (a) L2 turn 3: the driver gave only a finish time ('by 3 pm'); the model's `declare_eta` had no delay, which reset the case to 'needs information', and the driver was asked again for a delay they had given a turn earlier. (b) L1: a driver who said they were NOT late and only asked about slots had the ETA already on file 'declared' for them as if they had said it, silently upgrading a low-confidence estimate to a driver-declared one.
- **Why it matters:** Data quality of ETAs (decision 3: confidence and source) and clarification turns.
- **Fix or guardrail:** (a) A finish time alone keeps the existing estimate and just records the deadline. (b) A stated time not in the driver's current message is ignored with no write and no block, so options stay available.
- **Re-test result:** Run 4 L2 reaches options after the deadline; run 6 L1: `declare_eta` -> `recorded=False`, numbered options shown, 'Nothing is reserved'. Tests: `test_a_finish_time_alone_keeps_the_estimate_and_never_asks_for_the_delay_again`, `test_a_driver_who_is_not_late_cannot_have_an_eta_declared_for_them`.
- **Slide use:** Backup slide only.
- **Evidence format:** no trace image is included. The full conversation and tool calls are stored as text in `evidence/03-failures/ladder-run-6-l1-l6/L1-ask-only.json`.
