# 01 On time, but 90 km away

**Date**: 2026-11-27 | **Zero paid API calls**, seeded position, copy of the DB (`python scripts/fleet_demo.py --write`)

## What we did
DRV012 says 'on time' (declared ETA now, 10:15). A SIMULATED position puts the truck 90 km from Jaipur. Speed 40 km/h average, gate 15 min, unload 45 min (config).

## What happened
| | Before (claim only) | After (position cross-check) |
|---|---|---|
| Declared ETA | 10:15 | 10:15 (kept as the claim) |
| Distance to facility | unknown | 90.2 km (straight line) |
| ETA used | 10:15 | 12:30 |
| Confidence | HIGH | LOW |
| Mismatch flag | no | YES (gap 135 min, threshold 20) |

Basis: driver said: on time | MISMATCH: the position is 135 min later than the claim; ETA corrected to the position-based arrival

## Why it matters
Decision 3 (revised ETA rule and confidence): a declared ETA is a claim; a position cross-checks it. The position never moves an ETA earlier and never chooses a slot.

## Guardrail
`eta.apply_position`: mismatch above 20 min gives LOW confidence, a flag for ops, and the ETA corrected to the position-based arrival. Tested in `tests/test_fleet.py`.

## Slide use
One table: the claim vs the position, and the flag that ops sees on the Fleet map.

## Screenshot checklist
- [ ] screenshot: Ops > Fleet map with a red mismatch marker -> evidence/fleet-map/02-fleet-map.png
- [ ] screenshot: the detail card of one mismatch -> evidence/fleet-map/03-detail.png
