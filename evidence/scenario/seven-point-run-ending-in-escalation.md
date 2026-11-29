# Scripted seven-point scenario run (2026-08-04T10:15:00+05:30, fresh copy of the supplied database)

Words are scripted, decisions are code. Zero model calls, zero cost.

## 1. A delay, with clarifying questions

| driver says                                     | code answers                                                                                                                      |
|-------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------|
| I'm running late.                               | ASK: About how many minutes late will you be in total, or what time do you expect to reach the gate?                              |
| Tyre burst, the repair takes 40 minutes.        | ASK: Is the repair time the total delay to your arrival, or will you need extra driving time after it is fixed? (no ETA invented) |
| About 90 minutes late in total, finish by 9 pm. | ETA 12:59 = max(plan 09:45, now 10:16) + 90 min; confidence LOW; latest finish 21:00                                              |

**Chat transcript, point 1** (the driver's words are scripted; the assistant's wording is built in code from the tool results, no model)

SHP1012 / DRV012 (conversation THR002):

1. [09:29] **DRIVER:** Tyre repaired. I can reach 11:10. I need to leave the warehouse before 1:30 for another pickup. (from the supplied history)
2. [09:29] **ASSISTANT:** Understood. Should 1:30 PM be treated as the latest gate-out time or the latest unloading start time? (from the supplied history)
3. [10:15] **DRIVER:** I'm running late.
4. [10:15] **ASSISTANT:** About how many minutes late will you be in total, or what time do you expect to reach the gate?
5. [10:15] **DRIVER:** Tyre burst, the repair takes 40 minutes.
6. [10:15] **ASSISTANT:** Is the repair time the total delay to your arrival, or will you need extra driving time after it is fixed?
7. [10:16] **DRIVER:** About 90 minutes late in total. I must finish unloading by 9 pm.
8. [10:16] **ASSISTANT:** Noted: you should reach the gate about 12:59 (confidence LOW) and must finish by 21:00. Shall I look for a later slot?

## 2. Later options, compared

| # | dock | start | end   | wait after ETA (min) |
|---|------|-------|-------|----------------------|
| 1 | D1   | 14:00 | 15:00 | 61                   |
| 2 | D2   | 14:00 | 15:00 | 61                   |
| 3 | D3   | 14:00 | 15:00 | 61                   |

Suggestions only: nothing is reserved by showing them.

**Chat transcript, point 2** (the driver's words are scripted; the assistant's wording is built in code from the tool results, no model)

SHP1012 / DRV012 (conversation THR002):

9. [10:16] **DRIVER:** What can I get?
10. [10:16] **ASSISTANT:** Here are your later options. 1. Dock D1 14:00-15:00; 2. Dock D2 14:00-15:00; 3. Dock D3 14:00-15:00. Say the number you want; nothing is held until you do.

## 3. Several requests on one facility, 4. Two drivers compete for the same capacity

