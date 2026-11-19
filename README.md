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

## Assumptions (stated, to confirm with the client)
- A hold lasts about 5 minutes; a pending warehouse confirmation expires after about 30 minutes (the supplied DB has no expiry column).
- Gate-to-dock time varies by facility (audit sample n=2). The snapshot time is not stored in the DB, so code always takes `now` as an argument.
