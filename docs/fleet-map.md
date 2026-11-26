# Fleet map (Ops tab): positions, the ETA cross-check, licences

**What it is.** An ops-only map of drivers with a trip in progress: position, distance to the facility, ETA by position vs the declared ETA, confidence (HIGH or LOW) and a mismatch flag. **What it is not.** It does not choose, hold or move a slot: `scheduler.py`, `capacity.py`, `solver.py` and `priority.py` never import `fleet.py` (a test pins it). The LLM never sees positions.

## Calculation (plain code, `fleet.py`)
- Distance: haversine (straight line). ETA by position (gate) = demo clock + distance / average speed (default 40 km/h; the median implied plan speed in the seed is about 40.6). Shown ETA adds gate entry (15 min) and the unload buffer (the shipment's expected unload minutes, else 45). The declared ETA gets the same buffers, so the comparison is like for like.
- Fresh = newest point within 10 min. Mismatch = fresh and |gap| above 20 min. HIGH = fresh and within tolerance; LOW = stale or mismatch.
- Into the revised-ETA rule (decision 3): only confidence and the mismatch flag, plus the corrected ETA when the position says LATER. A position never moves an ETA earlier.
- All numbers are config: `SETUHAUL_AVG_SPEED_KMH`, `SETUHAUL_GATE_ENTRY_MIN`, `SETUHAUL_UNLOAD_BUFFER_MIN`, `SETUHAUL_ETA_MISMATCH_MIN`, `SETUHAUL_POSITION_FRESH_MIN`, `SETUHAUL_MAX_JUMP_KMH`, `SETUHAUL_POSITION_MAX_AGE_MIN`, `SETUHAUL_POSITIONS_KEEP`, `SETUHAUL_SIMULATE_POSITIONS`.

## What the screen shows
Two kinds of ETA: **arrives at gate** (the time the chat uses: demo clock + the delay, or distance / speed) and **done unloading** (that plus gate entry and unload buffer; the comparison is made on these so both sides carry the same buffers). The tiles On time, Late and Mismatch are exclusive and add up to Drivers tracked (a mismatch is counted only as a mismatch). Static files are served with `Cache-Control: no-cache` plus an ETag, so a rebuild is picked up by the next load.

## What the driver is told
When a position corrects a claim, `declare_eta` returns a code-built sentence the assistant must relay ("Our tracking shows you about 133 km from Jaipur, so we estimate 13:24, not 10:05 ...") and the ETA row is noted `[POSITION]`, so the status line says the ETA was estimated from the tracked position, not declared by the driver. Options after a correction say they start from that time. The driver screen polls `GET /driver/state` every 15 s (database only, no model) so a warehouse confirmation or an expired hold shows without typing.

## When the cross-check runs (fixed after the second manual test)
It used to run only inside `declare_eta`, and only if the simulated point was fresh, so an 'on time' claim, a status question, or a quiet ops map showed nothing. Now: (1) in the demo each conversation lazily adds ONE fresh simulated point for its own driver (`fleet.ensure_driver_position`, config `SETUHAUL_SIMULATE_POSITIONS`, off in the unit tests); (2) `service.tracking_note` appends the code-built sentence to any model reply that did not call `declare_eta` when a fresh position says the truck is much later than the ETA on file (the ETA on file is NOT changed by it); (3) the status reply carries the same sentence. 'Option N' picks are answered by code (`degraded.hold_actions`), so the Select button does not depend on a model turn.

## Decision: code looks for slots after a position-corrected delay
When the model records a delay, the tracked position moves the arrival, and the model stops without asking for slots (first message of a chat), the service calls `list_options` itself (`by: code` in the trace) so the driver always has a next step: cards, or the no-slot hand-off written in the same turn. This is deliberately outside the NBA gate (class item 2: scheduling tools only for OFFER_SLOTS applies to the MODEL); capacity is still decided by `scheduler.py` and `capacity.py`, and nothing is held or booked by this step. Skipped when the model already called `list_options`, `hold_option` or `escalate_to_human`, and when more facts are needed (`blocked`).

## Data
`driver_positions` (migration `sql/003_driver_positions.sql`, idempotent, applied on start; the supplied DB file is never edited). Latest N points per driver, pruned on write. `source` is `SIMULATED` or `DRIVER_SHARED`.
- Simulator (`fleet.simulate`, `scripts/simulate_positions.py`): seeded and deterministic; each driver sits on the straight line from the origin city to the facility, at the point matching their declared ETA plus a seeded error (about 70% small, 20% late, 10% early). City coordinates are approximate. Everything is labelled "Simulated positions" on screen.
- `POST /driver/position` (driver token; never a driver id in the body): range check, finite numbers, timezone required, stale (older than 30 min) and future timestamps refused, speed jump above 120 km/h from the previous point refused, 6 per minute. A fresh shared point beats the simulator.
- `GET /ops/fleet`: ops only, masked phones, nothing for a driver without a trip in progress.

## Security
Ops role only; phones masked; positions in logs rounded to 2 decimals (about 1 km); no positions in traces or prompts; CSP stays `script-src 'self'` with no inline code, and `img-src` allows only `https://tile.openstreetmap.org`.

## Map library and licences
| Item | Licence | Note |
|---|---|---|
| Leaflet 1.9.4 | BSD-2-Clause | vendored into `ui/static/vendor/leaflet/` by `bash scripts/vendor_leaflet.sh` (no CDN); if the files are missing the page shows a plain canvas schematic |
| OpenStreetMap data and tiles | ODbL; tile usage policy | demo volume only (a handful of viewers), attribution shown on the map; production would use a paid or self-hosted tile source |
| Everything else | none added | no new Python dependency, no paid API |

## Privacy note
Ops sees the position of a named driver (phone masked, position rounded to 4 decimals, about 11 m). It is shown only to the ops role, never sent to the model, never in traces, and logged only rounded to 2 decimals. City and facility coordinates in `fleet.py` are approximate, simulation-only inputs. `GET /ops/fleet` writes simulated points on read (config `SETUHAUL_SIMULATE_POSITIONS=off` for any deployment that must not show simulated data).

## Known limits (say them)
Straight-line distance understates roads; speed is an average, not measured; positions are simulated; the origin coordinates are approximate; no live GPS feed; one trip per driver is tracked. Phase two: driver-shared GPS from a phone, road routing, per-lane speeds.
