"""Hold / confirm / expire behaviour on the real seed data (fake world, zero paid API calls)."""
from datetime import timedelta

import capacity as cap
import scheduler as sc
from conftest import NOW, at, driver_of, free_slot

A, B = "SHP1012", "SHP1013"   # two standard Jaipur loads (45 and 60 min) with different drivers


def hold(c, ship, slot, key, now=NOW, **kw):
    return cap.hold_slot(c, driver_of(c, ship), ship, slot, now, key, **kw)


def rows(c, sql, *p):
    return c.execute(sql, p).fetchall()


def test_hold_ok_then_idempotent_replay_returns_same_hold(conn):
    slot = free_slot(conn)
    r1 = hold(conn, A, slot, "k1")
    r2 = hold(conn, A, slot, "k1", now=NOW + timedelta(seconds=30))
    assert r1.ok and r1.status == "HELD" and not r1.replayed
    assert r2.ok and r2.replayed and r2.hold_id == r1.hold_id
    assert r1.expires_at == NOW + cap.hold_ttl()
    assert len(rows(conn, "SELECT 1 FROM slot_holds")) == 1


def test_same_key_for_a_different_request_is_rejected(conn):
    s1 = free_slot(conn)
    s2 = free_slot(conn, after="2026-08-04T16:00")
    assert hold(conn, A, s1, "k1").ok
    r = hold(conn, A, s2, "k1")
    assert not r.ok and r.reason == cap.IDEMPOTENCY_KEY_REUSED


def test_driver_cannot_hold_another_drivers_shipment_and_unknown_looks_the_same(conn):
    slot = free_slot(conn)
    foreign = cap.hold_slot(conn, driver_of(conn, B), A, slot, NOW, "k1")          # B's driver, A's shipment
    unknown = cap.hold_slot(conn, driver_of(conn, B), "SHP9999", slot, NOW, "k2")
    assert (foreign.ok, foreign.reason, foreign.detail) == (unknown.ok, unknown.reason, unknown.detail) == (False, cap.NOT_FOUND, "unknown shipment")
    assert rows(conn, "SELECT 1 FROM slot_holds") == []


def test_expired_hold_frees_the_slot(conn):
    slot = free_slot(conn)
    assert hold(conn, A, slot, "k1").ok
    assert hold(conn, B, slot, "k2", now=NOW + timedelta(minutes=2)).reason == sc.SLOT_TAKEN
    late = NOW + cap.hold_ttl()                              # exactly at expiry the slot is free again
    r = hold(conn, B, slot, "k3", now=late)
    assert r.ok
    assert rows(conn, "SELECT hold_status FROM slot_holds WHERE idempotency_key='k1'")[0][0] == "EXPIRED"


def test_replaying_an_expired_hold_key_is_hold_expired_and_gives_alternatives(conn):
    slot = free_slot(conn)
    hold(conn, A, slot, "k1")
    r = hold(conn, A, slot, "k1", now=NOW + cap.hold_ttl() + timedelta(minutes=1))
    assert not r.ok and r.reason == cap.HOLD_EXPIRED and r.alternatives


def test_confirm_after_expiry_fails_with_fresh_alternatives(conn):
    slot = free_slot(conn)
    h = hold(conn, A, slot, "k1")
    r = cap.confirm_hold(conn, driver_of(conn, A), h.hold_id, NOW + cap.hold_ttl() + timedelta(minutes=1))
    assert not r.ok and r.reason == cap.HOLD_EXPIRED and len(r.alternatives) > 0
    assert rows(conn, "SELECT 1 FROM appointments WHERE appointment_id LIKE 'APT-HLD-%'") == []


def test_confirm_creates_pending_appointment_and_replay_is_idempotent(conn):
    slot = free_slot(conn)
    h = hold(conn, A, slot, "k1")
    r1 = cap.confirm_hold(conn, driver_of(conn, A), h.hold_id, NOW + timedelta(minutes=1))
    r2 = cap.confirm_hold(conn, driver_of(conn, A), h.hold_id, NOW + timedelta(minutes=2))
    assert r1.ok and r1.status == "CONFIRMED_PENDING" and r2.ok and r2.replayed and r2.appointment_id == r1.appointment_id
    assert len(rows(conn, "SELECT 1 FROM appointments WHERE appointment_id=?", r1.appointment_id)) == 1
    a = rows(conn, "SELECT appointment_status, is_current, booking_source FROM appointments WHERE appointment_id=?", r1.appointment_id)[0]
    assert tuple(a) == ("PENDING_CONFIRMATION", 1, "DRIVER_CHAT")  # SHP1012 had no current appointment


