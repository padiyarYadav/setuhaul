# Judged measures: scripted scenario on the demo clock, NOT production data

Source: `python scripts/scenario_run.py --metrics-out evidence/metrics.md`. A scripted morning (the drivers listed in the run) on a fresh copy of the supplied snapshot, demo clock 2026-08-04 10:15, no model, no network. Their words are scripted and every decision (ETA, options, holds, hand-offs, the warehouse's answers) is real code on the real database, so the numbers show the mechanics, not real traffic: a driver population of this size is a demonstration, not a statistic. For model-in-the-loop numbers see `evidence/06-scenario-run/measures-final-run.md` (real model, 10 cases).

Computed by `scripts/metrics_from_db.py`: read-only, no model, definitions in the script header.

| Measure | Value |
|---|---|
| Time to usable outcome (minutes) | median 2.0, max 2.0 over 7 driver case(s) |
| Resolved without a human | 6 of 7 (86%) |
| Conflicting or duplicate allocations (must be 0) | 0  (two live holds on a slot 0, two active appointments on a slot 0, two current appointments for a shipment 0) |
| Options found infeasible later | 0 |
| Average driver wait after rescheduling (minutes after ETA) | 62.8 over 5 allocation(s) |
| Slot utilisation | FAC-GGN-01: 0/27 (0%); FAC-JAI-01: 15/79 (19%) |
| Priority-policy violations | 0 |
| Clarification turns per case | 0.14 |

Definitions are in the header of `scripts/metrics_from_db.py`. Wait = slot start minus the ETA on file, one allocation per shipment (its latest live hold, request or booking); utilisation = slots used over slots in the facility, INCLUDING the supplied snapshot's existing bookings, and the scripted day is small. A case is one driver; 'resolved without a human' only shows that the scripted flows work, it is not a rate. `Resolved without a human` counts the SHP1015 reefer and the safety report as human cases.