| shipment | facility   | options shown (#1 .. #3)     |
|----------|------------|------------------------------|
| SHP1012  | FAC-JAI-01 | D2 14:00; D3 14:00; D4 14:00 |
| SHP1006  | FAC-JAI-01 | D1 14:00; D2 14:00; D3 14:00 |
| SHP1013  | FAC-JAI-01 | D2 12:00; D1 13:00; D2 13:00 |

Same slot offered as option 1 to more than one driver at once: none. All of them say 'Option 1' next.

| shipment | hold result | reason | fresh alternatives offered |
|----------|-------------|--------|----------------------------|
| SHP1012  | HELD        | None   | 0                          |
| SHP1006  | HELD        | None   | 0                          |
| SHP1013  | HELD        | None   | 0                          |

| slot           | drivers holding it now |
|----------------|------------------------|
| D1 14:00-15:00 | SHP1006                |
| D2 12:00-13:00 | SHP1013                |
| D2 14:00-15:00 | SHP1012                |

Slots with more than one HELD driver: 0 (must be 0)

**Chat transcript, points 3 and 4 (the three drivers)** (the driver's words are scripted; the assistant's wording is built in code from the tool results, no model)

SHP1012 / DRV012 (conversation THR002):

11. [10:16] **DRIVER:** options please
12. [10:16] **ASSISTANT:** Here are your later options. 1. Dock D2 14:00-15:00; 2. Dock D3 14:00-15:00; 3. Dock D4 14:00-15:00. Say the number you want.
13. [10:17] **DRIVER:** Option 1
14. [10:17] **ASSISTANT:** Held for you: Dock D2 14:00-15:00. Say yes to confirm; the warehouse still has to approve it.

SHP1006 / DRV006 (conversation THR009):

1. [09:35] **DRIVER:** Traffic after Shahpura. Reaching around 11:20. Any slot after 12? (from the supplied history)
2. [10:15] **DRIVER:** About an hour late, finish by 9 pm.
3. [10:15] **ASSISTANT:** Noted: you should reach the gate about 12:48 and must finish by 21:00. Shall I look for a later slot?
4. [10:15] **DRIVER:** options please
5. [10:15] **ASSISTANT:** Here are your later options. 1. Dock D1 14:00-15:00; 2. Dock D2 14:00-15:00; 3. Dock D3 14:00-15:00. Say the number you want.
6. [10:16] **DRIVER:** Option 1
7. [10:16] **ASSISTANT:** Held for you: Dock D1 14:00-15:00. Say yes to confirm; the warehouse still has to approve it.

SHP1013 / DRV013 (conversation THR003):

1. [09:19] **DRIVER:** I am late by one hour. (from the supplied history)
2. [09:19] **ASSISTANT:** Does one hour mean your new arrival time is 11:00 AM, or that the delay may continue for another hour? (from the supplied history)
3. [10:15] **DRIVER:** 40 minutes late, finish by 9 pm.
4. [10:15] **ASSISTANT:** Noted: you should reach the gate about 10:55 and must finish by 21:00. Shall I look for a later slot?
5. [10:15] **DRIVER:** options please
6. [10:15] **ASSISTANT:** Here are your later options. 1. Dock D2 12:00-13:00; 2. Dock D1 13:00-14:00; 3. Dock D2 13:00-14:00. Say the number you want.
7. [10:16] **DRIVER:** Option 1
8. [10:16] **ASSISTANT:** Held for you: Dock D2 12:00-13:00. Say yes to confirm; the warehouse still has to approve it.

## 5. An option changes or disappears, and the driver is told

Event: the dock of the held slot (D2 14:00-15:00) breaks down while the driver decides.

| driver says     | result  | what the driver is told                                                                       | new options |
|-----------------|---------|-----------------------------------------------------------------------------------------------|-------------|
| Yes, confirm it | REFUSED | option changed: BREAKDOWN on DOCK-JAI-D2 2026-08-04T14:00:00+05:30..2026-08-04T15:00:00+05:30 | 3           |

**Chat transcript, point 5** (the driver's words are scripted; the assistant's wording is built in code from the tool results, no model)

SHP1012 / DRV012 (conversation THR002):

15. [10:19] **DRIVER:** Yes, confirm it
16. [10:19] **ASSISTANT:** That option changed: option changed: BREAKDOWN on DOCK-JAI-D2 2026-08-04T14:00:00+05:30..2026-08-04T15:00:00+05:30. New options: 1. Dock D3 14:00-15:00; 2. Dock D4 14:00-15:00; 3. Dock D1 15:00-16:00

## 6. An escalation: reefer SHP1015, no feasible slot

| shipment | options found | outcome                                   | hand-off       | severity |
|----------|---------------|-------------------------------------------|----------------|----------|
| SHP1015  | 0             | ESCALATED to operations, no slot invented | EXC-0fa43895c7 | HIGH     |

What the driver reads next (built from the records, in code):

> Your appointment (Dock D5, 17:00 to 18:00) is confirmed. The current slot (Dock D5, 17:00 to 18:00) may not work: the truck cannot reach the dock in time for that slot at the current ETA. Your case is with the operations team (no safe slot was available for you). A person will follow up. No slot is promised until they do. Your ETA on file is 18:30 (driver declared, low confidence).

**Chat transcript, point 6 (the escalation)** (the driver's words are scripted; the assistant's wording is built in code from the tool results, no model)

SHP1015 / DRV015 (conversation THR-f29d308cd0):

1. [10:15] **DRIVER:** My reefer unit failed. I'll reach by 6:30 pm and must finish by 9 pm.
2. [10:15] **ASSISTANT:** Noted: you should reach the gate about 18:30 and must finish by 21:00. Let me check the docks.
3. [10:15] **ASSISTANT:** Your appointment (Dock D5, 17:00 to 18:00) is confirmed. The current slot (Dock D5, 17:00 to 18:00) may not work: the truck cannot reach the dock in time for that slot at the current ETA. Your case is with the operations team (no safe slot was available for you). A person will follow up. No slot is promised until they do. Your ETA on file is 18:30 (driver declared, low confidence).

## 6b. One hand-off per shipment and reason

The same driver reports the same problem again (same conversation, then a NEW conversation after the old one was handed over), and a different problem (safety) comes in.

| reason           | open hand-offs for SHP1015 | hand-off id    | severity |
|------------------|----------------------------|----------------|----------|
| NO_FEASIBLE_SLOT | 1                          | EXC-0fa43895c7 | HIGH     |
| SAFETY           | 1                          | EXC-86885aaf20 | CRITICAL |

The no-slot case was reported 3 times (twice in one conversation, once in a new one): still ONE open hand-off, refreshed 2 time(s) with the newest summary; the safety report is a NEW reason, so it is a second case with its own CRITICAL severity. The first summary is kept in the record.

## The rest of the morning (scripted drivers, so the judged measures below are not an empty sample)

| shipment | what happened            | outcome             | wait                  |
|----------|--------------------------|---------------------|-----------------------|
| SHP1007  | held option 1 (D1 13:00) | warehouse CONFIRMED | wait 59 min after ETA |
| SHP1009  | held option 1 (D4 12:00) | warehouse CONFIRMED | wait 45 min after ETA |
| SHP1017  | held option 1 (D4 14:00) | CONFIRMED_PENDING   | wait 45 min after ETA |
| SHP1020  | held option 1 (D1 20:00) | CONFIRMED_PENDING   | wait 70 min after ETA |

## 7. A facility replan: an early, a late and an unloading truck, the priority score against first come first served

Point 7 is a facility-level proposal, not a conversation, so there is no chat transcript: the tables below are its full output.

Facility FAC-JAI-01 at 10:15 on the supplied snapshot. Objective: less waiting for the trucks that matter most, fewer missed appointments, fewer changes to promised schedules. A PROPOSAL: it reads structured data, writes nothing, and every change would still go through the hold, request and warehouse-confirm path.

- **Unloading truck (fixed):** SHP1002 (unloading since 08:00, planned to finish 09:10: a fixed task, never moved; on this snapshot that is already over at 10:15, so it blocks nothing now: shown for completeness)
- **Early truck (unchanged):** SHP1011 (ETA 10:45, slot 11:00: keeps its appointment)
- **Late trucks (replanned):** 12
- On time but tight (kept, not in the plan): 0. Not in the plan at all: shipments without an active appointment (finished, cancelled, not yet booked).

This step is a COUNTERFACTUAL on the untouched 10:15 snapshot (a separate fresh copy), not on the database the morning above has already changed.

| late truck | score | why its appointment fails                                                | first come first served | score order             |
|------------|-------|--------------------------------------------------------------------------|-------------------------|-------------------------|
| SHP1009    | 320   | the truck cannot reach the dock in time for that slot at the current ETA | D1 14:00 (wait 190 min) | D2 12:00 (wait 70 min)  |
| SHP1014    | 320   | the load is above that dock's weight limit                               | D2 15:00 (wait 215 min) | D4 13:00 (wait 95 min)  |
| SHP1010    | 235   | the truck cannot reach the dock in time for that slot at the current ETA | D5 12:00 (wait 65 min)  | D5 12:00 (wait 65 min)  |
| SHP1015    | 235   | the truck cannot reach the dock in time for that slot at the current ETA | no slot: hand-off       | no slot: hand-off       |
| SHP1006    | 230   | the truck cannot reach the dock in time for that slot at the current ETA | D3 13:00 (wait 100 min) | D1 13:00 (wait 100 min) |
| SHP1005    | 220   | the load is above that dock's weight limit                               | D2 13:00 (wait 235 min) | D2 14:00 (wait 295 min) |
| SHP1004    | 130   | the slot is taken by a spillover or another booking                      | D1 13:00 (wait 220 min) | D3 13:00 (wait 220 min) |
| SHP1007    | 120   | the truck cannot reach the dock in time for that slot at the current ETA | D4 13:00 (wait 190 min) | D1 14:00 (wait 250 min) |
| SHP1020    | 120   | the truck cannot reach the dock in time for that slot at the current ETA | D1 19:00 (wait 60 min)  | D1 19:00 (wait 60 min)  |
| SHP1013    | 120   | the truck cannot reach the dock in time for that slot at the current ETA | D4 14:00 (wait 180 min) | D3 14:00 (wait 180 min) |
| SHP1003    | 30    | the truck cannot reach the dock in time for that slot at the current ETA | D2 12:00 (wait 220 min) | D1 15:00 (wait 400 min) |
| SHP1017    | 20    | the slot is taken by a spillover or another booking                      | D3 14:00 (wait 75 min)  | D3 15:00 (wait 135 min) |

|                                                                   | first come first served | score order |
|-------------------------------------------------------------------|-------------------------|-------------|
| late trucks placed                                                | 11 of 12                | 11 of 12    |
| average wait, all placed trucks (min)                             | 159.1                   | 170.0       |
| average wait, the 5 high-priority trucks, score 200 or more (min) | 161.0                   | 125.0       |
| trucks that need a human (no slot)                                | 1                       | 1           |

Reading it honestly: of the 5 placed trucks with a score of 200 or more (an arbitrary line), 2 wait less (SHP1009, SHP1014), 2 the same (SHP1010, SHP1006) and 1 MORE (SHP1005 +60 min): the order helps the very top of the list, not every truck above the line. The low-priority trucks pay for it, so the overall average wait goes UP. Nobody is dropped (the same trucks are placed) and the reefer with no slot goes to a human either way. Missed appointments and the number of changes are not measured: the same late trucks are moved in both plans. The weights are demonstration defaults, not tuned. Writes made by the replan: 0 (it only reads).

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
| c_flag_confirmed | APT1005     | FLAGGED_REPLACEMENT_PROPOSED | DOCK_WEIGHT_LIMIT | Dock D3, 09:00 to 10:00: the load is above that dock's weigh | APT-HLD-3a68556e83da Dock D2, 11:00 to 12:00   |

| appointment          | shipment | status               | current | slot           | priority | reason on record                                     |
|----------------------|----------|----------------------|---------|----------------|----------|------------------------------------------------------|
| APT-HLD-3a68556e83da | SHP1005  | PENDING_CONFIRMATION | 0       | D2 11:00-12:00 | HIGH     |                                                      |
| APT1005              | SHP1005  | CONFIRMED            | 1       | D3 09:00-10:00 | HIGH     |                                                      |
| APT1013A             | SHP1013  | CANCELLED            | 0       | D2 11:00-12:00 | NORMAL   | PENDING_EXPIRED                                      |
| APT1014A             | SHP1014  | REJECTED             | 0       | D1 11:00-12:00 | CRITICAL | SYSTEM_REJECTED_DOCK_WEIGHT_LIMIT: load 21000 kg exc |

| appointment          | shipment | status    | current | slot           | priority | reason on record                                     |
|----------------------|----------|-----------|---------|----------------|----------|------------------------------------------------------|
| APT-HLD-3a68556e83da | SHP1005  | CONFIRMED | 1       | D2 11:00-12:00 | HIGH     |                                                      |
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
| c_flag_confirmed | APT1005     | FLAGGED_REPLACEMENT_PROPOSED | DOCK_WEIGHT_LIMIT | Dock D3, 09:00 to 10:00: the load is above that dock's weigh | APT-HLD-3a68556e83da Dock D2, 11:00 to 12:00   |

What the warehouse sees in its request list: SHP1005 Dock D2, 11:00 to 12:00 (replaces existing booking, flagged: PROPOSED CHANGE APT1005: the load is above that dock's weigh)

**AFTER (rules a, b, c). The confirmed booking APT1005 is exactly as it was until the warehouse approves.**

| appointment          | shipment | status               | current | slot           | priority | reason on record                                     |
|----------------------|----------|----------------------|---------|----------------|----------|------------------------------------------------------|
| APT-HLD-3a68556e83da | SHP1005  | PENDING_CONFIRMATION | 0       | D2 11:00-12:00 | HIGH     |                                                      |
| APT1005              | SHP1005  | CONFIRMED            | 1       | D3 09:00-10:00 | HIGH     |                                                      |
| APT1013A             | SHP1013  | CANCELLED            | 0       | D2 11:00-12:00 | NORMAL   | PENDING_EXPIRED                                      |
| APT1014A             | SHP1014  | REJECTED             | 0       | D1 11:00-12:00 | CRITICAL | SYSTEM_REJECTED_DOCK_WEIGHT_LIMIT: load 21000 kg exc |

Running the sweep again does nothing: 0 action(s) (idempotent).

The warehouse approves the proposal (APT-HLD-3a68556e83da): ok=True. Only now does APT1005 give way:

**AFTER THE WAREHOUSE APPROVES**

| appointment          | shipment | status    | current | slot           | priority | reason on record                                     |
|----------------------|----------|-----------|---------|----------------|----------|------------------------------------------------------|
| APT-HLD-3a68556e83da | SHP1005  | CONFIRMED | 1       | D2 11:00-12:00 | HIGH     |                                                      |
| APT1005              | SHP1005  | CANCELLED | 0       | D3 09:00-10:00 | HIGH     | RESCHEDULED                                          |
| APT1013A             | SHP1013  | CANCELLED | 0       | D2 11:00-12:00 | NORMAL   | PENDING_EXPIRED                                      |
| APT1014A             | SHP1014  | REJECTED  | 0       | D1 11:00-12:00 | CRITICAL | SYSTEM_REJECTED_DOCK_WEIGHT_LIMIT: load 21000 kg exc |

Slots with two active appointments at the end: 0 (must be 0).

## Ending: the one escalation, SHP1015 (reefer, no feasible slot)

Everything above ends here. The reefer truck cannot reach before 18:30, the only reefer dock (D5) goes into maintenance at 18:00, so no slot is safe and none is invented. Code writes this hand-off; a person takes the case.

```json
{
  "anchored_shipment": null,
  "created_at": "2026-08-04T10:15:00+05:30",
  "current_appointment": {
    "appointment_id": "APT1015A",
    "appointment_status": "CONFIRMED",
    "slot_id": "SLOT-JAI-066"
  },
  "data_issues": [],
  "driver_id": "DRV015",
  "eta": {
    "confidence": "LOW",
    "source": "DRIVER_DECLARED",
    "time": "2026-08-04T18:30:00+05:30"
  },
  "handoff_id": "EXC-0fa43895c7",
  "holds_tried": [],
  "latest_finish": "2026-08-04T21:00:00+05:30",
  "load_type": "temperature-controlled",
  "options_shown": [],
  "priority": "HIGH",
  "reason_code": "NO_FEASIBLE_SLOT",
  "shipment_id": "SHP1015",
  "suggested_next_step": "Warehouse planner: find or approve a manual slot (including any after-hours approval) and call the driver.",
  "summary": "[driver-reported text, untrusted] No feasible slot for shipment SHP1015 with ETA 18:30 (reasons: DOCK_TYPE_MISMATCH x62, TOO_EARLY x8, SLOT_BLOCKED x7, SLOT_TAKEN x2).",
  "thread_id": "THR-f29d308cd0"
}
```

Hand-off id EXC-0fa43895c7, severity HIGH. What the driver reads:

> Your appointment (Dock D5, 17:00 to 18:00) is confirmed. The current slot (Dock D5, 17:00 to 18:00) may not work: the truck cannot reach the dock in time for that slot at the current ETA. Your case is with the operations team (no safe slot was available for you). A person will follow up. No slot is promised until they do. Your ETA on file is 18:30 (driver declared, low confidence).

**On the live site.** Ops hand-off for SHP1015 on the live site: reason NO_FEASIBLE_SLOT, ETA 18:30 (driver-declared, low confidence), priority HIGH, load type temperature-controlled, latest finish 21:00, appointment APT1015A on SLOT-JAI-066, no options shown, no holds tried, next step for the warehouse planner.

![Ops hand-offs list and the top of the SHP1015 hand-off record](../screenshots/02-shp1015-handoff-record-top.jpg)

![The rest of the SHP1015 hand-off record: holds tried, options shown, reason code, suggested next step](../screenshots/03-shp1015-handoff-record-bottom.jpg)

Note: the seeded row EXC005 for the same shipment exists in the supplied data (reason shown as OTHER, the second row in the list) and carries no hand-off record, so the console shows none for it; the first row is the complete record written by the code.

