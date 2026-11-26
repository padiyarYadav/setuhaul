"""Class guidance item 7: the deterministic priority score and the 5-minute contention window. The database transaction stays the only arbiter. Zero paid calls."""
from datetime import timedelta

import pytest

import capacity as cap
import chat_store
import config
import priority
import scheduler as sc
import solver
import tools
from conftest import NOW, driver_of

import test_priority as tp


def test_the_score_is_the_sum_of_its_four_documented_parts(conn):
    s = solver.score(conn, "SHP1012", NOW)
    assert s.total == s.urgency + s.cargo + s.lost + s.vehicle_next and s.urgency == 100 and (s.cargo, s.lost) == (0, 0)
    assert solver.URGENCY == {"CRITICAL": 300, "HIGH": 200, "NORMAL": 100, "LOW": 0}


def test_the_score_is_deterministic(conn):
    a = [solver.score(conn, s, NOW) for s in ("SHP1005", "SHP1006", "SHP1010", "SHP1012")]
    assert a == [solver.score(conn, s, NOW) for s in ("SHP1005", "SHP1006", "SHP1010", "SHP1012")]


def test_cargo_adds_for_a_perishable_load_and_floors_it_at_high(conn):
    conn.execute("UPDATE shipments SET temperature_control_required=1, priority_code='LOW' WHERE shipment_id='SHP1012'")
    s = solver.score(conn, "SHP1012", NOW)
    assert (s.urgency, s.cargo) == (200, 15)


def test_a_vehicle_with_another_shipment_still_to_depart_adds_the_next_shipment_bonus(conn):
    me = conn.execute("SELECT vehicle_id, planned_departure_ts FROM shipments WHERE shipment_id='SHP1012'").fetchone()
    assert solver.score(conn, "SHP1012", NOW).vehicle_next == 0
    conn.execute("INSERT INTO shipments SELECT 'SHP-NEXT', 'ORD-NEXT', carrier_id, driver_id, vehicle_id, origin_name, origin_city, destination_facility_id, customer_name, product_category, "
                 "load_weight_kg, pallet_count, required_dock_type, temperature_control_required, priority_code, ?, NULL, original_eta_ts, latest_eta_ts, expected_unload_min, 'ASSIGNED', created_at, updated_at "
                 "FROM shipments WHERE shipment_id='SHP1012'", ((sc._dt(me["planned_departure_ts"]) + timedelta(hours=6)).isoformat(),))
    assert solver.score(conn, "SHP1012", NOW).vehicle_next == solver.VEHICLE_NEXT == 10
    conn.execute("UPDATE shipments SET current_status='COMPLETED' WHERE shipment_id='SHP-NEXT'")        # a finished next shipment adds nothing
    assert solver.score(conn, "SHP1012", NOW).vehicle_next == 0


def test_an_unknown_shipment_is_an_error_not_a_zero(conn):
    with pytest.raises(ValueError):
        solver.score(conn, "SHP-NOPE", NOW)


# ---- the 5-minute window: contention only --------------------------------------------------------------------------------------------------
def test_the_default_batch_window_is_five_minutes_and_is_config(monkeypatch):
    assert priority.window() == timedelta(minutes=5)
    monkeypatch.setenv("SETUHAUL_BATCH_WINDOW_MIN", "9")
    assert priority.window() == timedelta(minutes=9)
    monkeypatch.setenv("SETUHAUL_BATCH_WINDOW_MIN", "0")
    with pytest.raises(RuntimeError):
        config.check_startup()


def test_a_truck_that_stopped_writing_more_than_five_minutes_ago_is_not_contending(conn):
    tp.waiting(conn, "SHP1006")                                                  # writes at NOW
    assert [c["shipment_id"] for c in priority.waiting_competitors(conn, "SHP1012", NOW + timedelta(minutes=4))] == ["SHP1006"]
    assert priority.waiting_competitors(conn, "SHP1012", NOW + timedelta(minutes=6)) == []        # outside the window: first come, first served again


def test_only_the_contended_slot_is_left_out_not_the_whole_list(conn):
    tp.waiting(conn, "SHP1006")                                                  # HIGH, the higher score
    top6 = tp.top_slot(conn, "SHP1006")
    r = tools.call_tool(tp.waiting(conn, "SHP1012"), "list_options", {"shipment_id": "SHP1012"})
    shown = [(o["dock"], o["start"]) for o in r["options"]]
    assert (top6.dock_code, top6.start.isoformat()) not in shown and len(shown) >= 2            # only that one slot is out; the rest of the list stands


def test_equal_scores_are_first_come_first_served_and_the_database_decides(conn):
    for s in ("SHP1012", "SHP1013"):
        conn.execute("UPDATE shipments SET priority_code='NORMAL', temperature_control_required=0 WHERE shipment_id=?", (s,))
    conn.execute("UPDATE appointments SET appointment_status='CANCELLED', is_current=0 WHERE shipment_id='SHP1013'")     # no broken appointment: equal scores
    ca, cb = tp.waiting(conn, "SHP1012"), tp.waiting(conn, "SHP1013")
    assert solver.score(conn, "SHP1012", NOW).total == solver.score(conn, "SHP1013", NOW).total
    la = tools.call_tool(ca, "list_options", {"shipment_id": "SHP1012"})
    lb = tools.call_tool(cb, "list_options", {"shipment_id": "SHP1013"})
    assert "must_tell_driver" not in la and "must_tell_driver" not in lb                          # equal rank: nobody is held back
    ha = tools.call_tool(ca, "hold_option", {"shipment_id": "SHP1012", "option_number": 1})
    hb = tools.call_tool(cb, "hold_option", {"shipment_id": "SHP1013", "option_number": 1})
    assert ha["ok"] and (hb["ok"] != (la["options"][0] == lb["options"][0]))                      # same slot: exactly one wins, decided by the transaction


def test_a_score_never_takes_a_hold_away(conn):
    c = tp.waiting(conn, "SHP1012")
    tools.call_tool(c, "list_options", {"shipment_id": "SHP1012"})
    assert tools.call_tool(c, "hold_option", {"shipment_id": "SHP1012", "option_number": 1})["ok"]
    tp.waiting(conn, "SHP1009")                                                    # a CRITICAL truck starts waiting afterwards
    assert conn.execute("SELECT count(*) FROM slot_holds WHERE shipment_id='SHP1012' AND hold_status='HELD'").fetchone()[0] == 1


def test_the_default_window_resets_the_stretch_at_a_gap_over_five_minutes_and_keeps_it_at_five(conn):
    tp.waiting(conn, "SHP1006")                                                                       # writes at NOW
    tp.says_at(conn, "SHP1006", NOW + timedelta(minutes=5))                                           # a gap of exactly 5 minutes: same stretch
    tp.says_at(conn, "SHP1006", NOW + timedelta(minutes=10))
    assert priority.active_stretch_start(conn, "DRV006", NOW + timedelta(minutes=10)) == NOW
    tp.says_at(conn, "SHP1006", NOW + timedelta(minutes=16))                                          # a gap of 6 minutes: a NEW stretch starts
    assert priority.active_stretch_start(conn, "DRV006", NOW + timedelta(minutes=16)) == NOW + timedelta(minutes=16)