def test_stale_option_dock_breaks_between_hold_and_confirm(conn):
    slot = free_slot(conn)
    h = hold(conn, A, slot, "k1")
    dock = rows(conn, "SELECT dock_id, slot_start_ts, slot_end_ts FROM appointment_slots WHERE slot_id=?", slot)[0]
    conn.execute("INSERT INTO dock_status_events(dock_event_id,dock_id,event_type,event_start_ts,event_end_ts,reason,created_at) "
                 "VALUES ('E-T',?,'BREAKDOWN',?,?,'test',?)", (dock[0], dock[1], dock[2], NOW.isoformat()))
    r = cap.confirm_hold(conn, driver_of(conn, A), h.hold_id, NOW + timedelta(minutes=1))
    assert not r.ok and r.reason == sc.DOCK_EVENT and "option changed" in r.detail
    assert all(slot not in o.slot_ids for o in r.alternatives)
    assert rows(conn, "SELECT hold_status FROM slot_holds WHERE hold_id=?", h.hold_id)[0][0] == "RELEASED"


def test_a_new_hold_replaces_the_previous_one_and_frees_its_slot(conn):
    s1, s2 = free_slot(conn), free_slot(conn, after="2026-08-04T16:00")
    h1 = hold(conn, A, s1, "k1")
    h2 = hold(conn, A, s2, "k2")
    assert h1.ok and h2.ok
    assert rows(conn, "SELECT hold_status FROM slot_holds WHERE hold_id=?", h1.hold_id)[0][0] == "RELEASED"
    assert hold(conn, B, s1, "k3").ok  # the freed slot is available to someone else


def test_reschedule_swap_leaves_exactly_one_current_appointment(conn):
    ship = "SHP1004"  # has APT1004 CONFIRMED on SLOT-JAI-016 (09:00) but cannot make it
    drv = driver_of(conn, ship)
    first = sc.list_options(conn, ship, NOW, limit=1).options[0]
    h = cap.hold_slot(conn, drv, ship, first.slot_ids[0], NOW, "k1")
    c = cap.confirm_hold(conn, drv, h.hold_id, at("10:16"))
    assert h.ok and c.ok
    cur = rows(conn, "SELECT appointment_id FROM appointments WHERE shipment_id=? AND is_current=1 AND appointment_status IN "
                     "('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')", ship)
    assert [r[0] for r in cur] == ["APT1004"]   # still the old one until the warehouse confirms
    w = cap.warehouse_confirm(conn, c.appointment_id, at("10:20"), ref="WH-1")
    assert w.ok and w.status == "CONFIRMED"
    cur = rows(conn, "SELECT appointment_id FROM appointments WHERE shipment_id=? AND is_current=1 AND appointment_status IN "
                     "('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')", ship)
    assert [r[0] for r in cur] == [c.appointment_id]
    old = rows(conn, "SELECT appointment_status, is_current, cancellation_reason FROM appointments WHERE appointment_id='APT1004'")[0]
    assert tuple(old) == ("CANCELLED", 0, "RESCHEDULED")
    assert rows(conn, "SELECT replaced_appointment_id FROM appointments WHERE appointment_id=?", c.appointment_id)[0][0] == "APT1004"
    assert cap.warehouse_confirm(conn, c.appointment_id, at("10:21")).replayed  # idempotent


