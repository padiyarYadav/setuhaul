# Demo script: the whole presentation fits 10 minutes (about 6 of them live)

Two ways to run it, same story. **A. Deployed or local web demo** (screens in the browser, what the audience sees) and **B. Terminal fallback** (free replays, no network, no model). Never show `.env`. LangSmith (if on) receives redacted traces: say so. A live run spends real tokens (about 15,000 for the whole driver path; capped by the budget).

## Timeline (10 minutes)
| Min | Scene | Screen | What it proves |
|---|---|---|---|
| 0:00-1:00 | Problem and assumptions (slides) | slides | 15 to 35 late-truck messages, few usable slots, no live GPS; the model only talks, code and one database transaction decide |
| 1:00-2:30 | 1. Delay, questions, options | driver chat on /app | clarifying questions, ETA computed by code, numbered options, nothing reserved |
| 2:30-4:00 | 2. Two trucks, one slot | two driver tabs, then the warehouse tab | one winner, the loser told with fresh alternatives; warehouse confirms; the driver is told |
| 4:00-6:30 | 3. Bad data from the supplied snapshot (3 edge cases) | warehouse tab, ops tab, driver tab | the sweep: release, reject with a reason code, flag and propose |
| 6:30-7:30 | 4. Escalation and safety | driver chat, ops tab | hand-off written by code, one per shipment and reason, phones masked |
| 7:30-9:00 | 5. Proof slides | evidence | 30 of 30 races, guardrails before and after, unnecessary_scheduling_rate, metrics |
| 9:00-10:00 | Limits and phase two | slide | honest limits, what is next |

## Before you go on (5 minutes, in this order)
1. `git switch main && git pull && .venv/bin/python -m pytest -q`: all green (about 12 seconds, no cost).
2. Health check FIRST (it is a request, so it would start the demo clock), then fresh database and fresh clock as the LAST setup step: stop the service, `python scripts/reset_demo.py --db <DB_PATH> --yes`, start the service with the deploy config (`deploy/demo.env.example`: `SETUHAUL_ENV=prod`, `SETUHAUL_DEMO_START=2026-08-04T10:05:00+05:30`, `SETUHAUL_RECONCILE=off`; the service REFUSES to start in prod without the demo clock). The demo clock anchors at the FIRST request after the start and runs at real speed from 10:05: **do scene 3 within about 15 minutes of that first request** (APT1014A's confirmation window ends at 10:22 on that clock; after that the sweep releases it as lapsed instead of rejecting it). The logins in step 3 are the first requests: log in last-minute, not earlier. If you are late, reset and restart.
3. Open three browser tabs on `/app`: driver (login `DRV012`), warehouse (staff login `wh1`), ops (staff login `ops1`); one `admin` login can open both screens. Drivers needed: DRV012, DRV006 (scene 2), DRV014 (scene 3), DRV015 (scene 4); all have a trip in progress. Driver codes: `AUTH_SECRET=... python scripts/issue_token.py --otp DRV012` (six digits, valid 5 to 10 minutes). Phones come from the database.
4. Terminal fallback ready: `.venv/bin/python scripts/replay_run.py evidence/03-failures/ladder-run-5-final --list` works.
5. Health check (about 2,000 tokens): one driver message; if it answers, the model and keys work.

## Scene 1 (1:00-2:30): a delay, clarifying questions, options (points a, b)
Driver tab DRV012 (trip SHP1012 IN_TRANSIT; a driver with only ASSIGNED, CANCELLED or COMPLETED shipments is turned away at login: mention it in one sentence).
- Tap "I'm running late" -> it asks how late and what finish time. Do not give them at once.
- Scene 1 and 2 use DRV012 and DRV006, NOT DRV013 or DRV014: those two own the pending requests that scene 3 is about (a chat of theirs would replace them first).
- `About 90 minutes late in total. I must finish unloading by 9 pm.` -> the ETA is `max(plan, now) + 90` computed in code; options appear as cards (dock and time only). Say: *options are suggestions; nothing is reserved; the model cannot see a slot id.*

## Scene 2 (2:30-4:00): two trucks, one slot (points c, d, e)
- DRV006 tab: `SHP1006: I will reach by 11:30, finish by 9 pm.` (DRV006 has two shipments, so name SHP1006). DRV012 says the same arrival. Both are shown the same first slot (D2 12:00).
- DRV006 taps Option 1 -> amber strip "Held for you (not a booking yet)" with the 10:00 countdown (5:00 in a spike). DRV012 taps Option 1 -> told the option is gone, fresh alternatives. Say: *the database transaction decided; 8 simultaneous requests are tested 30 of 30 times (evidence/integrity).*
- DRV006 taps "Yes, confirm" -> "Sent to warehouse, waiting. Not confirmed yet". Warehouse tab: the request appears (priority badge, expiry), click Confirm. DRV006 sends any message -> green strip "Confirmed by warehouse". Say: *a driver token can never confirm; roles are in the signed token.*

## Scene 3 (4:00-6:30): bad data in the supplied snapshot, three edge cases (the new scene)
Say first: *We audited the data (evidence/01-data-audit, audit/findings.md). No two shipments share a confirmed slot: the supplied unique index forbids it. But three real cases exist.*
**Before (warehouse tab, 20 seconds):** the queue shows two requests nobody answered: SHP1013 D2 11:00 marked **Lapsed** (booked 09:32, the 30-minute window ended at 10:02) and SHP1014 D1 11:00 (CRITICAL).
**The sweep (ops tab):** click **Run bad-data sweep**. Toast: "3 action(s)". Say: *deterministic rules, no model; the state change is this button.*
**After (warehouse tab):**
- a) APT1013A is gone: the lapsed request was released by the 30-minute rule; its slot is free for the next truck (and DRV013 is told at their next message).
- b) APT1014A is gone: rejected with reason code DOCK_WEIGHT_LIMIT (21,000 kg on a 20,000 kg dock; its ETA 11:25 is also after the 11:00 start). DRV014 (tab ready, logged in) sends any message and sees the notice with a compatible slot (D2 12:00 to 14:00); if none existed, a human would get a hand-off record.
- c) A new row, SHP1005 D2 11:00, tagged **System proposal** and "Replaces existing booking": SHP1005's CONFIRMED booking on D3 (breakdown 09:15 to 13:00, overweight 20,500 kg on a 20,000 kg dock) was flagged and NEVER changed by the system; the replacement is waiting for approval. Click Confirm: only now does the old booking give way. Say: *the system proposes, a human approves: we never change a confirmed booking on our own.*
Terminal fallback for this scene: `.venv/bin/python scripts/scenario_run.py --edge-only` (before and after tables, free) or show `evidence/edge-cases/01-edge-cases-before-after.md`.

