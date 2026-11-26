# Edge cases from the supplied data (class guidance item 6): before and after

Fresh copy of the supplied snapshot, time 2026-08-04T10:15:00+05:30. Pre-written rules in reconcile.py, no model. The supplied database file is never modified.

Proof the data is bad (SQL: scripts/audit_bad_data.py, audit/findings.md): no two shipments share a confirmed slot (the supplied unique index forbids it), but the three cases below are real.

**BEFORE**

| appointment | shipment | status               | current | slot           | priority | reason on record |
|-------------|----------|----------------------|---------|----------------|----------|------------------|
| APT1005     | SHP1005  | CONFIRMED            | 1       | D3 09:00-10:00 | HIGH     |                  |
| APT1013A    | SHP1013  | PENDING_CONFIRMATION | 1       | D2 11:00-12:00 | NORMAL   |                  |
| APT1014A    | SHP1014  | PENDING_CONFIRMATION | 1       | D1 11:00-12:00 | CRITICAL |                  |

The next waiting truck (SHP1003, ETA 10:40) is offered, BEFORE: D2 12:00; D1 13:00; D2 13:00

## a) APT1013A, a pending hold that lapsed at 10:02 and still holds D2 11:00: released by the 30-minute rule

| rule             | appointment | action   | reason          |
|------------------|-------------|----------|-----------------|
| a_release_lapsed | APT1013A    | RELEASED | PENDING_EXPIRED |

The next waiting truck is now offered, AFTER: D2 11:00; D2 12:00; D1 13:00  (D2 11:00 is free again)

Driver notice to DRV013: Your request for Dock D2 at 11:00 was not confirmed by the warehouse in time and has lapsed. Ask for new options if you still need a slot.

## b) APT1014A, CRITICAL pending, 21,000 kg on D1 (limit 20,000 kg), ETA 11:25 after the 11:00 start: rejected with a reason code, compatible slot offered

| rule                      | appointment | action                       | reason code       | detail                                                                 | compatible option offered |
|---------------------------|-------------|------------------------------|-------------------|------------------------------------------------------------------------|---------------------------|
| b_reject_unusable_pending | APT1014A    | REJECTED_ALTERNATIVE_OFFERED | DOCK_WEIGHT_LIMIT | Dock D1, 11:00 to 12:00: the load is above that dock's weight limit (a | D2 12:00-14:00            |

Driver notice to DRV014: Your request for Dock D1, 11:00 to 12:00 was rejected: the load is above that dock's weight limit. A compatible option: D2 12:00 to 14:00. Say option 1 to hold it.

## c) APT1005, CONFIRMED on D3 (breakdown 09:15-13:00, and the 20,500 kg load is over D3's 20,000 kg limit): flagged, never changed, replacement proposed for approval

| rule             | appointment | action                       | reason code       | problem                                                      | proposed replacement (pending, needs approval) |
|------------------|-------------|------------------------------|-------------------|--------------------------------------------------------------|------------------------------------------------|
| c_flag_confirmed | APT1005     | FLAGGED_REPLACEMENT_PROPOSED | DOCK_WEIGHT_LIMIT | Dock D3, 09:00 to 10:00: the load is above that dock's weigh | APT-HLD-3e01331a3792 Dock D2, 11:00 to 12:00   |

What the warehouse sees in its request list: SHP1005 Dock D2, 11:00 to 12:00 (replaces existing booking, flagged: PROPOSED CHANGE APT1005: the load is above that dock's weigh)

**AFTER (rules a, b, c). The confirmed booking APT1005 is exactly as it was until the warehouse approves.**

| appointment          | shipment | status               | current | slot           | priority | reason on record                                     |
|----------------------|----------|----------------------|---------|----------------|----------|------------------------------------------------------|
| APT-HLD-3e01331a3792 | SHP1005  | PENDING_CONFIRMATION | 0       | D2 11:00-12:00 | HIGH     |                                                      |
| APT1005              | SHP1005  | CONFIRMED            | 1       | D3 09:00-10:00 | HIGH     |                                                      |
| APT1013A             | SHP1013  | CANCELLED            | 0       | D2 11:00-12:00 | NORMAL   | PENDING_EXPIRED                                      |
| APT1014A             | SHP1014  | REJECTED             | 0       | D1 11:00-12:00 | CRITICAL | SYSTEM_REJECTED_DOCK_WEIGHT_LIMIT: load 21000 kg exc |

Running the sweep again does nothing: 0 action(s) (idempotent).

The warehouse approves the proposal (APT-HLD-3e01331a3792): ok=True. Only now does APT1005 give way:

**AFTER THE WAREHOUSE APPROVES**

| appointment          | shipment | status    | current | slot           | priority | reason on record                                     |
|----------------------|----------|-----------|---------|----------------|----------|------------------------------------------------------|
| APT-HLD-3e01331a3792 | SHP1005  | CONFIRMED | 1       | D2 11:00-12:00 | HIGH     |                                                      |
| APT1005              | SHP1005  | CANCELLED | 0       | D3 09:00-10:00 | HIGH     | RESCHEDULED                                          |
| APT1013A             | SHP1013  | CANCELLED | 0       | D2 11:00-12:00 | NORMAL   | PENDING_EXPIRED                                      |
| APT1014A             | SHP1014  | REJECTED  | 0       | D1 11:00-12:00 | CRITICAL | SYSTEM_REJECTED_DOCK_WEIGHT_LIMIT: load 21000 kg exc |

Slots with two active appointments at the end: 0 (must be 0).

