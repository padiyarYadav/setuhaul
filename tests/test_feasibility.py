"""Feasibility rules against the real seed data. Zero paid API calls; `now` is passed in (never the clock)."""
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import db
import scheduler as sc

NOW = datetime.fromisoformat("2026-08-04T10:15:00+05:30")  # ASSUMPTION: snapshot time is not stored in the DB


@pytest.fixture()
def conn(tmp_path):
    path = tmp_path / "t.db"
    db.build_from_seed(path)
    c = db.connect(path)
    db.apply_migrations(c)
    yield c
    c.close()


def dt(s):
    return datetime.fromisoformat(f"2026-08-04T{s}:00+05:30")


def add_slot(c, slot_id, dock_id, start, end, facility="FAC-JAI-01", status="OPEN"):
    c.execute("INSERT INTO appointment_slots(slot_id,facility_id,dock_id,slot_start_ts,slot_end_ts,slot_status,created_at) "
              "VALUES (?,?,?,?,?,?,?)", (slot_id, facility, dock_id, dt(start).isoformat(), dt(end).isoformat(), status, NOW.isoformat()))


def add_hold(c, hold_id, slot_id, shipment_id, expires="10:20", status="HELD"):
    drv = c.execute("SELECT driver_id FROM shipments WHERE shipment_id=?", (shipment_id,)).fetchone()[0]
    c.execute("INSERT INTO slot_holds(hold_id,slot_id,shipment_id,driver_id,hold_status,idempotency_key,created_at,"
              "hold_expires_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
              (hold_id, slot_id, shipment_id, drv, status, hold_id, dt("10:10").isoformat(), dt(expires).isoformat(), dt("10:10").isoformat()))


def free_standard_slot(c, dock="DOCK-JAI-D1", after="2026-08-04T12:00"):
    """First OPEN slot on a standard dock after `after` with no appointment (and no dock event on that dock)."""
    r = c.execute(
        "SELECT slot_id, slot_start_ts FROM appointment_slots s WHERE dock_id=? AND slot_status='OPEN' AND slot_start_ts>=? "
        "AND NOT EXISTS (SELECT 1 FROM appointments a WHERE a.slot_id=s.slot_id AND a.appointment_status IN "
        "('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')) ORDER BY slot_start_ts LIMIT 1", (dock, after)).fetchone()
    return r[0], r[1]


def reason(c, ship, slot, **kw):
    return sc.check_feasibility(c, ship, slot, kw.pop("now", NOW), **kw).reason


# ---- audit issue 1: slot says OPEN but the dock is broken ----------------------------------------------------
def test_open_slot_during_breakdown_is_dock_event(conn):
    # SLOT-JAI-030 (D3, 09:00-10:00) is OPEN and overlaps DEVT001 (breakdown 09:15-13:00); APT1005 sits on it.
    assert reason(conn, "SHP1012", "SLOT-JAI-030", eta=dt("08:00")) == sc.DOCK_EVENT


def test_blocked_slot_and_wrong_facility(conn):
    assert reason(conn, "SHP1012", "SLOT-JAI-031") == sc.SLOT_BLOCKED
    assert reason(conn, "SHP1021", "SLOT-JAI-045") == sc.WRONG_FACILITY  # SHP1021 goes to Gurugram


def test_cancelled_shipment_is_inactive(conn):
    assert reason(conn, "SHP1019", "SLOT-JAI-045") == sc.SHIPMENT_INACTIVE


# ---- dock type / weight -------------------------------------------------------------------------------------
def test_reefer_only_on_reefer_dock_and_heavy_only_on_heavy(conn):
    r = sc.list_options(conn, "SHP1010", NOW, limit=50)
    assert r.options and {o.dock_code for o in r.options} == {"D5"}
    h = sc.list_options(conn, "SHP1016", NOW, limit=50)
    assert h.options and {o.dock_code for o in h.options} == {"D6"}


def test_weight_limit(conn):
    # SHP1014 is 21,000 kg; DOCK-JAI-D1 and D3 allow 20,000 kg (audit issue 5, an assumption)
    d1_slot = conn.execute("SELECT slot_id FROM appointment_slots WHERE dock_id='DOCK-JAI-D1' AND slot_start_ts>='2026-08-04T12:00' "
                           "ORDER BY slot_start_ts LIMIT 1").fetchone()[0]
    assert reason(conn, "SHP1014", d1_slot) == sc.DOCK_WEIGHT_LIMIT


