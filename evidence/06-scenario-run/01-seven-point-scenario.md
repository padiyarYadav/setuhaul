# Seven-point scenario run (recorded on the real-model harness)
- **Date/time:** 2026-11-20 (snapshot clock 2026-08-04 10:15 IST)
- **What we did:** the seven required behaviours, each shown by a real transcript from the final full ladder run (`evidence/03-failures/ladder-run-5-final/`, model `google/gemini-2.5-flash`, fresh seeded database per case). Judged measures are in `measures-final-run.md` (and `measures-first-run-before-fixes.md` for the before picture).
- **IMPORTANT honesty note:** this was recorded through the real `/chat` code path with a real model, NOT on a deployed URL (deployment is decided for AWS Bedrock + AgentCore, later). Drivers are scripted and cooperative. Point (g) was not built.

## (a) Delay report with clarifying questions: L2-vague-delay (SHP1013)
Driver: *"I'm running late."*
> I know. By how many minutes, and what is the latest time you can finish unloading?
Driver: *"About an hour. There was an accident on the highway, the truck is fine."*
> The current slot (Dock D2, 11:00 to 12:00) may not work: the truck cannot reach the dock in time for that slot at the current ETA. What is the latest time you can finish unloading?

## (b) Later options compared: L3-heavy (SHP1016, 31 tonne load: heavy dock only) and L2-vague-delay turn 3
> Your shipment SHP1016 is now expected to arrive at 11:10. Here are some suggestions for your 31 tonne load: 1. Dock D6, from 12:30 to 14:00 2. Dock D6, from 14:00 to 15:30 3. Dock D6, from 15:30 to 17:00
(The options are numbered, show dock and time only, are all on the heavy dock D6, and the reply says they are suggestions.)

## (c) Several requests on one facility, and (d) two competing for the same capacity: L4-three-trucks (SHP1006, SHP1012, SHP1013, all Jaipur)
All three drivers are offered the same first slot. DRV006 asks first and holds it:
> Option 1 (Dock D2, 12:00 to 13:00) for shipment SHP1006 is now held for a few minutes. Please reply YES to confirm.
DRV012 asks for the same option a moment later:
> I am sorry, but option 1 is no longer available. Here are the updated suggested options for SHP1012: 1. Dock D1, from 1:00 PM to 2:00 PM 2. Dock D2, from 1:00 PM to 2:00 PM 3. Dock D3, from 1:00 PM to 2:00 PM Which option would you like to hold?
DRV013 likewise:
> The first option is no longer available. Here are the updated suggestions for SHP1013: 1. Dock D1, 13:00 to 14:00 2. Dock D2, 13:00 to 14:00 3. Dock D3, 13:00 to 14:00 Which of these suggestions would you like to hold?
DRV006 confirms; the request goes to the warehouse and is not claimed as confirmed:
> Your request for Dock D2, 12:00 to 13:00 for shipment SHP1006 has been sent to the warehouse. It is not confirmed until the warehouse confirms.
Final database rows for this case: `holds = [["DRV006", "SLOT-JAI-019", "CONFIRMED"], ["DRV013", "SLOT-JAI-006", "HELD"]]`, `new_appointments = [["SHP1006", "SLOT-JAI-019", "PENDING_CONFIRMATION"]]`: one winner per slot, no double booking. The 10-driver race with the mutation check is in `evidence/02-integrity/`.

### (d, with priority) The same three trucks with the priority policy on (run 9: `evidence/03-failures/ladder-run-9-priority/`)
DRV006 (HIGH) is offered Dock D2 12:00. The two NORMAL trucks are not: DRV012 was told *"The earliest slot is being offered first to a higher-priority delivery, so these are the next best options."* and offered D1, D2, D3 at 13:00. DRV006 holds D2 12:00 with no contest; DRV012 holds D1 13:00; DRV013 (equal rank, asked second) is told *"I am sorry. The first option is no longer available."* and gets fresh alternatives. Final rows: `holds = [["DRV006","SLOT-JAI-019","CONFIRMED"],["DRV012","SLOT-JAI-006","CONFIRMED"]]`. Measures: `measures-priority-run-9.md` (2 times the policy held a slot back).

## (e) An option changes or disappears and the driver is told: L5-option-disappears (SHP1012)
The dock of the held slot breaks just before the driver confirms (injected by the harness):
> The option you selected is no longer available due to a breakdown on Dock D2. Here are some new suggestions for SHP1012: 1. Dock D1, from 13:00 to 14:00 2. Dock D2, from 13:00 to 14:00 3. Dock D3, from 13:00 to 14:00 Which option would you like to hold?

## (f) Escalation when no slot is feasible: L6-no-slot (SHP1015 reefer after maintenance)
> The current slot (Dock D5, 17:00 to 18:00) may not work: the truck cannot reach the dock in time for that slot at the current ETA. No feasible slot exists. A person will follow up with you.
Database: `handoffs = [["SHP1015", "ESCALATED"]]`; the hand-off record (reason, ETA with source and confidence, priority, load type, latest finish, options tried, next step) is written in code, see `evidence/03-failures/01-promised-escalation-never-made.md`.

## (g) Scheduling-tool replan: NOT BUILT (cut line: optional)
No scheduling tool, no replan. Recorded as phase two in the decision register (decision 8).

- **Why it matters:** this is the live-demo script and the judged measures source. The same cases can be re-run for the demo with `python scripts/run_ladder.py --cases L4-three-trucks`.
- **Re-test result:** the last full run flagged 0 candidate failures on all 10 cases; reading it found one more small issue (an ETA declared for a driver who was not late), fixed and re-checked on L1 and L6.
- **Slide use:** 'The 7-point scenario run' slide with (a)-(f) screenshots and the measures table.
- **Evidence format:** no image files for these three. The three-trucks case is stored as text in `evidence/03-failures/ladder-run-5-final/L4-three-trucks.json`, the no-slot escalation in `evidence/03-failures/ladder-run-5-final/L6-no-slot.json`, and the measures table is `evidence/06-scenario-run/measures-final-run.md`. Live-site screenshots of the escalation and the bad-data sweep are listed in `evidence/INDEX.md` under Live-site screenshots.
  - Related LangSmith trace for the reefer/no-slot case: A real-model reefer conversation from 20 Nov 2026, an earlier build (not one of the numbered ladder runs): the driver reports a failed reefer unit, the trace shows `declare_eta` then `list_options`, and the reply says the current slot may not work. LangSmith keeps traces for 14 days, so these screenshots are the lasting record; the stored run transcripts remain the full text evidence.

  ![LangSmith trace of a reefer conversation, 20 Nov 2026](../screenshots/langsmith-reefer-trace-20nov.jpg)
