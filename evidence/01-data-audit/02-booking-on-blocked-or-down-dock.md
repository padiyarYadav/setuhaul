# Confirmed bookings on a down dock
- **Date/time:** 2026-11-20 (snapshot data 2026-08-04 +05:30)
- **What we did:** ran `02-booking-on-blocked-or-down-dock.sql` read-only against `data/setuhaul_work.db`.
- **What happened:** APT1005 is CONFIRMED on an OPEN slot during breakdown DEVT001; DEVT003 overlaps APT1002/APT1004.

```
appointment_id  shipment_id  appointment_status  slot_id       slot_status  slot_start_ts              slot_end_ts                dock_event_id  event_type          event_start_ts             event_end_ts             
--------------  -----------  ------------------  ------------  -----------  -------------------------  -------------------------  -------------  ------------------  -------------------------  -------------------------
APT1005         SHP1005      CONFIRMED           SLOT-JAI-030  OPEN         2026-08-04T09:00:00+05:30  2026-08-04T10:00:00+05:30  DEVT001        BREAKDOWN           2026-08-04T09:15:00+05:30  2026-08-04T13:00:00+05:30
APT1002         SHP1002      IN_PROGRESS         SLOT-JAI-015  OPEN         2026-08-04T08:00:00+05:30  2026-08-04T09:00:00+05:30  DEVT003        CAPACITY_REDUCTION  2026-08-04T08:00:00+05:30  2026-08-04T09:20:00+05:30
APT1004         SHP1004      CONFIRMED           SLOT-JAI-016  OPEN         2026-08-04T09:00:00+05:30  2026-08-04T10:00:00+05:30  DEVT003        CAPACITY_REDUCTION  2026-08-04T08:00:00+05:30  2026-08-04T09:20:00+05:30
dock_event_id  event_type          slot_id       slot_status  slot_start_ts              slot_end_ts              
-------------  ------------------  ------------  -----------  -------------------------  -------------------------
DEVT001        BREAKDOWN           SLOT-JAI-030  OPEN         2026-08-04T09:00:00+05:30  2026-08-04T10:00:00+05:30
DEVT003        CAPACITY_REDUCTION  SLOT-JAI-015  OPEN         2026-08-04T08:00:00+05:30  2026-08-04T09:00:00+05:30
DEVT003        CAPACITY_REDUCTION  SLOT-JAI-016  OPEN         2026-08-04T09:00:00+05:30  2026-08-04T10:00:00+05:30
checkin_id  shipment_id  actual_dock_id  queue_state               notes                                                   
----------  -----------  --------------  ------------------------  --------------------------------------------------------
CHK1005     SHP1005                      WAITING_DOCK_UNAVAILABLE  Assigned dock D3 failed before truck could be called in.
```

- **Why it matters:** not covered by the two partial unique indexes; see `audit/findings.md`.
- **Fix or guardrail:** Feasibility checks dock_status_events, not only slot_status; re-check at confirm time; escalate affected bookings.
- **Re-test result:** n/a (audit only, data is not cleaned).
- **Slide use:** data audit slide, one proof query per issue.
- **Evidence format:** the result is kept as text, not an image: query `evidence/01-data-audit/02-booking-on-blocked-or-down-dock.sql`, raw output `evidence/01-data-audit/02-booking-on-blocked-or-down-dock.txt`.