def test_pending_expires_old_appointment_is_untouched_and_slot_is_freed(conn):
    ship = "SHP1004"
    drv = driver_of(conn, ship)
    first = sc.list_options(conn, ship, NOW, limit=1).options[0]
    h = cap.hold_slot(conn, drv, ship, first.slot_ids[0], NOW, "k1")
    c = cap.confirm_hold(conn, drv, h.hold_id, NOW)
    gone = cap.expire_pending(conn, NOW + cap.PENDING_TTL)
    assert gone == [(c.appointment_id, ship)]
    st = rows(conn, "SELECT appointment_status, cancellation_reason FROM appointments WHERE appointment_id=?", c.appointment_id)[0]
    assert tuple(st) == ("CANCELLED", "PENDING_EXPIRED")
    assert rows(conn, "SELECT appointment_status, is_current FROM appointments WHERE appointment_id='APT1004'")[0][:] == ("CONFIRMED", 1)
    # the seeded pending rows (client data) are not touched by expiry
    assert {r[0] for r in rows(conn, "SELECT appointment_status FROM appointments WHERE appointment_id IN ('APT1013A','APT1014A')")} == {"PENDING_CONFIRMATION"}
    # the slot has no active appointment left, so it is free again
    assert rows(conn, "SELECT count(*) FROM appointments WHERE slot_id=? AND appointment_status IN "
                      "('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')", first.slot_ids[0])[0][0] == 0


def test_warehouse_confirm_after_ttl_and_after_a_dock_failure(conn):
    ship = "SHP1004"
    drv = driver_of(conn, ship)
    first = sc.list_options(conn, ship, NOW, limit=1).options[0]
    c = cap.confirm_hold(conn, drv, cap.hold_slot(conn, drv, ship, first.slot_ids[0], NOW, "k1").hold_id, NOW)
    late = cap.warehouse_confirm(conn, c.appointment_id, NOW + cap.PENDING_TTL)
    assert not late.ok and late.reason == cap.PENDING_EXPIRED
    # a second attempt where the dock fails before the warehouse answers
    second = sc.list_options(conn, ship, at("11:00"), limit=1).options[0]
    c2 = cap.confirm_hold(conn, drv, cap.hold_slot(conn, drv, ship, second.slot_ids[0], at("11:00"), "k2").hold_id, at("11:00"))
    d = rows(conn, "SELECT dock_id, slot_start_ts, slot_end_ts FROM appointment_slots WHERE slot_id=?", second.slot_ids[0])[0]
    conn.execute("INSERT INTO dock_status_events(dock_event_id,dock_id,event_type,event_start_ts,event_end_ts,reason,created_at) "
                 "VALUES ('E-T2',?,'BREAKDOWN',?,?,'test',?)", (d[0], d[1], d[2], NOW.isoformat()))
    w = cap.warehouse_confirm(conn, c2.appointment_id, at("11:05"))
    assert not w.ok and w.reason == sc.DOCK_EVENT
    assert rows(conn, "SELECT appointment_status FROM appointments WHERE appointment_id='APT1004'")[0][0] == "CONFIRMED"


def test_release_is_idempotent_and_a_confirmed_hold_cannot_be_released(conn):
    slot = free_slot(conn)
    h = hold(conn, A, slot, "k1")
    drv = driver_of(conn, A)
    assert cap.release_hold(conn, drv, h.hold_id, NOW).ok and cap.release_hold(conn, drv, h.hold_id, NOW).ok
    h2 = hold(conn, A, slot, "k2")
    cap.confirm_hold(conn, drv, h2.hold_id, NOW)
    assert cap.release_hold(conn, drv, h2.hold_id, NOW).reason == cap.NOT_PENDING
    assert cap.release_hold(conn, driver_of(conn, B), h2.hold_id, NOW).reason == cap.NOT_FOUND


def test_spillover_hold_blocks_the_next_slot(conn):
    long_ship = "SHP1009"  # 75 min: its hold occupies the first slot and 15 min of the next
    opt = sc.list_options(conn, long_ship, NOW, limit=1).options[0]
    assert len(opt.slot_ids) == 2
    assert cap.hold_slot(conn, driver_of(conn, long_ship), long_ship, opt.slot_ids[0], NOW, "k1").ok
    r = hold(conn, A, opt.slot_ids[1], "k2")
    assert not r.ok and r.reason == sc.SLOT_TAKEN and "spillover" in r.detail


def test_truck_already_unloading_cannot_be_rebooked(conn):
    r = cap.hold_slot(conn, driver_of(conn, "SHP1002"), "SHP1002", free_slot(conn), NOW, "k1")
    assert not r.ok and r.reason == cap.IN_PROGRESS_BLOCK


