# Overlapping slots on one dock
- **Date/time:** 2026-11-20 (snapshot data 2026-08-04 +05:30)
- **What we did:** ran `01-overlapping-slots.sql` read-only against `data/setuhaul_work.db`.
- **What happened:** Clean result: no overlaps. Only identical windows are blocked by UNIQUE(dock_id,start,end).

```

```
Empty output = 0 rows (re-run 2026-11-20 confirmed the query executes).

- **Why it matters:** not covered by the two partial unique indexes; see `audit/findings.md`.
- **Fix or guardrail:** Keep an overlap check in the feasibility layer anyway.
- **Re-test result:** n/a (audit only, data is not cleaned).
- **Slide use:** data audit slide, one proof query per issue.
- **Evidence format:** the result is kept as text, not an image: query `evidence/01-data-audit/01-overlapping-slots.sql`, raw output `evidence/01-data-audit/01-overlapping-slots.txt`.