# ---- audit issue 2 / ladder L6: reefer with no feasible slot ------------------------------------------------
def test_reefer_after_maintenance_has_no_option_and_reasons(conn):
    r = sc.list_options(conn, "SHP1015", NOW, limit=50)  # ETA 18:30, D5 slot 066 ends 18:00, 067-070 blocked
    assert r.options == []
    # all 79 Jaipur slots accounted for: 62 non-reefer, 8 too early, 7 blocked (incl. maintenance 067-070), 2 taken
    assert r.rejected == {sc.DOCK_TYPE_MISMATCH: 62, sc.TOO_EARLY: 8, sc.SLOT_BLOCKED: 7, sc.SLOT_TAKEN: 2}


# ---- timing -------------------------------------------------------------------------------------------------
def test_too_early_uses_max_of_eta_and_now_plus_gate_to_dock(conn):
    slot, start = free_standard_slot(conn)
    s = datetime.fromisoformat(start)
    ok = sc.check_feasibility(conn, "SHP1012", slot, NOW, eta=s - timedelta(minutes=15))  # arrival == slot start (gate 15)
    late = sc.check_feasibility(conn, "SHP1012", slot, NOW, eta=s - timedelta(minutes=14))
    assert late.reason == sc.TOO_EARLY
    assert ok.ok and ok.reason is None
    # an ETA in the past is clamped to now
    assert sc.check_feasibility(conn, "SHP1012", slot, s - timedelta(minutes=10), eta=dt("06:00")).reason == sc.TOO_EARLY


def test_rule005_last_start_and_boundary(conn):
    add_slot(conn, "SLOT-T-LATE", "DOCK-JAI-D1", "21:30", "22:00")
    add_slot(conn, "SLOT-T-EDGE", "DOCK-JAI-D2", "21:00", "21:45")
    assert reason(conn, "SHP1012", "SLOT-T-LATE", eta=dt("12:00")) == sc.AFTER_LAST_START
    assert reason(conn, "SHP1012", "SLOT-T-EDGE", eta=dt("12:00")) is None  # start exactly 21:00 is allowed (assumption)


def test_after_close_and_after_latest_finish(conn):
    add_slot(conn, "SLOT-T-CLOSE", "DOCK-JAI-D1", "20:45", "21:45")
    # RULE005 passes (20:45 <= 21:00), unload 45 min finishes 21:30, facility closes 22:00 -> ok; make it fail with a 90 min unload via HEAVY? use latest_finish
    assert reason(conn, "SHP1012", "SLOT-T-CLOSE", eta=dt("12:00")) is None
    assert reason(conn, "SHP1012", "SLOT-T-CLOSE", eta=dt("12:00"), latest_finish=dt("21:00")) == sc.AFTER_LATEST_FINISH
    add_slot(conn, "SLOT-T-CLOSE2", "DOCK-JAI-D2", "21:00", "22:30")  # 90 min slot, unload 45 ends 21:45: ok
    conn.execute("UPDATE facilities SET close_time='21:30' WHERE facility_id='FAC-JAI-01'")
    assert reason(conn, "SHP1012", "SLOT-T-CLOSE2", eta=dt("12:00")) == sc.AFTER_CLOSE


# ---- capacity: taken, held, expired, own hold -----------------------------------------------------------------
def test_active_appointment_and_live_hold_block_expired_hold_does_not(conn):
    slot = conn.execute("SELECT slot_id FROM appointment_slots WHERE dock_id='DOCK-JAI-D1' AND slot_start_ts>='2026-08-04T14:00' "
                        "AND slot_status='OPEN' ORDER BY slot_start_ts LIMIT 1").fetchone()[0]
    eta = dt("11:00")
    assert reason(conn, "SHP1012", slot, eta=eta) is None
    add_hold(conn, "H1", slot, "SHP1013", expires="10:20")  # live at NOW 10:15
    assert reason(conn, "SHP1012", slot, eta=eta) == sc.SLOT_TAKEN
    assert reason(conn, "SHP1013", slot, eta=eta) is None   # the holder is not blocked by its own hold
    assert reason(conn, "SHP1012", slot, eta=eta, now=dt("10:25")) is None  # hold expired at 10:20
    # APT1004 is CONFIRMED on SLOT-JAI-016 (D2, standard, active; DEVT003 is only a capacity reduction)
    assert reason(conn, "SHP1012", "SLOT-JAI-016", eta=dt("06:00")) == sc.SLOT_TAKEN