def test_failed_requests_write_nothing(conn):
    before = conn.total_changes
    slot = "SLOT-JAI-031"  # blocked for the D3 breakdown
    r = hold(conn, A, slot, "k1")
    assert r.reason == sc.SLOT_BLOCKED
    assert rows(conn, "SELECT 1 FROM slot_holds") == []
    assert conn.total_changes - before <= 1  # only the (possibly empty) expiry UPDATE counted


# ---- review round 1: blockers reproduced as tests -------------------------------------------------------------
def edge_slot(c):
    """(slot_id, start) of a free standard slot; tests move `now` relative to its start."""
    slot = free_slot(c)
    return slot, sc._dt(c.execute("SELECT slot_start_ts FROM appointment_slots WHERE slot_id=?", (slot,)).fetchone()[0])


def test_confirm_does_not_turn_a_valid_hold_into_too_early_as_the_clock_moves(conn):
    slot, start = edge_slot(conn)
    eta, drv = at("08:00"), driver_of(conn, A)
    t_hold = start - timedelta(minutes=sc.GATE_TO_DOCK_MIN["FAC-JAI-01"])   # truck reaches the dock exactly at slot start
    h = cap.hold_slot(conn, drv, A, slot, t_hold, "k1", eta=eta)
    assert h.ok, (h.reason, h.detail)
    # without timing_now this 2-minute-later re-check would be TOO_EARLY (arrival = now + gate > slot start)
    assert sc.check_feasibility(conn, A, slot, t_hold + timedelta(minutes=2), eta=eta).reason == sc.TOO_EARLY
    c = cap.confirm_hold(conn, drv, h.hold_id, t_hold + timedelta(minutes=2), eta=eta)
    assert c.ok, (c.reason, c.detail)


def test_warehouse_confirmation_ignores_the_truck_arrival_clock(conn):
    slot, start = edge_slot(conn)
    eta, drv = at("08:00"), driver_of(conn, A)
    t_hold = start - timedelta(minutes=sc.GATE_TO_DOCK_MIN["FAC-JAI-01"])
    h = cap.hold_slot(conn, drv, A, slot, t_hold, "k1", eta=eta)
    c = cap.confirm_hold(conn, drv, h.hold_id, t_hold + timedelta(minutes=1), eta=eta)
    late = t_hold + timedelta(minutes=25)                                   # inside the 30 min window, after the slot started
    assert late > start and late < t_hold + cap.PENDING_TTL
    assert sc.check_feasibility(conn, A, slot, late, eta=eta, ignore_appointment_id=c.appointment_id).reason == sc.TOO_EARLY
    w = cap.warehouse_confirm(conn, c.appointment_id, late)
    assert w.ok and w.status == "CONFIRMED", (w.reason, w.detail)


def test_replaying_a_confirmed_hold_reports_the_real_appointment_status(conn):
    slot = free_slot(conn)
    drv = driver_of(conn, A)
    h = cap.hold_slot(conn, drv, A, slot, NOW, "k1")
    c = cap.confirm_hold(conn, drv, h.hold_id, NOW)
    assert cap.confirm_hold(conn, drv, h.hold_id, NOW).status == "CONFIRMED_PENDING"
    cap.expire_pending(conn, NOW + cap.PENDING_TTL)
    r1 = cap.confirm_hold(conn, drv, h.hold_id, NOW + cap.PENDING_TTL)     # confirm replay
    r2 = cap.hold_slot(conn, drv, A, slot, NOW + cap.PENDING_TTL, "k1")     # hold replay
    for r in (r1, r2):
        assert not r.ok and r.reason == "PENDING_EXPIRED" and r.replayed, (r.ok, r.reason)


def test_second_pending_replacement_supersedes_the_first(conn):
    ship = "SHP1004"
    drv = driver_of(conn, ship)
    opts = sc.list_options(conn, ship, NOW, limit=6).options
    s1 = opts[0].slot_ids[0]
    s2 = next(o.slot_ids[0] for o in opts[1:] if o.slot_ids[0] != s1 and (o.dock_id != opts[0].dock_id or o.start != opts[0].start))
    c1 = cap.confirm_hold(conn, drv, cap.hold_slot(conn, drv, ship, s1, NOW, "k1").hold_id, NOW)
    c2 = cap.confirm_hold(conn, drv, cap.hold_slot(conn, drv, ship, s2, NOW, "k2").hold_id, NOW)
    assert c1.ok and c2.ok and c1.appointment_id != c2.appointment_id
    assert rows(conn, "SELECT appointment_status, cancellation_reason FROM appointments WHERE appointment_id=?", c1.appointment_id)[0][:] == ("CANCELLED", "SUPERSEDED")
    w = cap.warehouse_confirm(conn, c2.appointment_id, at("10:20"))
    assert w.ok
    cur = rows(conn, "SELECT appointment_id FROM appointments WHERE shipment_id=? AND is_current=1 AND appointment_status IN "
                     "('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')", ship)
    assert [r[0] for r in cur] == [c2.appointment_id]


