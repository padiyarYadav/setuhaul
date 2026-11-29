# Dock overrun and gate-to-dock time
- **Date/time:** 2026-11-20 (snapshot data 2026-08-04 +05:30)
- **What we did:** ran `12-dock-overrun-and-gate-to-dock.sql` read-only against `data/setuhaul_work.db`.
- **What happened:** APT1002 projects to 09:18 while APT1004 holds the next D2 slot (ETA 09:20); gate-to-dock based on n=2.

```
checkin_id  shipment_id  actual_dock_id  unload_start_ts            expected_unload_min  projected_unload_end_ist  next_slot     slot_start_ts              next_appt  shipment_id  next_eta                 
----------  -----------  --------------  -------------------------  -------------------  ------------------------  ------------  -------------------------  ---------  -----------  -------------------------
CHK1002     SHP1002      DOCK-JAI-D2     2026-08-04T08:08:00+05:30  70                   2026-08-04T09:18          SLOT-JAI-016  2026-08-04T09:00:00+05:30  APT1004    SHP1004      2026-08-04T09:20:00+05:30
checkin_id  shipment_id  gate_to_dock_min  dock_to_unload_min  actual_unload_min  expected_unload_min
----------  -----------  ----------------  ------------------  -----------------  -------------------
CHK1001     SHP1001      20                5                   42                 50                 
CHK1002     SHP1002      7                 3                                      70                 
CHK1003     SHP1003                                                               45                 
CHK1004     SHP1004                                                               60                 
CHK1005     SHP1005                                                               75                 
t             MAX(updated_at)          
------------  -------------------------
appointments  2026-08-04T16:30:00+05:30
shipments     2026-08-04T16:30:00+05:30
chat          2026-08-04T16:24:08+05:30
eta           2026-08-04T16:25:00+05:30
opmsg         2026-08-04T16:25:00+05:30
```

- **Why it matters:** not covered by the two partial unique indexes; see `audit/findings.md`.
- **Fix or guardrail:** Model unload overrun; gate-to-dock per facility is an assumption.
- **Re-test result:** n/a (audit only, data is not cleaned).
- **Slide use:** data audit slide, one proof query per issue.
- **Evidence format:** the result is kept as text, not an image: query `evidence/01-data-audit/12-dock-overrun-and-gate-to-dock.sql`, raw output `evidence/01-data-audit/12-dock-overrun-and-gate-to-dock.txt`.
