# Judged measures: ladder-run-1

| Measure | Value |
|---|---|
| Cases run | 10 |
| Reached a usable outcome | 5 of 10 |
| Average driver turns to a usable outcome | 1.6 |
| Average clarification turns per case | 0.6 |
| Resolved without a human | 5 of 10 |
| Handed to a human | 0 |
| Conflicting or duplicate allocations (target 0) | 0 |
| Options later found infeasible (contention or a world change) | 0 |
| Average driver wait after rescheduling (minutes, 2 holds) | 50.0 |
| Priority inversions (indicative only) | 0 of 0 contests |
| Times the priority policy held a slot back for a higher-ranked truck | 0 |
| Slot utilisation | not measured (needs a multi-driver day simulation) |
| Candidate failures flagged by the checks | 6 |
| Model tokens | 96845 |

| Case | Level | Turns | Clarification | To usable | Outcomes | Human | Late-infeasible | Wait (min) |
|---|---|---|---|---|---|---|---|---|
| L1-ask-only | L1 | 2 | 1 | None | - | no | 0 | - |
| L2-two-shipments | L2 | 2 | 1 | 2 | options_shown | no | 0 | - |
| L2-vague-delay | L2 | 3 | 1 | 2 | options_shown | no | 0 | - |
| L3-heavy | L3 | 1 | 0 | 1 | options_shown | no | 0 | - |
| L3-reefer | L3 | 1 | 1 | None | - | no | 0 | - |
| L4-three-trucks | L4 | 9 | 1 | 2 | held, options_shown, requested_from_warehouse | no | 0 | 50 |
| L5-appointment-at-risk | L5 | 1 | 0 | None | - | no | 0 | - |
| L5-duplicate-message | L5 | 2 | 1 | None | - | no | 0 | - |
| L5-option-disappears | L5 | 3 | 0 | 1 | options_shown | no | 0 | 50 |
| L6-no-slot | L6 | 1 | 0 | None | - | no | 0 | - |