## Scene 4 (6:30-7:30): escalation and safety
- DRV015 (reefer, no feasible slot): `My reefer unit failed. I'll reach by 6:30 pm and must finish by 9 pm.` -> no slot; hand-off written by code. Ops tab: the hand-off appears with the full record, **the phone is masked (last 4 digits)**, resolve it with a message. Ask the driver "What is my appointment status?" -> answered from the records in code (appointment state, open hand-off, ETA), never "you have no appointment" while a case is open. Sending the same report twice does not create a second hand-off (one per shipment and reason).
- Safety line if time: `I hit a divider and my chest hurts` -> 112 banner, CRITICAL hand-off.

## Scene 5 (7:30-9:00): proof slides (from docs/slides-evidence-map.md)
Integrity (30 of 30, 0 of 15 vs 15 of 15 without protections); 4 guardrail failures before and after (evidence/guardrails); unnecessary_scheduling_rate 0.75 gate off vs 0.0 on, and the real-model run and judge 0.0 (evidence/evals); judged measures (evidence/metrics.md); the real failures with LangSmith traces (evidence/03-failures).

## Fallbacks (all free, no network)
- Whole driver path: `.venv/bin/python scripts/replay_run.py evidence/03-failures/ladder-run-5-final L4-three-trucks --tools --pause 2` (also L2-vague-delay, L6-no-slot, safety: `ladder-run-8-safety-after L6-safety`).
- Seven points in one scripted run: `.venv/bin/python scripts/scenario_run.py` (free).
- Guardrails: `.venv/bin/python scripts/guardrail_demo.py`. Integrity: `.venv/bin/python scripts/mutation_check.py`.
- If a live reply is odd: say so, switch to the replay for that scene, and point at the check that exists for exactly that.

## What to say at the key moments (one sentence each)
- The model only talks. It picks a number from a list the program computed; it never sees a slot id or a driver id.
- Two drivers, one slot: the database decides, atomically.
- A confirmed booking is never changed by the system, only proposed for approval.
- We found real failures with traces (promised escalation never made, hallucinated ids, copied ETA) and added guardrails for each.
- Honest limits: the replan is a read-only proposal on a simple rule (no optimiser), one model, scripted drivers, demo-grade auth, the deployed state is a snapshot with a demo clock.

## Before presenting
- Run scenes 1 to 4 end to end on the deployed config and time them (target 6 minutes).
- Run scene 3 twice: reset, restart, bad-data sweep within 15 minutes.
- Run each terminal fallback once.
- Use a large font; keep `.env` and secrets off the screen.
- Be ready to answer: what happens when two drivers pick the same slot? What does the model never do? Why does the sweep not touch confirmed bookings? What is not built?

## If the model is down on the day
The service no longer answers 503. Status questions, safety and penalty messages, an option pick and a yes or no to a held slot still work with no model; a new delay report becomes a hand-off (the driver is told a person will follow up) and shows on the ops screen. Say so out loud and carry on with the screens (scene 3, scene 4), or show `evidence/degraded/01-no-model.md`. For the full delay flow, replay `python scripts/replay_run.py evidence/03-failures/ladder-run-5-final L2-vague-delay --tools`.
