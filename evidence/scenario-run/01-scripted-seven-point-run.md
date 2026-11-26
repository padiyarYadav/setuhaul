# Scripted seven-point scenario run (2026-08-04T10:15:00+05:30, fresh copy of the supplied database)

Words are scripted, decisions are code. Zero model calls, zero cost.

## 1. A delay, with clarifying questions

| driver says                                     | code answers                                                                                                                      |
|-------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------|
| I'm running late.                               | ASK: About how many minutes late will you be in total, or what time do you expect to reach the gate?                              |
| Tyre burst, the repair takes 40 minutes.        | ASK: Is the repair time the total delay to your arrival, or will you need extra driving time after it is fixed? (no ETA invented) |
| About 90 minutes late in total, finish by 9 pm. | ETA 11:46 = max(plan 09:45, now 10:16) + 90 min; confidence LOW; latest finish 21:00                                              |

## 2. Later options, compared

| # | dock | start | end   | wait after ETA (min) |
|---|------|-------|-------|----------------------|
| 1 | D1   | 13:00 | 14:00 | 74                   |
| 2 | D2   | 13:00 | 14:00 | 74                   |
| 3 | D3   | 13:00 | 14:00 | 74                   |

Suggestions only: nothing is reserved by showing them.

## 3. Several requests on one facility, 4. Two drivers compete for the same capacity

