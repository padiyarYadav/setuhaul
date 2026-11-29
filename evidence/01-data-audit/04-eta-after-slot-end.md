# ETA later than slot end
- **Date/time:** 2026-11-20 (snapshot data 2026-08-04 +05:30)
- **What we did:** ran `04-eta-after-slot-end.sql` read-only against `data/setuhaul_work.db`.
- **What happened:** APT1006 and APT1015A arrive after their slot ends; 4 unloads exceed slot length.

```
appointment_id  shipment_id  appointment_status  slot_id       dock_id      slot_start_ts              slot_end_ts                effective_eta_ts           eta_source       eta_confidence  min_after_slot_end  slot_len_min  expected_unload_min
--------------  -----------  ------------------  ------------  -----------  -------------------------  -------------------------  -------------------------  ---------------  --------------  ------------------  ------------  -------------------
APT1006         SHP1006      CONFIRMED           SLOT-JAI-045  DOCK-JAI-D4  2026-08-04T10:00:00+05:30  2026-08-04T11:00:00+05:30  2026-08-04T11:20:00+05:30  DRIVER_DECLARED  HIGH            20                  60            45                 
APT1015A        SHP1015      CONFIRMED           SLOT-JAI-066  DOCK-JAI-D5  2026-08-04T17:00:00+05:30  2026-08-04T18:00:00+05:30  2026-08-04T18:30:00+05:30  DRIVER_DECLARED  HIGH            30                  60            60                 
appointment_id  shipment_id  expected_unload_min  slot_len_min
--------------  -----------  -------------------  ------------
APT1002         SHP1002      70                   60          
APT1004         SHP1004      60                   60          
APT1005         SHP1005      75                   60          
APT1007         SHP1007      60                   60          
APT1009         SHP1009      75                   60          
APT1014A        SHP1014      75                   60          
APT1020         SHP1020      60                   60          
```

- **Why it matters:** not covered by the two partial unique indexes; see `audit/findings.md`.
- **Fix or guardrail:** Rule: arrival (max(ETA, now)+gate-to-dock) <= slot start and unload fits the slot.
- **Re-test result:** n/a (audit only, data is not cleaned).
- **Slide use:** data audit slide, one proof query per issue.
- **Evidence format:** the result is kept as text, not an image: query `evidence/01-data-audit/04-eta-after-slot-end.sql`, raw output `evidence/01-data-audit/04-eta-after-slot-end.txt`.
