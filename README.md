# SetuHaul: conversational dock-slot exceptions (FDE Mini Project 2)

Python 3.12, SQLite. Library versions are pinned: `requirements.txt` (runtime: python-dotenv 1.2.4, fastapi 0.165.0, uvicorn 0.54.0, pydantic 2.14.4) and `requirements-dev.txt` (adds pytest 9.2.0, httpx 0.28.1). More are added per feature.

## Setup
```
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements-dev.txt
cp env.example .env            # fill keys yourself; never commit .env
cp SetuHaul_Data_Package/setuhaul_freight_operations.db data/setuhaul_work.db   # work copy; the original is never edited
.venv/bin/python -m pytest
```
No supplied DB? Rebuild one: `db.build_from_seed("data/setuhaul_work.db")` (uses `data/setuhaul_schema_and_seed.sql`).
`DB_PATH` (in `.env`) selects the database; default `data/setuhaul_work.db`. All SQL access goes through `db.py`.

## Agent layer (`/chat`)
`POST /chat` with `Authorization: Bearer <token>` and `{"message": "...", "external_message_id": "..."}`. Identity comes ONLY from the verified token (`auth.py`, HMAC, `AUTH_SECRET`); there is no driver id in any request body or tool argument, tool arguments reject unknown fields, and every tool checks the shipment or hold belongs to the token's driver (a foreign id looks like an unknown one). Issue a demo token: `python scripts/issue_token.py DRV012 24`.
- **Code decides, the model converses:** `tools.py` has 8 tools (`get_my_shipments`, `get_shipment_context`, `declare_eta`, `list_options`, `hold_option`, `confirm_option`, `cancel_hold`, `escalate_to_human`); capacity is decided only in `scheduler.py`/`capacity.py`. Tool results carry reason codes and the driver's own facts, never another driver's data. The idempotency key for a hold is derived in code from the driver message id, never chosen by the model.
- **Memory and audit:** the supplied `chat_threads` / `chat_messages` hold the conversation (seeded threads are continued); SYSTEM rows log options shown, hold results and hand-offs. A replayed `external_message_id` returns the stored reply and never reaches the model or the tools again.
- **ETA rule (`eta.py`):** stated time is used; total delay N = PLAN ETA + N (retries and corrections replace, delays never stack, and an unchanged estimate writes no new row); repair time only = no ETA, ask. Source-trust order: operations override > warehouse estimate > driver declaration > plan; a driver never silently overwrites a higher source (escalated as contradictory data).
- **Escalation:** `escalate_to_human` writes a complete hand-off (reason code, ETA with source and confidence, priority, load type, latest finish, appointment, options shown, holds tried, next step, data issues) as an ESCALATED `driver_exceptions` row plus an INTERNAL `operational_messages` row; idempotent per case. No schema change.
- **Model:** one interface (`llm.py`). Tests use a scripted `FakeLLM` or a mocked HTTP transport: zero paid calls (the test suite sets every credential to empty, blocks outbound sockets and DNS, and a guard test asserts it). `llm_openrouter.py` is the development provider (set `OPENROUTER_API_KEY` and `OPENROUTER_MODEL`; `/chat` is 503 until both are set). Amazon Bedrock (final deployment) gets its own adapter behind the same interface.
  - **What leaves the process is redacted (`redact.py`):** every string in the messages, in tool results and in the tool-call arguments the model wrote earlier: phones (Indian mobile/landline/1800), emails, UPI ids, Aadhaar, vehicle registrations, licence numbers; Devanagari/full-width digits are normalised first. Ids, times and quantities are left alone (tested). Names are NOT detected (phase two, Presidio). Our own database keeps the originals.
  - **Key and errors:** the key appears only in the Authorization header; errors are generic (no body, prompt or key), logs hold only the exception type or HTTP status.
  - **Cost controls:** token budget `LLM_MAX_TOTAL_TOKENS` (default 300000), reserve-then-reconcile so concurrent calls cannot stampede, a response without usage is charged its estimate, failed calls are refunded. It is PER PROCESS (each uvicorn worker has its own) and there is NO per-driver rate limit yet, so one driver could spend the whole budget: set a hard credit limit on the provider key as the real backstop. History sent is bounded (last 12 messages of at most 2000 characters). One retry on 429/5xx (pause 0.5 s, honours Retry-After up to 2 s), 30 s timeout, `max_tokens` 500, temperature 0.
