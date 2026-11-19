# Decision register (the 13 decisions)
Status key: IMPLEMENTED (code and tests), ASSUMPTION (a stated value to confirm with the client), GAP (not built, said plainly).
Evidence paths are in this repository. Where code and a doc ever disagree, the code and the tests are the truth.

## Understand
**1. What to collect before showing options.** IMPLEMENTED (asked by the model, enforced where cheap). The driver's delay (total delay, or an arrival time) and, when they have one, the latest time they can finish
unloading; which shipment if they have more than one. LOOKED UP, never asked: shipment, current appointment, priority, load type, compatible docks, hold status (`tools.get_shipment_context`,
`case_state.py`). Code enforcement: no options while the delay is unknown (`list_options` is blocked while the case needs information). The finish time is asked but optional in code. *Reason:* a delay and a deadline are the only
facts the backend cannot hold. *Evidence:* `evidence/03-failures/05-*`, `07-*`; tests `test_repair_only_records_no_eta_and_blocks_options`, `test_a_delay_without_a_kind_means_total_delay_not_a_question`.

**2. Link a conversation to driver, shipment and appointment (a driver can hold two shipments).** IMPLEMENTED. Identity only from a signed session token (`auth.py`), never from the model or the request body; every tool checks ownership
and a foreign id looks like an unknown one; the driver's live thread (seeded history included) continues; the shipment is chosen by tool use, and with two shipments the case state says 'ask, do not guess'. *Evidence:* `test_driver_cannot_read_or_act_on_another_drivers_shipment`,
`test_identity_cannot_be_chosen_in_the_request_body`, ladder case L2-two-shipments (final run: the model asks which shipment). *Limit:* one focus shipment per thread at a time.

**3. Revised ETA rule and confidence (repair time is not arrival time).** IMPLEMENTED (`eta.py`). 'N minutes late' = the PLAN ETA + N (never earlier than now; a repeat or a correction replaces, delays never stack); an arrival time the driver actually said is used; repair time only records nothing and asks.
Confidence: MEDIUM, or LOW if the driver said 'around'. Source-trust order when sources conflict: operations override > warehouse estimate > driver declaration > plan; a driver never silently overrides a higher source (it is handed to a human as contradictory data).
Two messages: 'Tyre damaged near Neemrana, around 90 minutes late' -> plan + 90, LOW; 'repair will take 90 minutes' -> no ETA, asks whether it is the total delay (`test_eta_rule_on_the_example_message`). *Evidence:* failures 3 and 5.