| shipment | facility   | options shown (#1 .. #3)     |
|----------|------------|------------------------------|
| SHP1012  | FAC-JAI-01 | D1 13:00; D2 13:00; D3 13:00 |
| SHP1006  | FAC-JAI-01 | D2 12:00; D1 13:00; D2 13:00 |
| SHP1013  | FAC-JAI-01 | D2 12:00; D1 13:00; D2 13:00 |

Same slot offered as option 1 to more than one driver at once: D2 12:00 -> ['SHP1006', 'SHP1013']. All of them say 'Option 1' next.

| shipment | hold result | reason     | fresh alternatives offered |
|----------|-------------|------------|----------------------------|
| SHP1012  | HELD        | None       | 0                          |
| SHP1006  | HELD        | None       | 0                          |
| SHP1013  | REFUSED     | SLOT_TAKEN | 3                          |

| slot           | drivers holding it now |
|----------------|------------------------|
| D2 12:00-13:00 | SHP1006                |
| D1 13:00-14:00 | SHP1012                |

Slots with more than one HELD driver: 0 (must be 0)

## 5. An option changes or disappears, and the driver is told

Event: the dock of the held slot (D1 13:00-14:00) breaks down while the driver decides.

| driver says     | result  | what the driver is told                                                                       | new options |
|-----------------|---------|-----------------------------------------------------------------------------------------------|-------------|
| Yes, confirm it | REFUSED | option changed: BREAKDOWN on DOCK-JAI-D1 2026-08-04T13:00:00+05:30..2026-08-04T14:00:00+05:30 | 3           |

## 6. An escalation: reefer SHP1015, no feasible slot

| shipment | options found | outcome                                   | hand-off       | severity |
|----------|---------------|-------------------------------------------|----------------|----------|
| SHP1015  | 0             | ESCALATED to operations, no slot invented | EXC-1294cfb450 | HIGH     |

What the driver reads next (built from the records, in code):

> Your appointment (Dock D5, 17:00 to 18:00) is confirmed. The current slot (Dock D5, 17:00 to 18:00) may not work: the truck cannot reach the dock in time for that slot at the current ETA. Your case is with the operations team (no safe slot was available for you). A person will follow up. No slot is promised until they do. Your ETA on file is 18:30 (driver declared, medium confidence).

## 7. Optional: a scheduling-tool replan

NOT BUILT (decision 8, a stated gap): no facility-level replan or dispatch score. The offer-time priority policy (priority.py) is the only ordering logic. This step is shown as not built, not faked.

## Integrity check at the end of the run

| check                              | result |
|------------------------------------|--------|
| slots with two active appointments | 0      |
| slots with two live holds          | 0      |

## Edge cases from the supplied data (class guidance item 6)

| appointment | shipment | status               | current | slot           | priority | reason on record |
|-------------|----------|----------------------|---------|----------------|----------|------------------|
| APT1005     | SHP1005  | CONFIRMED            | 1       | D3 09:00-10:00 | HIGH     |                  |
| APT1013A    | SHP1013  | PENDING_CONFIRMATION | 1       | D2 11:00-12:00 | NORMAL   |                  |
| APT1014A    | SHP1014  | PENDING_CONFIRMATION | 1       | D1 11:00-12:00 | CRITICAL |                  |

| rule             | appointment | action   | reason          |
|------------------|-------------|----------|-----------------|
| a_release_lapsed | APT1013A    | RELEASED | PENDING_EXPIRED |

| rule                      | appointment | action                       | reason code       | detail                                                                 | compatible option offered |
|---------------------------|-------------|------------------------------|-------------------|------------------------------------------------------------------------|---------------------------|
| b_reject_unusable_pending | APT1014A    | REJECTED_ALTERNATIVE_OFFERED | DOCK_WEIGHT_LIMIT | Dock D1, 11:00 to 12:00: the load is above that dock's weight limit (a | D2 12:00-14:00            |

| rule             | appointment | action                       | reason code       | problem                                                      | proposed replacement (pending, needs approval) |
|------------------|-------------|------------------------------|-------------------|--------------------------------------------------------------|------------------------------------------------|
| c_flag_confirmed | APT1005     | FLAGGED_REPLACEMENT_PROPOSED | DOCK_WEIGHT_LIMIT | Dock D3, 09:00 to 10:00: the load is above that dock's weigh | APT-HLD-56e7b9f8bdca Dock D2, 11:00 to 12:00   |

| appointment          | shipment | status               | current | slot           | priority | reason on record                                     |
|----------------------|----------|----------------------|---------|----------------|----------|------------------------------------------------------|
| APT-HLD-56e7b9f8bdca | SHP1005  | PENDING_CONFIRMATION | 0       | D2 11:00-12:00 | HIGH     |                                                      |
| APT1005              | SHP1005  | CONFIRMED            | 1       | D3 09:00-10:00 | HIGH     |                                                      |
| APT1013A             | SHP1013  | CANCELLED            | 0       | D2 11:00-12:00 | NORMAL   | PENDING_EXPIRED                                      |
| APT1014A             | SHP1014  | REJECTED             | 0       | D1 11:00-12:00 | CRITICAL | SYSTEM_REJECTED_DOCK_WEIGHT_LIMIT: load 21000 kg exc |

| appointment          | shipment | status    | current | slot           | priority | reason on record                                     |
|----------------------|----------|-----------|---------|----------------|----------|------------------------------------------------------|
| APT-HLD-56e7b9f8bdca | SHP1005  | CONFIRMED | 1       | D2 11:00-12:00 | HIGH     |                                                      |
| APT1005              | SHP1005  | CANCELLED | 0       | D3 09:00-10:00 | HIGH     | RESCHEDULED                                          |
| APT1013A             | SHP1013  | CANCELLED | 0       | D2 11:00-12:00 | NORMAL   | PENDING_EXPIRED                                      |
| APT1014A             | SHP1014  | REJECTED  | 0       | D1 11:00-12:00 | CRITICAL | SYSTEM_REJECTED_DOCK_WEIGHT_LIMIT: load 21000 kg exc |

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
| c_flag_confirmed | APT1005     | FLAGGED_REPLACEMENT_PROPOSED | DOCK_WEIGHT_LIMIT | Dock D3, 09:00 to 10:00: the load is above that dock's weigh | APT-HLD-56e7b9f8bdca Dock D2, 11:00 to 12:00   |

What the warehouse sees in its request list: SHP1005 Dock D2, 11:00 to 12:00 (replaces existing booking, flagged: PROPOSED CHANGE APT1005: the load is above that dock's weigh)

**AFTER (rules a, b, c). The confirmed booking APT1005 is exactly as it was until the warehouse approves.**

| appointment          | shipment | status               | current | slot           | priority | reason on record                                     |
|----------------------|----------|----------------------|---------|----------------|----------|------------------------------------------------------|
| APT-HLD-56e7b9f8bdca | SHP1005  | PENDING_CONFIRMATION | 0       | D2 11:00-12:00 | HIGH     |                                                      |
| APT1005              | SHP1005  | CONFIRMED            | 1       | D3 09:00-10:00 | HIGH     |                                                      |
| APT1013A             | SHP1013  | CANCELLED            | 0       | D2 11:00-12:00 | NORMAL   | PENDING_EXPIRED                                      |
| APT1014A             | SHP1014  | REJECTED             | 0       | D1 11:00-12:00 | CRITICAL | SYSTEM_REJECTED_DOCK_WEIGHT_LIMIT: load 21000 kg exc |

Running the sweep again does nothing: 0 action(s) (idempotent).

The warehouse approves the proposal (APT-HLD-56e7b9f8bdca): ok=True. Only now does APT1005 give way:

**AFTER THE WAREHOUSE APPROVES**

| appointment          | shipment | status    | current | slot           | priority | reason on record                                     |
|----------------------|----------|-----------|---------|----------------|----------|------------------------------------------------------|
| APT-HLD-56e7b9f8bdca | SHP1005  | CONFIRMED | 1       | D2 11:00-12:00 | HIGH     |                                                      |
| APT1005              | SHP1005  | CANCELLED | 0       | D3 09:00-10:00 | HIGH     | RESCHEDULED                                          |
| APT1013A             | SHP1013  | CANCELLED | 0       | D2 11:00-12:00 | NORMAL   | PENDING_EXPIRED                                      |
| APT1014A             | SHP1014  | REJECTED  | 0       | D1 11:00-12:00 | CRITICAL | SYSTEM_REJECTED_DOCK_WEIGHT_LIMIT: load 21000 kg exc |

Slots with two active appointments at the end: 0 (must be 0).

