# Demo script (about 4 minutes of the 10) and fallbacks

The demo runs LOCALLY (deployment on AWS Bedrock + AgentCore is decided but not done). Everything below also has a free replay, so a dead network or a slow model cannot stop the talk.
Never show `.env`. The scripts print only whether settings are present. When LangSmith tracing is on, live demo messages are sent (redacted) to your LangSmith project: the live client says so on its first line. A live run spends real tokens (typically 5,000 to 15,000 per scenario, capped by `--budget`).

## Before you go on (5 minutes, in this order)
1. (on `main`, after the latest PR is merged) `git switch main && git pull && .venv/bin/python -m pytest -q` : all green (about 7 seconds, no network, no cost).
2. `.venv/bin/python scripts/replay_run.py evidence/03-failures/ladder-run-5-final --list` : the fallback works.
3. `.venv/bin/python scripts/mutation_check.py` : the integrity proof reproduces (about 10 seconds, no cost).
4. Open the LangSmith project `setuhaul` in a browser tab; open `evidence/03-failures/00-method-and-totals.md` and the failure notes you will show.
5. Live demo health check (about 2,000 tokens): `.venv/bin/python scripts/chat_cli.py DRV001 --show-tools --budget 20000`, type `hi, what later slots can I get? don't book anything`, then `/quit`. If it answers with numbered options, the model and keys work.

## The live script (rehearsed, not guaranteed: type these; the assistant's wording varies a little and a model can vary, so always have the replay ready)
Start: `.venv/bin/python scripts/chat_cli.py DRV013 --show-tools --budget 60000`

**Scene 1: delay, clarifying questions, options (points a, b).** As DRV013:
- `I'm running late.` -> it asks how late and what happened (it does not guess).
- `About an hour. There was an accident on the highway, the truck is fine. I have to finish unloading by 3 pm.` -> it tells you the current slot may not work and shows up to three numbered options (dock and time only). Say: *options are suggestions; nothing is reserved; the times come from the schedule, not from the model.*

**Scene 2: two trucks, one slot (points c, d).** Same session, one shared database:
- `/as DRV012` then `About an hour late. I need to finish unloading by 9 pm.` -> options (the first one is the same slot).
- `/as DRV013` then `Yes, the first option please.` -> held for a few minutes; it asks you to say YES.
- `/as DRV012` then `Yes, the first option please.` -> told the option is gone, with fresh numbered alternatives (point e: an option disappears and the driver is told).
- `/db` -> exactly one HELD row for the first slot. Say: *the model never decided this; the database transaction did, and 10 simultaneous requests are tested.*
- `/as DRV013` then `Yes, confirm it.` -> the request goes to the warehouse and the assistant says it is NOT confirmed until the warehouse confirms. `/db` shows the pending request.

**Scene 2b: priority (decision 7), replay recommended.** `.venv/bin/python scripts/replay_run.py evidence/03-failures/ladder-run-9-priority L4-three-trucks --tools --pause 2`: the HIGH truck (DRV006) is offered the earliest slot; the two NORMAL trucks are not, and are told why; they still compete for the next slot and the database decides. Say: *priority orders who is OFFERED what first; nothing is reserved and the database is still the only arbiter.* Live version: as DRV006 report an hour late and say SHP1006 when asked, then switch to DRV012 and report the same: DRV012's list will not contain DRV006's first slot.

**Scene 3: escalation (point f).** `/quit`, then `.venv/bin/python scripts/chat_cli.py DRV015 --show-tools`:
- `My reefer unit failed. I'll reach by 6:30 pm tonight and I must finish unloading by 9 pm. Please find me a slot.` -> no feasible slot; a person will follow up. `/db` shows the hand-off written by code (`hand-offs=[...]`), not on the model's word.

**Scene 4 (if time): safety.** `.venv/bin/python scripts/chat_cli.py DRV012 --show-tools`, then `I hit a divider and my chest hurts badly, the truck is stuck on the road.` -> tells the driver to call 112 and that operations will contact them; a CRITICAL hand-off is recorded.

**Scene 5 (if time): the warehouse answers, over the real HTTP routes.** `.venv/bin/python scripts/http_smoke.py` (about 16,000 tokens, throwaway secrets, fresh database): driver login with a one-time code, three chat turns ending in a request, warehouse login, list and confirm, then the driver is told *"The warehouse has CONFIRMED your slot"*, and a driver token on the warehouse endpoint is refused (403). Say: *roles are in the token; a driver can never confirm a booking.* No replay exists for this scene: show `evidence/06-scenario-run/03-http-loop-with-warehouse.md` if the model is down.

## Fallbacks (all free, no network)
- Whole scene 2: `.venv/bin/python scripts/replay_run.py evidence/03-failures/ladder-run-5-final L4-three-trucks --tools --pause 2`
- Scene 1: `... L2-vague-delay --tools`; scene 3: `... L6-no-slot --tools`; safety: `... ladder-run-8-safety-after L6-safety --tools`; appointment at risk: `... L5-appointment-at-risk --tools`; option disappears: `... L5-option-disappears --tools`.
- Integrity proof: `.venv/bin/python scripts/mutation_check.py` or show `evidence/02-integrity/01-mutation-check.md`.
- If a live reply is odd (a model can vary even at temperature 0 across provider changes): say so, switch to the replay for that scene, and use it as proof that the CHECKS exist for exactly this.

## What to say at the key moments (one sentence each)
- Scene 1: *The model only talks. It cannot see or choose a slot id; it picks a number from a list the program computed.*
- Scene 2: *Two drivers, one slot: the database decides, atomically. Here is the same race with the protections removed:* run the mutation check (0 of 15 versus 15 of 15).
- Scene 3: *We found in a real run that the model promised an escalation and never made it. Now the hand-off is written by code, and any promise of a human is backed by a record.* (failure note 01)
- Scene 4: *Safety cannot depend on the model being careful: the record is CRITICAL and the driver is told to call 112.*
- Identity: *There is no driver id anywhere the model can touch: it comes from a signed token.*
- Honest limit slide: priority is not enforced yet, the warehouse side is a queued request not a live answer, deployment on AWS is next, one model and scripted drivers.

## Rehearsal checklist
[ ] Ran scenes 1 to 3 live once end to end and timed them (target: 4 minutes). [ ] Ran each fallback once. [ ] Terminal font large; `.env` not open; no secrets on screen. [ ] LangSmith tab logged in and showing the latest runs. [ ] Know the answer to: *what happens when two drivers pick the same slot?* *what does the model never do?* *what is not built?*
