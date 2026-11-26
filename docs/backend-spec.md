# Backend spec (deterministic core, NO LLM in this layer)
Read before touching db / scheduler / capacity code.

## Database source
Preferred: the supplied SQLite snapshot (4 Aug 2026, +05:30). Work on a COPY (setuhaul_work.db); never edit the original.
Fallback until it arrives: build a synthetic replica from the brief's ER diagram and table counts, file name setuhaul_synth.db,
seeded with the ladder cases. Keep the DB path in .env and all SQL in db.py/capacity.py/scheduler.py so swapping is a path change.
If the real DB has the two supplied partial unique indexes (one active appointment per slot, one current active appointment per
shipment) keep them and add only what is missing, on the work copy, minimal schema change, and list every change in the README.

## Connection and transaction rules
WAL mode, busy_timeout, foreign_keys ON, parameterized SQL only, ISO timestamps with +05:30, `now` passed in (never read the clock
inside logic) so tests are deterministic. Hold and confirm run inside BEGIN IMMEDIATE and check rowcount / IntegrityError.

## Appointment states
held (TTL 10 min, 5 in a spike: config) -> requested (waiting for warehouse, expires ~30 min, assumption) -> confirmed -> in_progress.
Terminal: released, expired, rescheduled, cancelled, no_show.
Extra columns if missing: hold_expires_ts, idempotency_key, created_ts, updated_ts, replaced_appointment_id.
Partial unique indexes: one active appointment per slot (held/requested/confirmed/in_progress); one current appointment per
shipment; one held appointment per shipment; unique idempotency_key. Showing an option is NOT a hold.

## Feasibility check (code, fixed order, returns a reason code)
right facility -> slot open -> dock active -> dock type matches shipment required_dock_type -> no breakdown/maintenance event
overlapping the slot -> no active appointment on the slot (expired holds ignored) -> arrival (max(latest ETA, now) + facility
gate-to-dock minutes, an assumption that varies by facility) <= slot start -> slot ends before facility close and before the
driver's latest finish -> unload minutes fit the slot. DECISION (changed from the original spec): standard slots are 60 min but
SHP1005/1009/1014 need 75, so an unload may spill into the next contiguous slot on the same dock if that slot is also free
(`allow_multi_slot=False` restores single-slot behaviour). A booking is stored on its first slot; the next slot counts as taken
by spillover. The hold step must still lock correctly (BEGIN IMMEDIATE: check, then insert).
Reason codes: SHIPMENT_INACTIVE*, WRONG_FACILITY, SLOT_BLOCKED, DOCK_UNAVAILABLE, DOCK_TYPE_MISMATCH, DOCK_WEIGHT_LIMIT*, DOCK_EVENT,
SLOT_TAKEN, TOO_EARLY, AFTER_LAST_START* (RULE005), UNLOAD_TOO_LONG, AFTER_CLOSE (unload finish vs close), AFTER_LATEST_FINISH.
(* added beyond the original list.) CAPACITY_REDUCTION events are warnings, not blocks. The LLM only turns codes into plain words.
Implemented in scheduler.py.

## Implemented state mapping (real DB statuses; see capacity.py)
held = `slot_holds.HELD` (10 min, 5 in a spike) | requested = appointment `PENDING_CONFIRMATION` (30 min, `is_current=0` while it replaces another)
| confirmed = `CONFIRMED` | released/expired = hold `RELEASED`/`EXPIRED` | rescheduled = old appointment `CANCELLED` with reason RESCHEDULED
| expired pending = `CANCELLED` with reason PENDING_EXPIRED | warehouse reject/infeasible = `REJECTED`.