- **Demo clock:** the seed data is 4 Aug 2026, so set `SETUHAUL_DEMO_START=2026-08-04T10:15:00+05:30`; `clock.now()` then runs from that moment at real speed, so holds still expire in real time. It is the only wall-clock read; logic always receives `now`.
- **Enforced in code (not just the prompt):** only slots that `list_options` (or a failed hold's fresh alternatives) offered can be held; a hold can only be confirmed in a LATER driver message than the one that made it; the hold key comes from the client's message id, so a resend replays the same hold; a duplicate is recognised across all of the driver's threads and gets its own stored reply; any crash stores a safe reply and escalates, so a driver is never left "processing"; driver-derived hand-off text is control-character-stripped and marked untrusted.
- Limits (phase two): a driver's yes is checked by a deliberately conservative code rule (`guardrails.is_affirmative`: no question mark, no negation, a known yes word in English, Hindi or Hinglish), which will miss unusual phrasings (the assistant then asks again) and needs evals; no rate limit yet; a "HH:MM" time is placed on today's date (a finish after midnight is not handled); `warehouse_confirm` is not exposed over HTTP (it must be warehouse/ops-only when added); no PII redaction layer yet: add one before LangSmith tracing is switched on; `SETUHAUL_DEMO_START` must never be set in production (a warning is logged).

## Run and deploy
- Local: `DB_PATH=data/setuhaul_work.db .venv/bin/python -m uvicorn api:app --port 8000`, then `GET /health`.
- Container: `docker build -t setuhaul .` and `docker run -p 8000:8000 -v setuhaul-data:/data -e PORT=8000 setuhaul`. The image holds no secrets and no data: on first start `db.ensure_db()` builds `/data/setuhaul.db` from the committed seed and applies the migrations; later starts reuse the volume and never overwrite it. Secrets (OpenRouter, LangSmith keys) are environment variables set on the host, never baked into the image.
- The image installs from `requirements.lock` (hashed, every transitive dependency pinned; regenerate with `uv pip compile requirements.txt --python-version 3.12 --generate-hashes -o requirements.lock` whenever `requirements.txt` changes). `docker-entrypoint.sh` fixes ownership of a root-owned volume, then drops to the unprivileged `app` user. The base image tag is not pinned by digest yet. The interactive API docs are disabled; `/health` returns 503 when the database is missing or has the wrong schema.
- Any host with a persistent volume works (Fly.io, Render, Railway). Mount the volume at `/data`, set `PORT` if the platform requires it, and use `/health` as the health check. Single worker only: SQLite is one file on one volume (this is also the reason for `BEGIN IMMEDIATE`).
- `/health` returns only status and version: no paths, no keys, no row data.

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

## Booking flow (`capacity.py`, deterministic, no LLM; identity is passed in from the session token)
Showing an option is NOT reserving. `hold_slot` (HELD, 5 min, one driver) -> `confirm_hold` (appointment `PENDING_CONFIRMATION`, waits for the warehouse, 30 min) -> `warehouse_confirm` (`CONFIRMED`). `release_hold`, `expire_holds` and `expire_pending` free capacity.
- Every write runs in one `BEGIN IMMEDIATE` transaction and re-runs `scheduler.check_feasibility` inside it. The partial unique indexes are the last line of defence.
- **Idempotent:** the same (driver, idempotency key) replays the original result; confirming or warehouse-confirming twice returns the same appointment.
- **Change my appointment = one swap, never a second booking:** while the new appointment is pending it is stored with `is_current=0` and `replaced_appointment_id` set; the driver keeps the old slot until `warehouse_confirm` swaps them in one transaction (old row becomes CANCELLED/RESCHEDULED, since the supplied status list has no RESCHEDULED). If the warehouse never answers or rejects, the old appointment is untouched.
- **Fails safely:** an expired hold, or an option that became infeasible between showing and confirming it (dock broke, slot taken), returns the reason code plus fresh alternatives and writes nothing but the release. A foreign or unknown id returns the same `NOT_FOUND`.
- `warehouse_confirm` takes no identity: the API layer must expose it to warehouse/ops roles only, never to a driver token. `confirm_hold` re-checks capacity at the real `now` but judges the truck's arrival as of the hold time (the clock moving must not make a valid hold TOO_EARLY); the warehouse step skips the arrival clock. A newer confirmed choice supersedes an older pending one (`SUPERSEDED`).
- `expire_pending` only touches appointments created through a hold, never the seeded pending rows (APT1013A, APT1014A).
- Integrity proof: `tests/test_integrity.py` (10 drivers, one slot, exactly one winner; churn across adjacent slots; spillover race; duplicate holds, confirms and warehouse confirms). `evidence/02-integrity/01-mutation-check.md` shows the same race double-booking 15 of 15 times when the protections are removed.

## Assumptions (stated, to confirm with the client)
- Hold TTL 5 min and pending-confirmation TTL 30 min (the supplied DB has no expiry column).
- Gate-to-dock minutes: Jaipur 15, Gurugram 10 (audit sample n=2: 20 and 7 min).
- RULE005: a slot starting exactly at 21:00 is allowed; later needs manual approval.
- Tests use `now` = 2026-08-04T10:15+05:30 because the snapshot time is not stored.
- A hold lasts about 5 minutes; a pending warehouse confirmation expires after about 30 minutes (the supplied DB has no expiry column).
- Gate-to-dock time varies by facility (audit sample n=2). The snapshot time is not stored in the DB, so code always takes `now` as an argument.
