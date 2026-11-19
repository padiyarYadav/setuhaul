# SetuHaul: conversational dock-slot exceptions (FDE Mini Project 2)

Python 3.12, SQLite. Library versions are pinned in `requirements.txt` (python-dotenv 1.2.4, pytest 9.2.0; more are added per feature).

## Setup
```
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
cp env.example .env            # fill keys yourself; never commit .env
cp SetuHaul_Data_Package/setuhaul_freight_operations.db data/setuhaul_work.db   # work copy; the original is never edited
.venv/bin/python -m pytest
```
No supplied DB? Rebuild one: `db.build_from_seed("data/setuhaul_work.db")` (uses `data/setuhaul_schema_and_seed.sql`).
`DB_PATH` (in `.env`) selects the database; default `data/setuhaul_work.db`. All SQL access goes through `db.py`.

## Schema changes to the supplied database (work copy only)
The two supplied partial unique indexes (`ux_active_appointment_per_slot`, `ux_current_active_appointment_per_shipment`) are kept unchanged.
Added by `sql/001_slot_holds.sql` (idempotent):
- Table `slot_holds` (hold_id, slot_id, shipment_id, driver_id, hold_status HELD/CONFIRMED/RELEASED/EXPIRED, idempotency_key, created_at, hold_expires_at, updated_at, appointment_id).
- `ux_active_hold_per_slot` (one live hold per slot), `ux_active_hold_per_shipment` (one live hold per shipment), `ux_hold_idempotency_key` on (driver_id, idempotency_key), `ux_hold_appointment`, `ix_slot_holds_expiry`, and a CHECK that a CONFIRMED hold has an appointment_id.
- An expired HELD row blocks its slot until its status is flipped, so the hold function must expire stale rows (`hold_expires_at <= now`) in the same `BEGIN IMMEDIATE` transaction before inserting (built in `feat/slot-hold`).
- Why a new table: `appointments.appointment_status` has a CHECK without `HELD`/`EXPIRED`, which SQLite cannot alter without rebuilding the table.

## Feasibility (`scheduler.py`, deterministic, no LLM)
`check_feasibility(conn, shipment_id, slot_id, now, ...)` returns the first failing reason code, in this fixed order:
SHIPMENT_INACTIVE, WRONG_FACILITY, SLOT_BLOCKED, DOCK_UNAVAILABLE, DOCK_TYPE_MISMATCH, DOCK_WEIGHT_LIMIT, DOCK_EVENT, SLOT_TAKEN, TOO_EARLY, AFTER_LAST_START, UNLOAD_TOO_LONG, AFTER_CLOSE, AFTER_LATEST_FINISH.
`list_options(...)` returns feasible slots earliest first plus a count of rejection reasons (used by the no-slot escalation). It is read-only: showing an option is not reserving it; the hold/confirm code re-runs the check inside its own transaction.
- Dock events are read from `dock_status_events`, not only `slot_status` (audit issue 1: a slot can say OPEN while its dock is broken). CAPACITY_REDUCTION is a warning, not a block.
- Expired holds are ignored; a shipment's own hold never blocks itself.
- **Deviation from backend-spec (multi-slot):** the spec calls multi-slot unloads a phase-two limit, but standard slots are 60 min and SHP1005/1009/1014 need 75 (two are CRITICAL). A strict single-slot rule would make them unplaceable, so an unload may spill into the next contiguous slot on the same dock if that slot is also free. A booking is stored on its first slot; the next slot counts as taken by spillover (existing 75-minute appointments in the seed included). `allow_multi_slot=False` restores the spec behaviour. `docs/backend-spec.md` is updated.
- Extra codes beyond the spec: SHIPMENT_INACTIVE (cancelled/completed), DOCK_WEIGHT_LIMIT (assumption, audit issue 5) and AFTER_LAST_START (RULE005).
- Known limits (phase two, not reachable with this data: max unload 90 min, facilities close 21:00/22:00): spillover looks back one slot only (a booking spanning 3+ slots would leave the third looking free); slots starting after midnight at a facility that closes after midnight are not anchored to the opening day. After the `limit` early exit, `rejected` is partial, so show it only when fewer than `limit` options were found.
- Known limit: `list_options` runs about 10-15 queries per slot (fine at 106 slots). Before the deployed run, load state once per call and evaluate in memory.

## Assumptions (stated, to confirm with the client)
- Gate-to-dock minutes: Jaipur 15, Gurugram 10 (audit sample n=2: 20 and 7 min).
- RULE005: a slot starting exactly at 21:00 is allowed; later needs manual approval.
- Tests use `now` = 2026-08-04T10:15+05:30 because the snapshot time is not stored.
- A hold lasts about 5 minutes; a pending warehouse confirmation expires after about 30 minutes (the supplied DB has no expiry column).
- Gate-to-dock time varies by facility (audit sample n=2). The snapshot time is not stored in the DB, so code always takes `now` as an argument.
