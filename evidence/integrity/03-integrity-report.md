# Integrity proof run, 2026-11-29 14:01 (zero paid calls, scripted model)

Race through POST /chat: 30 repeats x 2 variants (bad-data sweep off, on) = 60 races, each with N drivers answering 'option 1' at the same instant for ONE slot.

| measure | result |
|---|---|
| races | 60 |
| requests sent | 480 (8 per race) |
| holds granted on the contested slot (the booking step the race decides) | 60 (one per race) |
| double bookings | 0 |
| server errors (HTTP 5xx) | 0 |
| repeats | 30 |
| capacity-layer suite (10 drivers on one slot, churn, spillover, duplicate holds/confirms, hold racing expiry, unique-index backstop) | 8 passed in 1.86s |

**Verdict: PASS.** Every loser got fresh alternatives in the conversation and wrote nothing (asserted inside the tests).

Files: `tests/test_concurrency_http.py`, `tests/test_integrity.py`. Mutation check (same race without the protections): `evidence/02-integrity/01-mutation-check.md`.
