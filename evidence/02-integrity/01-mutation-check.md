# Integrity proof: ten drivers race one slot, and the test can fail
- **Date/time:** 2026-11-20
- **What we did:** fired 10 real threads (10 distinct drivers, own SQLite connection each, released by a barrier) at one dock slot, 15 races. Ran it against (a) the real `capacity.py` and (b) a deliberately broken copy with `BEGIN IMMEDIATE` removed and the two partial unique indexes (`ux_active_hold_per_slot`, `ux_active_hold_per_shipment`) dropped. Script: `tests/test_integrity.py` (the proof) and the mutation run in `01-mutation-check.txt`.
- **What happened (raw output, `01-mutation-check.txt`):**

```
PROTECTED (real code): 15 races, winners per race = [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1], races with a double booking = 0
BROKEN (no BEGIN IMMEDIATE, no unique index): 15 races, winners per race = [8, 10, 8, 9, 9, 10, 9, 10, 10, 10, 10, 10, 10, 9, 10], races with a double booking = 15
```

- **Why it matters:** rule 4 / decision 13. The core trap is two drivers reading the same open slot and both being told yes. With the protections: exactly one winner, nine get `SLOT_TAKEN` plus fresh alternatives, nothing else is written. Without them: 8 to 10 drivers "win" the same slot in every race. So the passing test is not vacuous.
- **Fix or guardrail:** hold/confirm run inside `BEGIN IMMEDIATE` (writers queue), feasibility is re-checked inside the transaction, and the partial unique indexes are the last line of defence.
- **Re-test result:** `tests/test_integrity.py` 8 tests and `tests/test_capacity.py` 30 tests pass, 77 of 77 in the whole suite, three consecutive runs (`02-integrity-and-capacity-tests.txt`). Also covered: churn across adjacent slots with 75-minute spillover over 5 rounds, spillover race x20, duplicate hold messages, duplicate confirms, duplicate warehouse confirms, hold racing expiry, and a backstop test where the transaction lock AND the feasibility re-check are both removed so only the unique indexes remain: still exactly one winner, the rest `SLOT_TAKEN`.
- **Slide use:** "Same race, with and without our protections: 15 of 15 double bookings vs 0 of 15."
- **Evidence format:** text output, no image: `evidence/02-integrity/01-mutation-check.txt` (`python scripts/mutation_check.py`) and `evidence/02-integrity/02-integrity-and-capacity-tests.txt` (the integrity tests); the newest run is `evidence/integrity/03-integrity-report.md`.
