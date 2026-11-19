"""Deterministic feasibility and ranking. NO LLM here: the model only turns reason codes into plain words.

Pure functions of (database state, shipment, slot, `now`). The clock is never read: `now` is always passed in
so tests are deterministic. Read-only; committing a slot is db/slot-hold code, which re-runs check_feasibility
inside its own BEGIN IMMEDIATE transaction (showing an option is NOT reserving it).

Reason codes, in the fixed order they are evaluated (first failure wins):
  SHIPMENT_INACTIVE, WRONG_FACILITY, SLOT_BLOCKED, DOCK_UNAVAILABLE, DOCK_TYPE_MISMATCH, DOCK_WEIGHT_LIMIT,
  DOCK_EVENT, SLOT_TAKEN, TOO_EARLY, AFTER_LAST_START, UNLOAD_TOO_LONG (the span of slots the unload needs),
  AFTER_CLOSE, AFTER_LATEST_FINISH.
SHIPMENT_INACTIVE, DOCK_WEIGHT_LIMIT (audit issue 5, an assumption) and AFTER_LAST_START (facility rule RULE005)
extend the spec's list. AFTER_CLOSE tests when the unload FINISHES, not when the slot ends.

Slot occupancy: an appointment or hold is stored on its first slot only. A slot also counts as taken when the previous
contiguous slot on the same dock holds a (live) booking whose unload runs longer than that slot (SLOT_TAKEN, "spillover").
Timestamps are compared as datetimes, all normalised to +05:30 at entry (stored text is always +05:30).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

# --- reason codes -------------------------------------------------------------------------------
SHIPMENT_INACTIVE = "SHIPMENT_INACTIVE"
WRONG_FACILITY = "WRONG_FACILITY"
SLOT_BLOCKED = "SLOT_BLOCKED"
DOCK_UNAVAILABLE = "DOCK_UNAVAILABLE"
DOCK_TYPE_MISMATCH = "DOCK_TYPE_MISMATCH"
DOCK_WEIGHT_LIMIT = "DOCK_WEIGHT_LIMIT"
DOCK_EVENT = "DOCK_EVENT"
SLOT_TAKEN = "SLOT_TAKEN"
TOO_EARLY = "TOO_EARLY"
AFTER_LAST_START = "AFTER_LAST_START"
AFTER_CLOSE = "AFTER_CLOSE"
AFTER_LATEST_FINISH = "AFTER_LATEST_FINISH"
UNLOAD_TOO_LONG = "UNLOAD_TOO_LONG"
RESERVED_FOR_HIGHER_PRIORITY = "RESERVED_FOR_HIGHER_PRIORITY"   # offer-time ordering only: see priority.py

ACTIVE_APPOINTMENT = ("PENDING_CONFIRMATION", "CONFIRMED", "IN_PROGRESS")
INACTIVE_SHIPMENT = ("COMPLETED", "CANCELLED")
ACTIVE_IN = ",".join("?" * len(ACTIVE_APPOINTMENT))  # placeholders only, built from a constant tuple (no user input)
BLOCKING_EVENTS = ("MAINTENANCE", "BREAKDOWN", "MANUAL_BLOCK")  # CAPACITY_REDUCTION is a warning, not a block

# ASSUMPTION (audit file 12: only n=2 samples, 20 min and 7 min): gate-to-dock minutes vary by facility.
GATE_TO_DOCK_MIN = {"FAC-JAI-01": 15, "FAC-GGN-01": 10}
DEFAULT_GATE_TO_DOCK_MIN = 15


@dataclass(frozen=True)
class Feasibility:
    ok: bool
    reason: str | None = None          # reason code when not ok
    detail: str = ""                    # machine-readable facts for the LLM / hand-off record
    slot_ids: tuple[str, ...] = ()      # slots this booking would occupy (more than one when the unload spills over)
    warnings: tuple[str, ...] = ()
    arrival: datetime | None = None     # max(ETA, now) + gate-to-dock


@dataclass(frozen=True)
class Option:
    slot_ids: tuple[str, ...]
    dock_id: str
    dock_code: str
    start: datetime
    end: datetime                       # end of the last occupied slot
    warnings: tuple[str, ...] = ()


@dataclass
class OptionsResult:
    options: list[Option] = field(default_factory=list)
    rejected: dict[str, int] = field(default_factory=dict)   # reason code -> number of candidate slots
    eta: datetime | None = None
    eta_source: str = ""
    eta_confidence: str = ""


def _dt(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(IST)


def _aware(value: datetime | None, name: str) -> datetime | None:
    """Reject naive datetimes (no silent timezone guesses) and normalise to +05:30."""
    if value is None:
        return None
    if value.tzinfo is None:
        raise ValueError(f"`{name}` must be timezone-aware")
    return value.astimezone(IST)


def _need_rows(conn: sqlite3.Connection) -> None:
    if conn.row_factory is not sqlite3.Row:
        raise ValueError("connection must come from db.connect() (row_factory=sqlite3.Row)")


def _has_holds_table(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='slot_holds'").fetchone() is not None


def _rule_value(conn, facility_id: str, rule_type: str) -> str | None:
    r = conn.execute(
        "SELECT rule_value FROM facility_rules WHERE facility_id=? AND rule_type=? AND active_flag=1",
        (facility_id, rule_type)).fetchone()
    return r[0] if r else None


def effective_eta(conn, shipment_id: str) -> tuple[datetime, str, str]:
    r = conn.execute("SELECT effective_eta_ts, eta_source, eta_confidence FROM v_latest_eta WHERE shipment_id=?",
                     (shipment_id,)).fetchone()
    if r is None:
        raise ValueError(f"unknown shipment {shipment_id}")
    return _dt(r[0]), r[1], r[2]


def _event_intervals(conn, dock_id: str) -> list[tuple[datetime, datetime | None, str]]:
    """Blocking events for a dock as (start, end, type). An open-ended event ends at a later REOPENED event."""
    rows = conn.execute(
        "SELECT event_type, event_start_ts, event_end_ts FROM dock_status_events WHERE dock_id=? ORDER BY event_start_ts",
        (dock_id,)).fetchall()
    reopen = [_dt(r[1]) for r in rows if r[0] == "REOPENED"]
    out = []
    for etype, s, e in rows:
        if etype not in BLOCKING_EVENTS + ("CAPACITY_REDUCTION",):
            continue
        start = _dt(s)
        end = _dt(e) if e else next((r for r in reopen if r >= start), None)
        out.append((start, end, etype))
    return out


def _slot_blocker(conn, slot, shipment_id: str, now: datetime, with_events=True,
                  ignore_appointment_id: str | None = None) -> tuple[str, str] | None:
    """(reason, detail) if this single slot cannot be used by this shipment, else None.
    `ignore_appointment_id`: a pending appointment being re-checked at confirmation must not block itself."""
    if slot["slot_status"] != "OPEN":
        return SLOT_BLOCKED, f"slot {slot['slot_id']} status {slot['slot_status']} ({slot['block_reason'] or 'no reason'})"
    s, e = _dt(slot["slot_start_ts"]), _dt(slot["slot_end_ts"])
    if with_events:
        for es, ee, etype in _event_intervals(conn, slot["dock_id"]):
            if etype in BLOCKING_EVENTS and es < e and (ee is None or ee > s):
                return DOCK_EVENT, f"{etype} on {slot['dock_id']} {es.isoformat()}..{ee.isoformat() if ee else 'open-ended'}"
    taken = conn.execute(
        f"SELECT appointment_id FROM appointments WHERE slot_id=? AND appointment_status IN ({ACTIVE_IN}) AND appointment_id<>?",
        (slot["slot_id"], *ACTIVE_APPOINTMENT, ignore_appointment_id or "")).fetchone()
    if taken:
        return SLOT_TAKEN, f"slot {slot['slot_id']} has active appointment {taken[0]}"
    holds = _has_holds_table(conn)
    now_ts = now.isoformat(timespec="seconds")  # `now` is normalised to +05:30, same as stored text
    if holds:
        h = conn.execute(  # expired holds are ignored; the shipment's own hold never blocks itself
            "SELECT hold_id FROM slot_holds WHERE slot_id=? AND hold_status='HELD' AND hold_expires_at>? AND shipment_id<>?",
            (slot["slot_id"], now_ts, shipment_id)).fetchone()
        if h:
            return SLOT_TAKEN, f"slot {slot['slot_id']} has a live hold {h[0]}"
    # spillover: the previous contiguous slot on this dock holds a booking whose unload runs into this slot
    prev = conn.execute("SELECT slot_id, slot_start_ts, slot_end_ts FROM appointment_slots WHERE dock_id=? AND slot_end_ts=?",
                        (slot["dock_id"], slot["slot_start_ts"])).fetchone()
    if prev:
        prev_min = (_dt(prev["slot_end_ts"]) - _dt(prev["slot_start_ts"])).total_seconds() / 60
        sp = conn.execute(
            f"SELECT a.appointment_id FROM appointments a JOIN shipments x ON x.shipment_id=a.shipment_id "
            f"WHERE a.slot_id=? AND a.appointment_status IN ({ACTIVE_IN}) AND x.expected_unload_min>? AND a.shipment_id<>?",
            (prev["slot_id"], *ACTIVE_APPOINTMENT, prev_min, shipment_id)).fetchone()
        if sp:
            return SLOT_TAKEN, f"spillover: appointment {sp[0]} on the previous slot runs into slot {slot['slot_id']}"
        if holds:
            sp = conn.execute(
                "SELECT h.hold_id FROM slot_holds h JOIN shipments x ON x.shipment_id=h.shipment_id WHERE h.slot_id=? "
                "AND h.hold_status='HELD' AND h.hold_expires_at>? AND x.expected_unload_min>? AND h.shipment_id<>?",
                (prev["slot_id"], now_ts, prev_min, shipment_id)).fetchone()
            if sp:
                return SLOT_TAKEN, f"spillover: hold {sp[0]} on the previous slot runs into slot {slot['slot_id']}"
    return None


def check_feasibility(conn: sqlite3.Connection, shipment_id: str, slot_id: str, now: datetime, *,
                      eta: datetime | None = None, latest_finish: datetime | None = None,
                      gate_to_dock_min: int | None = None, allow_multi_slot: bool = True,
                      ignore_appointment_id: str | None = None, timing_now: datetime | None = None,
                      check_arrival: bool = True) -> Feasibility:
    """Can this shipment use this slot (and any contiguous follow-on slots its unload needs)? First failing rule wins.

    `timing_now` replaces `now` ONLY in the arrival calculation (the confirm step re-checks capacity with the real `now`
    but judges the truck's arrival as of the moment the hold was granted, so a valid hold does not turn TOO_EARLY just
    because the clock moved). `check_arrival=False` skips TOO_EARLY entirely (the warehouse is making the call)."""
    now, eta, latest_finish = _aware(now, "now"), _aware(eta, "eta"), _aware(latest_finish, "latest_finish")
    _need_rows(conn)
    sh = conn.execute("SELECT * FROM shipments WHERE shipment_id=?", (shipment_id,)).fetchone()
    if sh is None:
        raise ValueError(f"unknown shipment {shipment_id}")
    slot = conn.execute(
        "SELECT s.*, d.dock_code, d.dock_type, d.supports_refrigerated, d.max_vehicle_weight_kg, d.dock_status, "
        "f.close_time, f.open_time FROM appointment_slots s JOIN docks d ON d.dock_id=s.dock_id "
        "JOIN facilities f ON f.facility_id=s.facility_id WHERE s.slot_id=?", (slot_id,)).fetchone()
    if slot is None:
        raise ValueError(f"unknown slot {slot_id}")

    def no(reason, detail, **kw):
        return Feasibility(False, reason, detail, **kw)

    if sh["current_status"] in INACTIVE_SHIPMENT:
        return no(SHIPMENT_INACTIVE, f"shipment status {sh['current_status']}")
    if slot["facility_id"] != sh["destination_facility_id"]:
        return no(WRONG_FACILITY, f"shipment goes to {sh['destination_facility_id']}, slot is at {slot['facility_id']}")
    if slot["slot_status"] != "OPEN":
        return no(SLOT_BLOCKED, _slot_blocker(conn, slot, shipment_id, now, with_events=False)[1])
    if slot["dock_status"] != "ACTIVE":
        return no(DOCK_UNAVAILABLE, f"dock {slot['dock_id']} status {slot['dock_status']}")

    # dock type: temperature-controlled -> reefer; heavy threshold (RULE004); explicit type; flexible loads keep off the reefer dock
    heavy_kg = _rule_value(conn, sh["destination_facility_id"], "HEAVY_DOCK_REQUIRED_KG")
    if sh["temperature_control_required"]:
        if slot["dock_type"] != "REEFER" and not slot["supports_refrigerated"]:
            return no(DOCK_TYPE_MISMATCH, "temperature-controlled load needs the reefer dock")
    elif heavy_kg and sh["load_weight_kg"] > int(heavy_kg):
        if slot["dock_type"] != "HEAVY":
            return no(DOCK_TYPE_MISMATCH, f"load {sh['load_weight_kg']} kg is above {heavy_kg} kg: heavy dock required")
    elif sh["required_dock_type"] != "ANY":
        if slot["dock_type"] != sh["required_dock_type"]:
            return no(DOCK_TYPE_MISMATCH, f"needs {sh['required_dock_type']} dock, slot is on {slot['dock_type']}")
    elif slot["dock_type"] == "REEFER":
        return no(DOCK_TYPE_MISMATCH, "flexible load is kept off the reefer dock")
    # ASSUMPTION (audit issue 5): dock max_vehicle_weight_kg is compared with the load weight.
    if sh["load_weight_kg"] > slot["max_vehicle_weight_kg"]:
        return no(DOCK_WEIGHT_LIMIT, f"load {sh['load_weight_kg']} kg exceeds dock limit {slot['max_vehicle_weight_kg']} kg")

    blocker = _slot_blocker(conn, slot, shipment_id, now, ignore_appointment_id=ignore_appointment_id)
    if blocker:
        return no(*blocker)

    # timing
    if eta is None:
        eta = effective_eta(conn, shipment_id)[0]
    gate = GATE_TO_DOCK_MIN.get(slot["facility_id"], DEFAULT_GATE_TO_DOCK_MIN) if gate_to_dock_min is None else gate_to_dock_min
    arrival = max(eta, _aware(timing_now, "timing_now") or now) + timedelta(minutes=gate)
    start, end = _dt(slot["slot_start_ts"]), _dt(slot["slot_end_ts"])
    if check_arrival and arrival > start:
        return no(TOO_EARLY, f"truck can reach the dock at {arrival.isoformat()}, slot starts {start.isoformat()}", arrival=arrival)
    last_start = _rule_value(conn, slot["facility_id"], "LAST_NEW_START_TIME")  # RULE005
    if last_start:
        hh, mm = (int(x) for x in last_start.split(":"))
        if start.timetz().replace(tzinfo=None) > time(hh, mm):  # ASSUMPTION (audit issue 10): a start exactly at the limit is allowed
            return no(AFTER_LAST_START, f"slot starts after {last_start}: manual approval needed", arrival=arrival)

    # unload span: the first slot plus contiguous free slots on the same dock when the unload runs longer
    unload = timedelta(minutes=sh["expected_unload_min"])
    slot_ids, span_end, warnings = [slot["slot_id"]], end, []
    while span_end - start < unload:
        if not allow_multi_slot:
            return no(UNLOAD_TOO_LONG, f"unload {sh['expected_unload_min']} min does not fit one {int((end - start).total_seconds() // 60)} min slot", arrival=arrival)
        nxt = conn.execute("SELECT * FROM appointment_slots WHERE dock_id=? AND slot_start_ts=?",
                           (slot["dock_id"], span_end.isoformat(timespec="seconds"))).fetchone()
        why = _slot_blocker(conn, nxt, shipment_id, now, ignore_appointment_id=ignore_appointment_id) if nxt else (SLOT_BLOCKED, "no following slot on this dock")
        if why:
            return no(UNLOAD_TOO_LONG, f"unload {sh['expected_unload_min']} min needs the next slot too: {why[0]} ({why[1]})", arrival=arrival)
        slot_ids.append(nxt["slot_id"])
        span_end = _dt(nxt["slot_end_ts"])
    if len(slot_ids) > 1:
        warnings.append(f"unload spans {len(slot_ids)} slots")
    finish = start + unload
    close = datetime.combine(start.date(), time(*(int(x) for x in slot["close_time"].split(":"))), tzinfo=start.tzinfo)
    if slot["close_time"] <= slot["open_time"]:  # facility closes after midnight: close is on the next day
        close += timedelta(days=1)
    if finish > close:
        return no(AFTER_CLOSE, f"unload would finish {finish.isoformat()}, facility closes {close.isoformat()}", arrival=arrival)
    if latest_finish is not None and finish > latest_finish:
        return no(AFTER_LATEST_FINISH, f"unload would finish {finish.isoformat()}, driver's latest finish {latest_finish.isoformat()}", arrival=arrival)
    if any(et == "CAPACITY_REDUCTION" and es < span_end and (ee is None or ee > start)
           for es, ee, et in _event_intervals(conn, slot["dock_id"])):
        warnings.append("dock has reduced capacity at this time")
    return Feasibility(True, None, f"arrival {arrival.isoformat()}, unload done {finish.isoformat()}",
                       tuple(slot_ids), tuple(warnings), arrival)


def list_options(conn: sqlite3.Connection, shipment_id: str, now: datetime, *, eta: datetime | None = None,
                 latest_finish: datetime | None = None, limit: int = 5, gate_to_dock_min: int | None = None,
                 allow_multi_slot: bool = True, exclude_slots: frozenset = frozenset()) -> OptionsResult:
    """Feasible slots for one shipment, earliest first (ties: dock code). `rejected` counts why other slots failed,
    which is what the no-slot escalation hand-off reports. Ranking across competing drivers is a separate policy.
    Scanning stops once `limit` options are found, so `rejected` is complete only when fewer than `limit` options exist
    (always the case for the no-slot escalation). TODO before the deployed run: load shipment, rules, events, bookings
    and holds once per call and evaluate in memory (about 10-15 queries per slot today; fine at 106 slots)."""
    now, eta, latest_finish = _aware(now, "now"), _aware(eta, "eta"), _aware(latest_finish, "latest_finish")
    _need_rows(conn)
    sh = conn.execute("SELECT destination_facility_id FROM shipments WHERE shipment_id=?", (shipment_id,)).fetchone()
    if sh is None:
        raise ValueError(f"unknown shipment {shipment_id}")
    e_dt, src, conf = effective_eta(conn, shipment_id)
    res = OptionsResult(eta=eta or e_dt, eta_source="OVERRIDE" if eta else src, eta_confidence="" if eta else conf)
    rows = conn.execute(
        "SELECT s.slot_id, s.slot_start_ts, d.dock_id, d.dock_code FROM appointment_slots s JOIN docks d USING(dock_id) "
        "WHERE s.facility_id=? ORDER BY s.slot_start_ts, d.dock_code", (sh["destination_facility_id"],)).fetchall()
    for r in rows:
        if len(res.options) >= limit:
            break
        f = check_feasibility(conn, shipment_id, r["slot_id"], now, eta=eta, latest_finish=latest_finish,
                              gate_to_dock_min=gate_to_dock_min, allow_multi_slot=allow_multi_slot)
        if not f.ok:
            res.rejected[f.reason] = res.rejected.get(f.reason, 0) + 1
            continue
        if exclude_slots and set(f.slot_ids) & exclude_slots:   # kept for a higher-ranked truck: offered to it first (nothing is held)
            res.rejected[RESERVED_FOR_HIGHER_PRIORITY] = res.rejected.get(RESERVED_FOR_HIGHER_PRIORITY, 0) + 1
            continue
        if len(res.options) < limit:
            last = conn.execute("SELECT slot_end_ts FROM appointment_slots WHERE slot_id=?", (f.slot_ids[-1],)).fetchone()
            res.options.append(Option(f.slot_ids, r["dock_id"], r["dock_code"], _dt(r["slot_start_ts"]), _dt(last[0]), f.warnings))
    return res