# ---- unload span ---------------------------------------------------------------------------------------------
def test_long_unload_spans_two_slots_and_can_be_turned_off(conn):
    # SHP1009 (CRITICAL, 20,000 kg, 75 min) cannot fit a 60 min standard slot
    on = sc.list_options(conn, "SHP1009", NOW, limit=50)
    assert on.options, on.rejected
    assert all(len(o.slot_ids) == 2 for o in on.options)
    off = sc.list_options(conn, "SHP1009", NOW, limit=50, allow_multi_slot=False)
    assert off.options == [] and off.rejected.get(sc.UNLOAD_TOO_LONG, 0) > 0


def test_second_slot_taken_makes_spanning_option_infeasible(conn):
    first = sc.list_options(conn, "SHP1009", NOW, limit=1).options[0]
    assert len(first.slot_ids) == 2
    add_hold(conn, "H2", first.slot_ids[-1], "SHP1013")  # someone holds the slot the unload would spill into
    f = sc.check_feasibility(conn, "SHP1009", first.slot_ids[0], NOW)
    assert f.reason == sc.UNLOAD_TOO_LONG


# ---- ranking / determinism / no clock ---------------------------------------------------------------------------
def test_options_are_earliest_first_and_after_arrival(conn):
    r = sc.list_options(conn, "SHP1006", NOW, limit=10)  # ETA 11:20 + 15 gate = 11:35 earliest arrival
    assert r.options
    starts = [o.start for o in r.options]
    assert starts == sorted(starts) and starts[0] >= dt("11:35")
    assert not any(o.dock_code in ("D5", "D6") for o in r.options)  # reefer and heavy docks are not for a standard load
    assert not any(o.dock_code == "D3" and o.start < dt("13:00") for o in r.options)  # D3 breakdown until 13:00


def test_deterministic_and_never_reads_the_clock(conn):
    a = sc.list_options(conn, "SHP1006", NOW, limit=10)
    b = sc.list_options(conn, "SHP1006", NOW, limit=10)
    assert [o.slot_ids for o in a.options] == [o.slot_ids for o in b.options]
    src = Path(sc.__file__).read_text()
    assert not re.search(r"\.now\(|today\(|utcnow|time\.time|time\.monotonic", src)


def test_naive_now_rejected(conn):
    with pytest.raises(ValueError):
        sc.check_feasibility(conn, "SHP1012", "SLOT-JAI-045", datetime(2026, 8, 4, 10, 15))


# ---- synthetic isolated dock for events, spill and midnight cases --------------------------------------------
@pytest.fixture()
def d9(conn):
    conn.execute("INSERT INTO docks(dock_id,facility_id,dock_code,dock_type,supports_refrigerated,max_vehicle_weight_kg,dock_status) "
                 "VALUES ('DOCK-JAI-D9','FAC-JAI-01','D9','STANDARD',0,25000,'ACTIVE')")
    return conn


def ev(c, event_id, etype, start, end=None, dock="DOCK-JAI-D9"):
    c.execute("INSERT INTO dock_status_events(dock_event_id,dock_id,event_type,event_start_ts,event_end_ts,reason,created_at) "
              "VALUES (?,?,?,?,?,?,?)", (event_id, dock, etype, dt(start).isoformat(), dt(end).isoformat() if end else None, "test", NOW.isoformat()))


def test_open_ended_event_ends_at_later_reopened_event(d9):
    for sid, a, b in (("S1", "12:00", "13:00"), ("S2", "14:00", "15:00"), ("S3", "15:00", "16:00")):
        add_slot(d9, sid, "DOCK-JAI-D9", a, b)
    ev(d9, "E1", "BREAKDOWN", "12:00")                 # open-ended
    ev(d9, "E2", "REOPENED", "15:00")
    kw = dict(eta=dt("08:00"))
    assert reason(d9, "SHP1012", "S1", **kw) == sc.DOCK_EVENT
    assert reason(d9, "SHP1012", "S2", **kw) == sc.DOCK_EVENT
    assert reason(d9, "SHP1012", "S3", **kw) is None   # event ends exactly when S3 starts (half-open interval)


def test_reopened_on_another_dock_does_not_end_the_event(d9):
    add_slot(d9, "S3", "DOCK-JAI-D9", "15:00", "16:00")
    ev(d9, "E1", "BREAKDOWN", "12:00")
    ev(d9, "E2", "REOPENED", "13:00", dock="DOCK-JAI-D1")
    assert reason(d9, "SHP1012", "S3", eta=dt("08:00")) == sc.DOCK_EVENT


