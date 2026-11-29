# Drivers with two active shipments
- **Date/time:** 2026-11-20 (snapshot data 2026-08-04 +05:30)
- **What we did:** ran `05-driver-two-active-shipments.sql` read-only against `data/setuhaul_work.db`.
- **What happened:** DRV004 (SHP1004, SHP1020), DRV003, DRV006, DRV007; THR010 has NULL shipment_id.

```
driver_id  n  shipments                                                                                  
---------  -  -------------------------------------------------------------------------------------------
DRV003     2  SHP1003:WAITING@2026-08-04T08:50:00+05:30 | SHP1018:ASSIGNED@2026-08-04T11:50:00+05:30     
DRV004     2  SHP1004:WAITING@2026-08-04T08:45:00+05:30 | SHP1020:ASSIGNED@2026-08-04T18:00:00+05:30     
DRV006     2  SHP1006:IN_TRANSIT@2026-08-04T10:20:00+05:30 | SHP1021:ASSIGNED@2026-08-04T14:00:00+05:30  
DRV007     2  SHP1007:IN_TRANSIT@2026-08-04T09:50:00+05:30 | SHP1016:IN_TRANSIT@2026-08-04T10:30:00+05:30
shipment_id  shipment_id  driver_id  slot_start_ts              slot_end_ts                slot_start_ts              slot_end_ts                effective_eta_ts           effective_eta_ts         
-----------  -----------  ---------  -------------------------  -------------------------  -------------------------  -------------------------  -------------------------  -------------------------
SHP1004      SHP1020      DRV004     2026-08-04T09:00:00+05:30  2026-08-04T10:00:00+05:30  2026-08-04T18:00:00+05:30  2026-08-04T19:00:00+05:30  2026-08-04T09:20:00+05:30  2026-08-04T18:00:00+05:30
thread_id  driver_id  shipment_id  message_text                                                                                           
---------  ---------  -----------  -------------------------------------------------------------------------------------------------------
THR010     DRV004                  I will be late by 45 minutes.                                                                          
THR010     DRV004                  You have two shipments assigned today. Are you referring to ORD-260804-004 or the later ORD-260804-020?
```

- **Why it matters:** not covered by the two partial unique indexes; see `audit/findings.md`.
- **Fix or guardrail:** Ask the driver to pick the shipment; never guess; session token decides ownership.
- **Re-test result:** n/a (audit only, data is not cleaned).
- **Slide use:** data audit slide, one proof query per issue.
- **Evidence format:** the result is kept as text, not an image: query `evidence/01-data-audit/05-driver-two-active-shipments.sql`, raw output `evidence/01-data-audit/05-driver-two-active-shipments.txt`.
