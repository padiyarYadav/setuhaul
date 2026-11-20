# Judged measures from the database (as of 2026-08-04T10:15:00+05:30)

Computed by `scripts/metrics_from_db.py`: read-only, no model, definitions in the script header.

| Measure | Value |
|---|---|
| Time to usable outcome (minutes) | median 0.0, max 0.2 over 3 thread(s) |
| Resolved without a human | 0 of 3 (0%) |
| Conflicting or duplicate allocations (must be 0) | 0  (two live holds on a slot 0, two active appointments on a slot 0, two current appointments for a shipment 0) |
| Options found infeasible later | 0 |
| Average driver wait after rescheduling (minutes after ETA) | n/a |
| Slot utilisation | FAC-GGN-01: 0/27 (0%); FAC-JAI-01: 12/79 (15%) |
| Priority-policy violations | 0 |
| Clarification turns per case | 0.33 |

## Provenance and limits
- Source: a copy of the work database after the manual test sessions of 2026-11-20 (3 driver threads, real clock). It is a handful of threads, so the figures illustrate the method, they are not results.
- Feasibility checks (priority measure) use the demo snapshot time; stored hold and message times are real-clock times, so time-to-outcome is real elapsed time.
- Bigger controlled numbers (real-model ladder): evidence/06-scenario-run/measures-final-run.md. This script computes the same measures from the database, so a live demo session can be measured right after it ends.
- No double allocation is also proven by tests/test_integrity.py and tests/test_concurrency_http.py (evidence/integrity/).