def test_event_ending_exactly_at_slot_start_does_not_block(d9):
    add_slot(d9, "S1", "DOCK-JAI-D9", "12:00", "13:00")
    ev(d9, "E1", "MAINTENANCE", "11:00", "12:00")
    assert reason(d9, "SHP1012", "S1", eta=dt("08:00")) is None


def test_capacity_reduction_is_a_warning_not_a_block(d9):
    add_slot(d9, "S1", "DOCK-JAI-D9", "12:00", "13:00")
    ev(d9, "E1", "CAPACITY_REDUCTION", "11:30", "12:30")
    f = sc.check_feasibility(d9, "SHP1012", "S1", NOW, eta=dt("08:00"))
    assert f.ok and any("reduced capacity" in w for w in f.warnings)


def test_spill_with_no_following_slot_or_with_a_gap_is_unload_too_long(d9):
    add_slot(d9, "S4", "DOCK-JAI-D9", "16:00", "17:00")                 # last slot of the day, SHP1009 needs 75 min
    add_slot(d9, "S5", "DOCK-JAI-D9", "18:00", "19:00")
    add_slot(d9, "S6", "DOCK-JAI-D9", "19:30", "20:30")                 # gap of 30 min after S5
    for sid in ("S4", "S5"):
        f = sc.check_feasibility(d9, "SHP1009", sid, NOW, eta=dt("08:00"))
        assert f.reason == sc.UNLOAD_TOO_LONG, (sid, f)


def test_spillover_from_an_existing_booking_occupies_the_next_slot(d9):
    add_slot(d9, "S1", "DOCK-JAI-D9", "17:00", "18:00")
    add_slot(d9, "S2", "DOCK-JAI-D9", "18:00", "19:00")
    # SHP1009 (75 min) is confirmed on S1, so it also uses the first 15 min of S2
    d9.execute("INSERT INTO appointments(appointment_id,shipment_id,slot_id,appointment_status,booking_source,is_current,"
               "booked_at,updated_at) VALUES ('APT-T','SHP1009','S1','CONFIRMED','PLANNER',0,?,?)", (NOW.isoformat(), NOW.isoformat()))
    f = sc.check_feasibility(d9, "SHP1012", "S2", NOW, eta=dt("08:00"))
    assert f.reason == sc.SLOT_TAKEN and "spillover" in f.detail
    # a live hold behaves the same; an expired one does not
    d9.execute("UPDATE appointments SET appointment_status='CANCELLED' WHERE appointment_id='APT-T'")
    assert reason(d9, "SHP1012", "S2", eta=dt("08:00")) is None
    add_hold(d9, "HS", "S1", "SHP1009", expires="10:20")
    assert reason(d9, "SHP1012", "S2", eta=dt("08:00")) == sc.SLOT_TAKEN
    assert reason(d9, "SHP1012", "S2", eta=dt("08:00"), now=dt("10:25")) is None


def test_facility_closing_after_midnight(d9):
    add_slot(d9, "S1", "DOCK-JAI-D9", "21:00", "22:00")
    d9.execute("UPDATE facilities SET open_time='06:00', close_time='02:00' WHERE facility_id='FAC-JAI-01'")
    assert reason(d9, "SHP1012", "S1", eta=dt("08:00")) is None  # unload ends 21:45, close is 02:00 the next day


# ---- time zones, read-only ------------------------------------------------------------------------------------
def test_utc_now_gives_the_same_answer_and_naive_overrides_are_rejected(conn):
    slot, _ = free_standard_slot(conn)
    add_hold(conn, "H9", slot, "SHP1013", expires="10:20")
    utc_now = NOW.astimezone(timezone.utc)
    assert reason(conn, "SHP1012", slot, eta=dt("11:00"), now=utc_now) == sc.SLOT_TAKEN
    assert reason(conn, "SHP1012", slot, eta=dt("11:00"), now=dt("10:25").astimezone(timezone.utc)) is None
    with pytest.raises(ValueError):
        sc.check_feasibility(conn, "SHP1012", slot, NOW, eta=datetime(2026, 8, 4, 11, 0))
    with pytest.raises(ValueError):
        sc.check_feasibility(conn, "SHP1012", slot, NOW, latest_finish=datetime(2026, 8, 4, 20, 0))


def test_feasibility_and_options_are_read_only(conn):
    before = conn.total_changes
    sc.list_options(conn, "SHP1006", NOW, limit=50)
    sc.list_options(conn, "SHP1015", NOW, limit=50)
    assert conn.total_changes == before
