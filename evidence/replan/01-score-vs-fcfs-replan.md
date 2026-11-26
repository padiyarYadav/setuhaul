## 7. A facility replan: an early, a late and an unloading truck, the priority score against first come first served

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