## Operations
list_options (ranked, earliest first) | hold_slot (atomic, idempotent by key, releases the shipment's previous hold) |
confirm (re-check feasibility, fails if expired, swaps old appointment to rescheduled in the same transaction) | release |
expire_holds | request_warehouse_confirmation | escalate.

## ETA rule (decision 3)
Separate repair time from total arrival delay (ask if unclear). revised_eta = max(PLAN ETA, now) + stated total delay (a plan time already in the past counts the delay from now: fixed 2026-11-21 after SHP1012 'about 90 minutes' at 15:46 became 15:46); a stated arrival time replaces it. Measured against the plan so a retry or a correction replaces the earlier figure and delays never stack (decided in code review).
Store source and confidence; define and justify a source-trust order (driver declaration, warehouse estimate, gate check-in,
ops override). Show the rule applied to two messages. No GPS exists.

## Priority policy (decision 7), write it in the decision register and test it on competing trucks
Proposed: high-priority/perishable (reefer) first, then the truck that loses an existing committed appointment, then FIFO by
request time. The DB transaction is the final arbiter; policy only orders who is offered first.

## LLM-facing tools (Pydantic in/out, no driver_id argument ever; identity from session token)
get_my_shipments, get_shipment_context, declare_eta, list_options, hold_option, confirm_option, cancel_hold, escalate_to_human.
Every tool checks the shipment belongs to the token's driver.

## Escalation hand-off record (no feasible slot, contradictory data, safety, penalties)
shipment, driver, thread id, reason code, ETA + confidence + source, options tried/refused, priority, load type, latest finish,
timestamps, suggested next step. A human must be able to act without re-asking the driver.

## Required tests (tests/)
10 drivers vs 1 slot across several slots (exactly one winner, zero double bookings) | idempotent replay of same key |
expired hold frees the slot | confirm after expiry fails | reschedule swap leaves exactly one current appointment |
reefer after maintenance returns no options and escalates | driver A cannot read driver B's shipment |
duplicate chat message is not processed twice | each stale-option case. Use a fake LLM; tests make zero paid API calls.

## Auth gate and conversation key (class guidance item 1, 2026-11-26)
A driver needs a trip in progress: a shipment whose status is in `config.active_trip_statuses()` (default IN_TRANSIT, WAITING, IN_DOCK; env SETUHAUL_ACTIVE_TRIP_STATUSES; the seed has no literal IN_PROGRESS). Login returns 403 (not 401: the credentials were right) when there is none, and so does every later /chat if the trips end mid-session.
The login token carries a random session id (`v1.<driver>.<exp>.<session>.<hmac>`; the 4-part form stays valid, without a session). One conversation per (session, trip): `chat_store._open_thread_tx` continues the live thread of this session for the trip found by code (`trips.trip_for_message`: a shipment id the driver wrote that is theirs, else their only trip, else the session's latest thread); a thread without a session (the supplied history) is adopted once. Column `chat_threads.session_id` (sql/002_session_id.sql, idempotent, applied at every start; the supplied database file is never touched).

## Next best action and claim-versus-action (class guidance item 2, 2026-11-26)
Every turn first produces ONE structured action (`nba.py`): ACKNOWLEDGE_ON_TIME, ASK_CLARIFY, OFFER_SLOTS, ESCALATE or ANSWER_STATUS. Code decides first where it must (safety or penalty words -> ESCALATE; a plain yes to a live hold or an "option N" pick -> OFFER_SLOTS; a status question -> ANSWER_STATUS, answered from the records with no model). Otherwise a one-line model step (cheapest model, `OPENROUTER_NBA_MODEL`, output capped at 40 tokens, no tools) picks it; an invalid or failed answer falls back to ASK_CLARIFY, which reaches no scheduling tool. The action gates the tools: list/hold/confirm/cancel exist only inside OFFER_SLOTS (a tool outside the action is neither shown to the model nor executed). The decision is logged as a system entry (`next_best_action`).
`claims.py`: the reply may not claim "held", "booked/confirmed", "sent to the warehouse", "recorded", "escalated" or "done" unless a tool succeeded this turn or the records say so; a successful confirm_option is only a REQUEST, so "confirmed" needs the warehouse's confirmation. Negations and conditions ("not confirmed until...") are not claims. An unsupported claim replaces the reply with "I have not made that change yet..." plus the records-based status, and is logged (`claim_blocked`).

## Facility ownership (class guidance item 5, 2026-11-27)
Config `SETUHAUL_FACILITY_OWNERSHIP="FAC-JAI-01=OWN,FAC-GGN-01=THIRD_PARTY"` (unlisted = THIRD_PARTY, the safe default; a malformed entry stops the start). OWN: `capacity.confirm_hold` books the driver's confirmed choice directly (status CONFIRMED, ref OWN-DIRECT, the old appointment swapped in the same transaction, no warehouse step, no request email). THIRD_PARTY: today's PENDING_CONFIRMATION request, now with an email listing 2 to 3 tentative times (the driver's choice first, the others proposed and never held) and a timeout `SETUHAUL_PENDING_TTL_MIN` (default 30; expiry runs at each message and in the sweep). The facility's answer is a DUMMY email reply, not event-driven: `POST /warehouse/requests/{id}/reply {choice: 1..3 | null}` (warehouse role) or `scripts/email_reply.py`; accepting another time re-checks that slot first and changes nothing if it no longer works.

## Escalation ladder and option timeouts (class guidance item 4, 2026-11-27)
- **Clarifying follow-ups:** at most 2 (`SETUHAUL_CLARIFY_LIMIT`). `nba.clarify_streak` counts the trailing ASK_CLARIFY decisions of a conversation; a third in a row becomes ESCALATE decided by code (reason CLARIFICATION_LIMIT, the model is not asked for words). Any other action resets the count.
- **Option timeout:** a held slot lasts 10 minutes normally and 5 in a spike (`SETUHAUL_SPIKE=on`; `SETUHAUL_HOLD_TTL_NORMAL_MIN`, `SETUHAUL_HOLD_TTL_SPIKE_MIN`); the UI countdown follows the server.
- **Ladder (`ladder.py`)** for a driver who was offered options and went silent, step length = the option timeout: 1x nudge once, 2x message again, 3x a ticket (hand-off, reason DRIVER_NO_RESPONSE, full record) and the queued INTERNAL email to operations. It stops when the driver answers, books or a case is already open; each step is logged once per offer; a late sweep catches up in order. Trigger: ops screen button "Run escalation ladder", `POST /ops/ladder` (ops role), `scripts/ladder.py`. There is NO background timer: the sweep must be triggered (in production a scheduler would call it).
- Assumption: calls to the driver are a future-plan slide only; the email is queued, not sent.

## Deterministic priority score and the contention window (class guidance item 7)
`solver.py`: score = urgency (CRITICAL 300, HIGH 200, NORMAL 100, LOW 0; perishable counts as at least HIGH) + cargo (+15 perishable) + lost appointment (+20) + vehicle's next shipment (+10: the same vehicle has another shipment still to depart). Fixed weights, NOT tuned, no model. `priority.rank` is this score; ties go to the truck waiting longest, then the shipment id. It orders who is OFFERED a contended slot first (offer-time protection, `priority.py`); "batch" = only requests contending for the same slot, and only drivers active within the batch window (`SETUHAUL_BATCH_WINDOW_MIN`, default 5); everything else stays first come first served. The atomic transaction still commits; a score never takes a hold or a booking away.
ASSUMPTIONS: weights are demonstration defaults agreed by nobody; **5 operations coordinators per shift are always available** (coordinator capacity is not modelled; a hand-off is assumed picked up inside the shift); one vehicle carries one load at a time; a next shipment is known to exist but its deadline is not. Evidence: evidence/solver/01-score-vs-fcfs.md (`python scripts/solver_demo.py`), tests/test_solver.py. This is the "simple dispatch score first" of the optional scheduling tool; no CP-SAT.

## Facility replan (scenario point 7, optional scheduling tool)
`replan.py`: one facility; UNLOADING (appointment IN_PROGRESS: fixed), EARLY (a working appointment and the truck is at least 15 minutes ahead of its slot: unchanged) and LATE trucks (the current appointment no longer works). The late trucks are placed one after another into the earliest slot the scheduler finds that no earlier truck in the plan took; the only difference between the two plans is the ORDER: first come first served (booked first) or the deterministic score (solver.py). A PROPOSAL: structured data only, writes nothing; any change would still go through hold, request and warehouse confirm. Simple dispatch rule first; no CP-SAT. Evidence: evidence/replan/01-score-vs-fcfs-replan.md, and scenario run step 7 (`python scripts/scenario_run.py`). Honest result on the supplied snapshot: the high-priority trucks wait less (average 161 to 125 minutes) and the overall average goes up (159 to 170): the price is paid by low-priority trucks.
