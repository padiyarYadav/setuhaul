# Terminal rows still current
- **Date/time:** 2026-11-20 (snapshot data 2026-08-04 +05:30)
- **What we did:** ran `09-terminal-rows-still-current.sql` read-only against `data/setuhaul_work.db`.
- **What happened:** Clean: no NO_SHOW/CANCELLED row is current. replaced_appointment_id is NULL on all rows.

```
appointment_status    is_current  COUNT(*)
--------------------  ----------  --------
CANCELLED             0           4       
COMPLETED             1           1       
CONFIRMED             1           11      
IN_PROGRESS           1           1       
NO_SHOW               0           1       
PENDING_CONFIRMATION  1           2       
shipment_id  current_status  appts                   
-----------  --------------  ------------------------
SHP1012      IN_TRANSIT      APT1012A:CANCELLED:cur=0
SHP1016      IN_TRANSIT      APT1016A:CANCELLED:cur=0
SHP1018      ASSIGNED        APT1018:NO_SHOW:cur=0   
SHP1021      ASSIGNED                                
rows_with_replaced_id
---------------------
0                    
appointment_id  slot_id       appointment_status  is_current
--------------  ------------  ------------------  ----------
APT1007         SLOT-JAI-003  CONFIRMED           1         
APT1012A        SLOT-JAI-003  CANCELLED           0         
appointment_id  appointment_status  shipment_id  current_status
--------------  ------------------  -----------  --------------
APT1012A        CANCELLED           SHP1012      IN_TRANSIT    
APT1016A        CANCELLED           SHP1016      IN_TRANSIT    
APT1018         NO_SHOW             SHP1018      ASSIGNED      
appointment_id  slot_start_ts              updated_at                 checkin_id
--------------  -------------------------  -------------------------  ----------
APT1018         2026-08-04T12:00:00+05:30  2026-08-04T12:35:00+05:30            
```

- **Why it matters:** not covered by the two partial unique indexes; see `audit/findings.md`.
- **Fix or guardrail:** None needed; reschedule must set replaced_appointment_id.
- **Re-test result:** n/a (audit only, data is not cleaned).
- **Slide use:** data audit slide, one proof query per issue.
- **Evidence format:** the result is kept as text, not an image: query `evidence/01-data-audit/09-terminal-rows-still-current.sql`, raw output `evidence/01-data-audit/09-terminal-rows-still-current.txt`.