def test_foreign_driver_cannot_confirm_or_release_and_looks_like_an_unknown_hold(conn):
    h = hold(conn, A, free_slot(conn), "k1")
    other = driver_of(conn, B)
    for fn in (lambda hid: cap.confirm_hold(conn, other, hid, NOW), lambda hid: cap.release_hold(conn, other, hid, NOW)):
        foreign, unknown = fn(h.hold_id), fn("HLD-doesnotexist")
        assert (foreign.ok, foreign.reason, foreign.detail) == (unknown.ok, unknown.reason, unknown.detail) == (False, cap.NOT_FOUND, "unknown hold")
    assert rows(conn, "SELECT hold_status FROM slot_holds WHERE hold_id=?", h.hold_id)[0][0] == "HELD"  # untouched


def test_same_idempotency_key_from_two_drivers_does_not_collide(conn):
    s1, s2 = free_slot(conn), free_slot(conn, after="2026-08-04T16:00")
    r1, r2 = hold(conn, A, s1, "same"), hold(conn, B, s2, "same")
    assert r1.ok and r2.ok and not r1.replayed and not r2.replayed and r1.hold_id != r2.hold_id


def test_warehouse_confirming_a_stale_seeded_pending_row_is_refused(conn):
    # APT1013A was booked 09:32 in the seed; at 10:15 it is 43 minutes old, past the 30 minute window
    r = cap.warehouse_confirm(conn, "APT1013A", NOW)
    assert not r.ok and r.reason == cap.PENDING_EXPIRED


def test_warehouse_cannot_swap_out_an_appointment_that_is_already_unloading(conn):
    slot = free_slot(conn)
    conn.execute("INSERT INTO appointments(appointment_id,shipment_id,slot_id,appointment_status,booking_source,is_current,"
                 "booked_at,replaced_appointment_id,updated_at) VALUES ('APT-T','SHP1002',?,'PENDING_CONFIRMATION','DRIVER_CHAT',0,?,'APT1002',?)",
                 (slot, NOW.isoformat(), NOW.isoformat()))
    r = cap.warehouse_confirm(conn, "APT-T", NOW + timedelta(minutes=1))
    assert not r.ok and r.reason == cap.IN_PROGRESS_BLOCK and not r.alternatives
    assert rows(conn, "SELECT appointment_status FROM appointments WHERE appointment_id='APT1002'")[0][0] == "IN_PROGRESS"
    assert rows(conn, "SELECT appointment_status FROM appointments WHERE appointment_id='APT-T'")[0][0] == "REJECTED"


def test_failed_hold_alternatives_use_the_drivers_own_eta(conn):
    slot = free_slot(conn)
    hold(conn, B, slot, "kb")                                    # B takes the slot
    late_eta = at("16:30")                                       # A says they will be very late
    r = hold(conn, A, slot, "ka", eta=late_eta)
    assert r.reason == sc.SLOT_TAKEN and r.alternatives
    assert all(o.start >= late_eta + timedelta(minutes=15) for o in r.alternatives)


def two_pending(conn, ship):
    """Confirm two different options for a shipment with NO current appointment (A is current, B replaces A)."""
    drv = driver_of(conn, ship)
    opts = sc.list_options(conn, ship, NOW, limit=6).options
    s1, s2 = opts[0].slot_ids[0], next(o.slot_ids[0] for o in opts[1:] if o.slot_ids[0] != opts[0].slot_ids[0])
    a = cap.confirm_hold(conn, drv, cap.hold_slot(conn, drv, ship, s1, NOW, "kA").hold_id, NOW)
    b = cap.confirm_hold(conn, drv, cap.hold_slot(conn, drv, ship, s2, NOW, "kB").hold_id, NOW)
    return a.appointment_id, b.appointment_id


