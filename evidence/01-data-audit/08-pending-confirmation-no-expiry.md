# Pending confirmations have no expiry
- **Date/time:** 2026-11-20 (snapshot data 2026-08-04 +05:30)
- **What we did:** ran `08-pending-confirmation-no-expiry.sql` read-only against `data/setuhaul_work.db`.
- **What happened:** No expiry column; APT1013A and APT1014A pending, snapshot time not stored.

```
latest_ts_in_data        
-------------------------
2026-08-04T10:12:05+05:30
appointment_id  shipment_id  slot_id       booking_source  booked_at                  confirmed_at  warehouse_confirmation_ref  age_min_at_1015  min_since_slot_start
--------------  -----------  ------------  --------------  -------------------------  ------------  --------------------------  ---------------  --------------------
APT1013A        SHP1013      SLOT-JAI-018  DRIVER_CHAT     2026-08-04T09:32:00+05:30                                            43               -45                 
APT1014A        SHP1014      SLOT-JAI-004  DRIVER_CHAT     2026-08-04T09:52:00+05:30                                            23               -45                 
appointment_id  slot_start_ts              slot_end_ts                effective_eta_ts           slot_status  dock_id    
--------------  -------------------------  -------------------------  -------------------------  -----------  -----------
APT1013A        2026-08-04T11:00:00+05:30  2026-08-04T12:00:00+05:30  2026-08-04T11:00:00+05:30  OPEN         DOCK-JAI-D2
APT1014A        2026-08-04T11:00:00+05:30  2026-08-04T12:00:00+05:30  2026-08-04T11:25:00+05:30  OPEN         DOCK-JAI-D1
operational_message_id  appointment_id  channel  sent_at                    delivery_status  subject                              
----------------------  --------------  -------  -------------------------  ---------------  -------------------------------------
OM001                   APT1014A        EMAIL    2026-08-04T09:52:00+05:30  SENT             Urgent slot request for SHP1014      
OM002                   APT1013A        EMAIL    2026-08-04T09:32:00+05:30  QUEUED           Slot confirmation request for SHP1013
OM003                   APT1005         EMAIL    2026-08-04T09:21:00+05:30  DELIVERED        Dock D3 unavailable for waiting truck
OM004                   APT1015A        EMAIL    2026-08-04T16:25:00+05:30  FAILED           Reefer slot exception for SHP1015    
OM005                   APT1019         SMS      2026-08-04T10:11:00+05:30  DELIVERED                                             
```

- **Why it matters:** not covered by the two partial unique indexes; see `audit/findings.md`.
- **Fix or guardrail:** slot_holds.hold_expires_ts plus explicit now parameter; state the 30 min assumption.
- **Re-test result:** n/a (audit only, data is not cleaned).
- **Slide use:** data audit slide, one proof query per issue.
- **Evidence format:** the result is kept as text, not an image: query `evidence/01-data-audit/08-pending-confirmation-no-expiry.sql`, raw output `evidence/01-data-audit/08-pending-confirmation-no-expiry.txt`.
