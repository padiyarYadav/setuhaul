# Deterministic priority score (class guidance item 7)

score = urgency (CRITICAL 300, HIGH 200, NORMAL 100, LOW 0; a perishable load counts as at least HIGH) + cargo (+15 perishable) + lost appointment (+20) + vehicle's next shipment (+10). Fixed weights, not tuned. It only orders who is OFFERED a contended slot first; the atomic transaction still commits.

| shipment | priority | urgency | cargo | lost appointment | vehicle next | score |
|---|---|---|---|---|---|---|
| SHP1009 | CRITICAL | 300 | 0 | 20 | 0 | **320** |
| SHP1010 | HIGH reefer | 200 | 15 | 20 | 0 | **235** |
| SHP1006 | HIGH | 200 | 0 | 20 | 10 | **230** |
| SHP1005 | HIGH | 200 | 0 | 20 | 0 | **220** |
| SHP1012 | NORMAL | 100 | 0 | 0 | 0 | **100** |
| SHP1003 | LOW | 0 | 0 | 20 | 10 | **30** |

## Two trucks, one slot (SHP1012 NORMAL asks first, SHP1006 HIGH asks second; both writing within the 5-minute window)

|  | SHP1012 (NORMAL, score 100) is offered | SHP1006 (HIGH, score 230) is offered |
|---|---|---|
| First come first served (before) | D2 12:00; D1 13:00; D2 13:00 | D2 12:00; D1 13:00; D2 13:00 |
| Score order (after) | D1 13:00; D2 13:00; D3 13:00  (told a higher-priority delivery waits) | D2 12:00; D1 13:00; D2 13:00 |

The slot SHP1006 is waiting for (D2 12:00) is left out of SHP1012's list in the after case: yes. Nothing is held for anyone; whoever takes a slot first, the transaction decides.

Assumptions: the weights are demonstration defaults; 5 operations coordinators per shift are always available (hand-offs are assumed picked up inside the shift; coordinator capacity is not modelled); a request outside the 5-minute window, or for a slot nobody else wants, is first come first served; the vehicle's next shipment is only known to exist, not its deadline.