def current_ids(conn, ship):
    return [r[0] for r in rows(conn, "SELECT appointment_id FROM appointments WHERE shipment_id=? AND is_current=1 AND appointment_status IN "
                                     "('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')", ship)]


def test_no_old_appointment_chain_warehouse_confirms_b_then_a(conn):
    a, b = two_pending(conn, "SHP1012")
    assert rows(conn, "SELECT is_current, replaced_appointment_id FROM appointments WHERE appointment_id=?", b)[0][:] == (0, a)
    assert cap.warehouse_confirm(conn, b, at("10:20")).ok and current_ids(conn, "SHP1012") == [b]
    assert cap.warehouse_confirm(conn, a, at("10:21")).reason == cap.NOT_PENDING   # A was swapped out


def test_no_old_appointment_chain_warehouse_confirms_a_then_b(conn):
    a, b = two_pending(conn, "SHP1012")
    assert cap.warehouse_confirm(conn, a, at("10:20")).ok and current_ids(conn, "SHP1012") == [a]
    assert cap.warehouse_confirm(conn, b, at("10:21")).ok
    assert current_ids(conn, "SHP1012") == [b]
    assert rows(conn, "SELECT appointment_status, cancellation_reason FROM appointments WHERE appointment_id=?", a)[0][:] == ("CANCELLED", "RESCHEDULED")


def test_old_appointment_finished_while_new_one_was_pending_does_not_block_the_swap(conn):
    ship = "SHP1004"
    drv = driver_of(conn, ship)
    first = sc.list_options(conn, ship, NOW, limit=1).options[0]
    c = cap.confirm_hold(conn, drv, cap.hold_slot(conn, drv, ship, first.slot_ids[0], NOW, "k1").hold_id, NOW)
    conn.execute("UPDATE appointments SET appointment_status='COMPLETED' WHERE appointment_id='APT1004'")  # still is_current=1
    w = cap.warehouse_confirm(conn, c.appointment_id, at("10:20"))
    assert w.ok, (w.reason, w.detail)
    assert current_ids(conn, ship) == [c.appointment_id]


def test_warehouse_cannot_confirm_a_slot_that_is_already_over(conn):
    conn.execute("INSERT INTO docks(dock_id,facility_id,dock_code,dock_type,supports_refrigerated,max_vehicle_weight_kg,dock_status) "
                 "VALUES ('DOCK-JAI-D9','FAC-JAI-01','D9','STANDARD',0,25000,'ACTIVE')")
    conn.execute("INSERT INTO appointment_slots(slot_id,facility_id,dock_id,slot_start_ts,slot_end_ts,slot_status,created_at) "
                 "VALUES ('S-SHORT','FAC-JAI-01','DOCK-JAI-D9',?,?,'OPEN',?)", (at("20:00").isoformat(), at("20:08").isoformat(), NOW.isoformat()))
    conn.execute("UPDATE shipments SET expected_unload_min=5 WHERE shipment_id=?", (A,))
    drv, eta = driver_of(conn, A), at("08:00")
    h = cap.hold_slot(conn, drv, A, "S-SHORT", at("19:40"), "k1", eta=eta)
    c = cap.confirm_hold(conn, drv, h.hold_id, at("19:41"), eta=eta)
    assert h.ok and c.ok
    r = cap.warehouse_confirm(conn, c.appointment_id, at("20:10"))   # 29 min after booking (inside the 30 min TTL) but the 8 min slot ended at 20:08
    assert not r.ok and r.reason == cap.SLOT_PASSED


def test_non_unique_integrity_errors_are_not_reported_as_lost_races(conn):
    import sqlite3
    import pytest
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            conn.execute("INSERT INTO slot_holds(hold_id,slot_id,shipment_id,driver_id,hold_status,idempotency_key,created_at,"
                         "hold_expires_at,updated_at) VALUES ('X','NO-SLOT','SHP1012','DRV012','HELD','k',?,?,?)",
                         (NOW.isoformat(), (NOW + timedelta(minutes=5)).isoformat(), NOW.isoformat()))
        except sqlite3.IntegrityError as e:
            raise cap._unique_violation(e)   # a foreign-key failure must re-raise, not become SLOT_TAKEN
