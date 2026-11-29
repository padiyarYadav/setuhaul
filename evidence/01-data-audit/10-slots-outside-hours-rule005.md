# RULE005 21:00 boundary
- **Date/time:** 2026-11-20 (snapshot data 2026-08-04 +05:30)
- **What we did:** ran `10-slots-outside-hours-rule005.sql` read-only against `data/setuhaul_work.db`.
- **What happened:** Four OPEN slots start at exactly 21:00; SLOT-JAI-079 straddles the cutoff.

```
slot_status  n  MIN(slot_id)  MAX(slot_id)
-----------  -  ------------  ------------
BLOCKED      1  SLOT-JAI-070  SLOT-JAI-070
OPEN         4  SLOT-JAI-014  SLOT-JAI-056
slot_id       dock_id      slot_start_ts              slot_end_ts                slot_status
------------  -----------  -------------------------  -------------------------  -----------
SLOT-JAI-014  DOCK-JAI-D1  2026-08-04T21:00:00+05:30  2026-08-04T22:00:00+05:30  OPEN       
SLOT-JAI-028  DOCK-JAI-D2  2026-08-04T21:00:00+05:30  2026-08-04T22:00:00+05:30  OPEN       
SLOT-JAI-042  DOCK-JAI-D3  2026-08-04T21:00:00+05:30  2026-08-04T22:00:00+05:30  OPEN       
SLOT-JAI-056  DOCK-JAI-D4  2026-08-04T21:00:00+05:30  2026-08-04T22:00:00+05:30  OPEN       
SLOT-JAI-070  DOCK-JAI-D5  2026-08-04T21:00:00+05:30  2026-08-04T22:00:00+05:30  BLOCKED    
slot_id       dock_id      slot_start_ts              slot_end_ts                slot_status
------------  -----------  -------------------------  -------------------------  -----------
SLOT-JAI-079  DOCK-JAI-D6  2026-08-04T20:00:00+05:30  2026-08-04T21:30:00+05:30  OPEN       
t      COUNT(*)
-----  --------
slots  0       
eta    0       
chat   0       
facility_id  MIN(substr(slot_start_ts,12,5))  MAX(substr(slot_end_ts,12,5))  COUNT(*)
-----------  -------------------------------  -----------------------------  --------
FAC-GGN-01   09:00                            18:00                          27      
FAC-JAI-01   08:00                            22:00                          79      
```

- **Why it matters:** not covered by the two partial unique indexes; see `audit/findings.md`.
- **Fix or guardrail:** Treat start >= 21:00 as manual approval (escalate); state the boundary assumption.
- **Re-test result:** n/a (audit only, data is not cleaned).
- **Slide use:** data audit slide, one proof query per issue.
- **Evidence format:** the result is kept as text, not an image: query `evidence/01-data-audit/10-slots-outside-hours-rule005.sql`, raw output `evidence/01-data-audit/10-slots-outside-hours-rule005.txt`.
