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
| SHP1015  | 0             | ESCALATED to operations, no slot invented | EXC-41d2bffe52 | HIGH     |

What the driver reads next (built from the records, in code):

> Your appointment (Dock D5, 17:00 to 18:00) is confirmed. The current slot (Dock D5, 17:00 to 18:00) may not work: the truck cannot reach the dock in time for that slot at the current ETA. Your case is with the operations team (no safe slot was available for you). A person will follow up. No slot is promised until they do. Your ETA on file is 18:30 (driver declared, medium confidence).

## 7. Optional: a scheduling-tool replan

NOT BUILT (decision 8, a stated gap): no facility-level replan or dispatch score. The offer-time priority policy (priority.py) is the only ordering logic. This step is shown as not built, not faked.

## Integrity check at the end of the run

| check                              | result |
|------------------------------------|--------|
| slots with two active appointments | 0      |
| slots with two live holds          | 0      |