## Decide
**4. What makes a slot feasible.** IMPLEMENTED (`scheduler.py`, fixed rule order, first failure wins, reason codes): shipment active, right facility, slot open, dock active, dock type (reefer, heavy above 25,000 kg), dock weight limit, no dock breakdown or maintenance
event overlapping the slot (read from `dock_status_events`, not just the slot's own status), not taken or held, arrival (max of ETA and now, plus gate-to-dock) before the slot starts, RULE005 last start 21:00, the unload span (it may spill into the next free slot on the same dock), closing time,
the driver's latest finish. ASSUMPTIONS: gate-to-dock 15 minutes at Jaipur and 10 at Gurugram (audit sample of 2), a start exactly at 21:00 is allowed, the dock weight limit compares with load weight, multi-slot spill (a deviation from the original spec, switchable). *Evidence:* `tests/test_feasibility.py`, audit issues 1, 2, 5.

**5. What 'available' means while another driver is deciding.** IMPLEMENTED. Showing an option is NOT reserving. A live hold (5 minutes, ASSUMPTION) or a pending or confirmed booking makes the slot unavailable to everyone else; an expired hold does not; a booking that spills over occupies the next slot. *Evidence:* `test_active_appointment_and_live_hold_block_expired_hold_does_not`, `test_spillover_hold_blocks_the_next_slot`.

## Commit
**6. Hold, request, reserve, confirm.** IMPLEMENTED (`capacity.py`). open -> HELD (`slot_holds`, 5 minutes) -> the driver says yes in a LATER message -> `PENDING_CONFIRMATION` (waiting for the warehouse; lapses after 30 minutes, ASSUMPTION, swept when the next message arrives) -> `CONFIRMED` by the warehouse -> released, expired or cancelled. Feasibility is re-checked at confirmation. A reschedule is one swap: the driver keeps the old slot until the warehouse confirms the new one. *Gap:* `warehouse_confirm` exists but is not exposed over HTTP and there is no warehouse screen; the demo shows the request going to the warehouse, not the warehouse answering.
*Evidence:* `tests/test_capacity.py`, state mapping in `docs/backend-spec.md`.

**7. Ordering of simultaneous requests (priority policy).** PARTLY. IMPLEMENTED: the database transaction is the final arbiter, first come first served, atomically (10 simultaneous threads on one SQLite database, one slot: exactly one winner; the same race double-books 15 of 15 times with the protections removed: `evidence/02-integrity/`).
GAP: the proposed policy (critical or perishable first, then the truck that lost a committed appointment, then first come) is NOT implemented. Priority is read and reported (case state, hand-off record) but does not reorder anyone. The scenario run's '0 priority inversions in 2 contests' only means arrival order happened to agree with priority.
Phase two: offer scarce slots to higher-priority trucks first (without ever reserving for them), with the database still deciding.

**8. (Optional) When to recalculate the schedule.** GAP. No scheduling tool was built. Recommended triggers if built: a dock event, a new ETA, a no-show or cancellation, an unload overrun. The audit showed why it matters (a truck still unloading on dock D2 while the next booking starts: audit issue 4).

**9. Stale options, cancellations, duplicate messages, retries.** IMPLEMENTED. A hold is idempotent by (driver, key) with the key derived in code from the driver's message; a duplicate message is recognised across all of the driver's threads and gets its stored reply; confirm and warehouse-confirm replays return the real status;
an option that is no longer feasible at confirmation releases the hold and returns fresh numbered alternatives; holds (5 minutes) and unconfirmed requests (30 minutes) are swept at the start of every incoming driver message (`service.handle_chat`): there is NO background timer, so capacity is freed when the next message arrives, and the driver whose request lapsed is not notified (GAP); the model never handles slot or hold ids. *Evidence:* `test_duplicate_message_is_not_processed_twice`, `test_same_message_arriving_on_many_threads_reaches_the_model_once`, ladder L4 and L5-option-disappears.

## Fail safely
**10. No feasible slot.** IMPLEMENTED. The hand-off is written in code, not on the model's word: reason, ETA with source and confidence, priority, load type, latest finish, appointment, options shown, holds tried, suggested next step, data issues; an `ESCALATED` exception plus an internal message. A reply that promises a person will follow up is always backed by a record. *Evidence:* failure 1, ladder L6.

**11. Refusal messages in plain words.** PARTLY. Reason codes never go to the driver as codes where we control the text (`must_tell_driver` sentences); for lost options the model explains in its own words. The checks flag raw codes, ids and tool language, but there is no runtime filter: it is model-judged and
check-verified (final run: 0 flagged on 10 cases). *Evidence:* failures 4 and 6.

**12. What needs human approval.** PARTLY. Handed to a human IN CODE: no feasible slot, including a start after 21:00 (it shows up as no feasible slot). Protected in code but handed over by the model: when an operations or warehouse ETA differs from the driver's, the tool refuses to overwrite it and instructs the model to call `escalate_to_human`.
Handed over by the model alone: safety, penalty or compensation, ambiguous shipment and an explicit request for a person (a reply that promises a person will follow up is repaired by the guardrail, but a case where the model says nothing is not caught). Safety was exercised with the real model (the model escalated at once; the driver is told to call 112; a CRITICAL hand-off is queued even when no shipment is named: failure 8). GAP: penalty handling is model-judged and NOT yet exercised in a real-model case. Out of scope per the brief: driver safety decisions, commercial penalties, customs, hazmat.

## Prove
**13. How we prove no double booking.** IMPLEMENTED. `tests/test_integrity.py`: 10 real threads with their own connections race one slot (exactly one winner, nine get fresh alternatives, nothing else written), churn across adjacent slots with 75-minute spillover, a spillover race 20 times, duplicate holds, confirms and warehouse confirms, a hold racing expiry,
and a backstop test where the unique indexes alone still give one winner. Mutation check: the same race double-books 15 of 15 times with `BEGIN IMMEDIATE` and the indexes removed, 0 of 15 with them (`evidence/02-integrity/01-mutation-check.md`). *Scope:* one SQLite database on one volume, single worker; it does not prove behaviour across several instances (see the AWS risk below).

## Assumptions to confirm with the client
Hold 5 minutes; pending warehouse confirmation 30 minutes; gate-to-dock 15 minutes (Jaipur) and 10 (Gurugram); a 21:00 start is allowed, later needs approval; dock weight limit compares with load weight; unloads may spill into the next free slot; 'N minutes late' means total delay against the plan.

## Open risks
(1) Deployment is decided for AWS Bedrock + AgentCore, not done: SQLite is a single-writer file and competing drivers must share one database, so a shared store (or one capacity service) must be settled first (`docs/presentation-and-boundaries.md`). (2) Priority is not enforced. (3) Names are not redacted in traces. (4) One model, scripted cooperative drivers, deterministic checks only.
(5) The data has real conflicts we did not clean (audit): a confirmed booking on a dock that failed, a reefer with no valid slot, a vacant night-shift contact and a failed escalation email. (6) `list_options` needs batching before any load test.
