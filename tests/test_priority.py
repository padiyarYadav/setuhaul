"""Priority policy: offer-time ordering only. The database transaction stays the only arbiter. Zero paid calls."""
import dataclasses
from datetime import timedelta

import pytest

import capacity as cap
import chat_store
import priority
import solver
import scheduler as sc
import tools
from conftest import NOW, driver_of

WAIT = timedelta(minutes=0)


def ctx_for(conn, ship, now=NOW, turn="MSG-P1"):
    drv = driver_of(conn, ship)
    return tools.ToolContext(conn=conn, driver_id=drv, now=now, thread_id=chat_store.open_thread(conn, drv, now), message_id=turn)


def call(ctx, name, **args):
    return tools.call_tool(ctx, name, args)


def driver_says(conn, ship, now=NOW):
    """The driver wrote just now (priority only protects trucks whose driver is actively waiting)."""
    drv = driver_of(conn, ship)
    chat_store.add_message(conn, chat_store.open_thread(conn, drv, now), "DRIVER", "late", now, sender_ref=drv)


def waiting(conn, ship, delay=60, now=NOW):
    """Make `ship` an active waiting truck: a recorded delay, an open exception and a message just now."""
    c = ctx_for(conn, ship, now)
    assert call(c, "declare_eta", shipment_id=ship, delay_minutes=delay, latest_finish="21:00")["recorded"]
    driver_says(conn, ship, now)
    return c


def top_slot(conn, ship):
    lf = sc._dt(conn.execute("SELECT latest_acceptable_ts FROM driver_exceptions WHERE shipment_id=? AND exception_status NOT IN "
                             "('RESOLVED','CANCELLED','DUPLICATE','ESCALATED') ORDER BY rowid DESC LIMIT 1", (ship,)).fetchone()[0])
    return sc.list_options(conn, ship, NOW, latest_finish=lf, limit=1).options[0]


def times(options):
    return [(o["dock"], o["start"]) for o in options]


# ---- rank -------------------------------------------------------------------------------------------------------------------
def test_rank_orders_critical_high_perishable_normal_low_and_a_lost_appointment(conn):
    sc_ = lambda s: solver.score(conn, s, NOW)
    totals = [sc_(x).total for x in ("SHP1009", "SHP1006", "SHP1012", "SHP1003")]
    assert totals == sorted(totals, reverse=True) and len(set(totals)) == 4                               # CRITICAL > HIGH > NORMAL > LOW
    assert (sc_("SHP1012").urgency, sc_("SHP1012").lost) == (100, 0)                                      # a healthy appointment is not 'lost'
    assert (sc_("SHP1006").urgency, sc_("SHP1006").lost) == (200, 20)                                     # seed fact (audit issue 3): its ETA is after its slot ends
    conn.execute("UPDATE shipments SET temperature_control_required=1 WHERE shipment_id='SHP1003'")     # a LOW load that is perishable counts as HIGH, plus the cargo bonus
    assert (sc_("SHP1003").urgency, sc_("SHP1003").cargo) == (200, 15) and sc_("SHP1010").urgency == 200
    assert sc_("SHP1005").lost == 20 and sc_("SHP1005").urgency == 200                                    # HIGH, and its confirmed slot is on a broken dock: 'lost'
    assert priority.rank(conn, "SHP1005", NOW) > priority.rank(conn, "SHP1012", NOW)
    assert "urgency" in sc_("SHP1005").explain()
    conn.execute("UPDATE appointments SET appointment_status='CANCELLED', is_current=0 WHERE shipment_id='SHP1006' AND appointment_status IN ('CONFIRMED','PENDING_CONFIRMATION')")
    assert sc_("SHP1005").total - sc_("SHP1006").total == 10                                              # equal HIGH: SHP1005 lost its slot (+20), SHP1006 has a next shipment (+10)
    conn.execute("UPDATE shipments SET current_status='COMPLETED' WHERE vehicle_id=(SELECT vehicle_id FROM shipments WHERE shipment_id='SHP1006') AND shipment_id<>'SHP1006'")
    assert sc_("SHP1005").total - sc_("SHP1006").total == solver.LOST_APPOINTMENT == 20                  # a lost appointment is worth exactly 20 on top of an equal priority

def test_only_actively_waiting_trucks_at_the_same_facility_protect_a_slot(conn):
    me = "SHP1012"
    assert priority.waiting_competitors(conn, me, NOW) == []                                          # at the snapshot no seeded truck is actively waiting
    waiting(conn, "SHP1006")
    assert [c["shipment_id"] for c in priority.waiting_competitors(conn, me, NOW)] == ["SHP1006"]
    assert priority.waiting_competitors(conn, "SHP1006", NOW) == []                                   # a truck never competes with itself or its own driver
    assert priority.waiting_competitors(conn, me, NOW + timedelta(minutes=16)) == []                  # silent for 15 minutes: no longer waiting
    waiting(conn, "SHP1021")                                                                            # same driver as SHP1006, other facility (Gurugram)
    assert "SHP1021" not in [c["shipment_id"] for c in priority.waiting_competitors(conn, me, NOW)]


def test_a_truck_with_a_hold_or_a_request_is_no_longer_waiting(conn):
    c = waiting(conn, "SHP1006")
    call(c, "list_options", shipment_id="SHP1006")
    assert priority.waiting_competitors(conn, "SHP1012", NOW)                                          # waiting, options shown
    call(c, "hold_option", shipment_id="SHP1006", option_number=1)
    assert priority.waiting_competitors(conn, "SHP1012", NOW) == []                                   # it holds a slot now: nothing left to protect
    conn.execute("UPDATE slot_holds SET hold_status='RELEASED'")
    conn.execute("INSERT INTO appointments(appointment_id,shipment_id,slot_id,appointment_status,booking_source,is_current,booked_at,updated_at) "
                 "VALUES ('APT-T','SHP1006','SLOT-JAI-001','PENDING_CONFIRMATION','DRIVER_CHAT',0,?,?)", (NOW.isoformat(), NOW.isoformat()))
    assert priority.waiting_competitors(conn, "SHP1012", NOW) == []                                   # a request with the warehouse: not waiting either


# ---- the policy --------------------------------------------------------------------------------------------------------------
def test_a_lower_ranked_truck_is_not_offered_the_slot_a_higher_ranked_truck_is_waiting_for(conn):
    high = waiting(conn, "SHP1006")                                                                     # HIGH, waiting
    wanted = top_slot(conn, "SHP1006")
    normal = waiting(conn, "SHP1012")                                                                   # NORMAL
    r = call(normal, "list_options", shipment_id="SHP1012")
    assert (wanted.dock_code, wanted.start.isoformat()) not in times(r["options"])                     # the HIGH truck's slot is left out for the NORMAL one
    assert r["options"] and r["must_tell_driver"] == ["The earliest slot is being offered first to a higher-priority delivery, so these are the next best options."]
    mine_unfiltered = sc.list_options(conn, "SHP1012", NOW, latest_finish=sc._dt("2026-08-04T21:00:00+05:30"), limit=3).options
    assert (wanted.dock_code, wanted.start.isoformat()) in [(o.dock_code, o.start.isoformat()) for o in mine_unfiltered]   # it WAS feasible: held back, not infeasible
    rs = call(high, "list_options", shipment_id="SHP1006")
    assert (wanted.dock_code, wanted.start.isoformat()) in times(rs["options"]) and "must_tell_driver" not in rs     # the higher-ranked truck is offered it first


def test_equal_rank_trucks_are_not_reordered_first_come_first_served(conn):
    a, b = waiting(conn, "SHP1012"), waiting(conn, "SHP1013")                                           # both NORMAL
    ra, rb = call(a, "list_options", shipment_id="SHP1012"), call(b, "list_options", shipment_id="SHP1013")
    assert "must_tell_driver" not in ra and "must_tell_driver" not in rb
    shared = set(times(ra["options"])) & set(times(rb["options"]))
    assert shared                                                                                         # they still compete: the database decides
    first = next(o for o in ra["options"] if (o["dock"], o["start"]) in shared)
    win = call(a, "hold_option", shipment_id="SHP1012", option_number=first["number"])
    lose = call(b, "hold_option", shipment_id="SHP1013", option_number=next(o["number"] for o in rb["options"] if (o["dock"], o["start"]) == (first["dock"], first["start"])))
    assert win["ok"] and not lose["ok"] and lose["reason"] == sc.SLOT_TAKEN


def test_the_policy_never_reserves_anything_the_database_still_decides(conn):
    waiting(conn, "SHP1006")
    wanted = top_slot(conn, "SHP1006")
    low = ctx_for(conn, "SHP1012")
    call(low, "declare_eta", shipment_id="SHP1012", delay_minutes=60, latest_finish="21:00")
    # a lower-ranked driver is never SHOWN the protected slot, but nothing is held or blocked: the capacity layer would still grant it
    assert call(low, "list_options", shipment_id="SHP1012")["options"]
    r = cap.hold_slot(conn, driver_of(conn, "SHP1012"), "SHP1012", wanted.slot_ids[0], NOW, "k-direct", latest_finish=sc._dt("2026-08-04T21:00:00+05:30"))
    assert r.ok                                                                                           # no reservation exists; the transaction is the arbiter
    assert conn.execute("SELECT count(*) FROM slot_holds WHERE hold_status='HELD'").fetchone()[0] == 1


def test_the_policy_never_starves_a_driver_when_nothing_else_is_left(conn, monkeypatch):
    waiting(conn, "SHP1006")
    every = frozenset(s for o in sc.list_options(conn, "SHP1012", NOW, latest_finish=sc._dt("2026-08-04T21:00:00+05:30"), limit=200).options for s in o.slot_ids)
    monkeypatch.setattr(priority, "protected_slots", lambda *a, **k: (every, 1))                          # every feasible slot is 'protected'
    c = waiting(conn, "SHP1012")
    r = call(c, "list_options", shipment_id="SHP1012")
    assert r["options"] and "escalated" not in r and "must_tell_driver" not in r                         # shown after all; no false 'no slot' hand-off
    assert conn.execute("SELECT count(*) FROM driver_exceptions WHERE exception_status='ESCALATED' AND driver_id='DRV012'").fetchone()[0] == 0


def test_the_protection_lapses_after_the_window(conn):
    waiting(conn, "SHP1006")
    wanted = top_slot(conn, "SHP1006")
    later = NOW + timedelta(minutes=20)                                                                  # DRV006 has been silent for 20 minutes
    c = tools.ToolContext(conn=conn, driver_id="DRV012", now=later, thread_id=chat_store.open_thread(conn, "DRV012", later), message_id="M")
    call(c, "declare_eta", shipment_id="SHP1012", delay_minutes=60, latest_finish="21:00")
    r = call(c, "list_options", shipment_id="SHP1012")
    assert "must_tell_driver" not in r
    assert priority.waiting_competitors(conn, "SHP1012", later) == []
    unfiltered = sc.list_options(conn, "SHP1012", later, latest_finish=sc._dt("2026-08-04T21:00:00+05:30"), limit=3).options
    assert times(r["options"]) == [(o.dock_code, o.start.isoformat()) for o in unfiltered]                # nothing is held back any more
    assert (wanted.dock_code, wanted.start.isoformat()) in [(o.dock_code, o.start.isoformat()) for o in sc.list_options(
        conn, "SHP1012", later, latest_finish=sc._dt("2026-08-04T21:00:00+05:30"), limit=50).options]       # and the formerly protected slot is simply a feasible slot again


def test_a_higher_ranked_truck_with_a_broken_appointment_outranks_an_equal_priority_one(conn):
    # SHP1005 and SHP1006 are both HIGH. Give SHP1006 no appointment so that only SHP1005 has lost its booking (broken dock): it has first call.
    # Align their ETAs (both 11:20) so they want the same slot.
    conn.execute("UPDATE appointments SET appointment_status='CANCELLED', is_current=0 WHERE shipment_id='SHP1006' AND appointment_status IN ('CONFIRMED','PENDING_CONFIRMATION')")
    c5 = waiting(conn, "SHP1005", delay=135)
    r6 = call(waiting(conn, "SHP1006", delay=60), "list_options", shipment_id="SHP1006")
    top5 = top_slot(conn, "SHP1005")
    assert priority.rank(conn, "SHP1005", NOW) > priority.rank(conn, "SHP1006", NOW)
    assert (top5.dock_code, top5.start.isoformat()) not in times(r6["options"])                          # SHP1006 is not shown the slot SHP1005 is waiting for
    assert r6["options"] and "higher-priority" in r6["must_tell_driver"][0]
    r5 = call(c5, "list_options", shipment_id="SHP1005")                                                 # and SHP1005 is not held back by SHP1006
    assert "must_tell_driver" not in r5 or not any("higher-priority" in t for t in r5.get("must_tell_driver", []))


def test_a_perishable_load_is_protected_like_a_high_priority_one(conn):
    conn.execute("UPDATE shipments SET priority_code='NORMAL' WHERE shipment_id='SHP1010'")             # a NORMAL reefer: still counts as HIGH (perishable)
    assert solver.score(conn, "SHP1010", NOW).urgency == 200 and priority.rank(conn, "SHP1010", NOW) > priority.rank(conn, "SHP1012", NOW)


def test_the_priority_counts_appear_in_the_rejection_reasons(conn):
    waiting(conn, "SHP1006")
    res = sc.list_options(conn, "SHP1012", NOW, latest_finish=sc._dt("2026-08-04T21:00:00+05:30"), limit=3,
                          exclude_slots=frozenset(top_slot(conn, "SHP1006").slot_ids))
    assert res.rejected.get(sc.RESERVED_FOR_HIGHER_PRIORITY) == 1 and len(res.options) == 3


# ---- review round: abuse, exceptions, failures ---------------------------------------------------------------------------------
def says_at(conn, ship, when):
    drv = driver_of(conn, ship)
    chat_store.add_message(conn, chat_store.open_thread(conn, drv, NOW), "DRIVER", "thanks", when, sender_ref=drv)


def test_a_truck_that_only_chats_cannot_keep_a_slot_hidden_for_more_than_30_minutes(conn, monkeypatch):
    monkeypatch.setenv("SETUHAUL_BATCH_WINDOW_MIN", "15")                                             # this test is about the 30-minute cap: messages every 10 minutes need a 15-minute window
    waiting(conn, "SHP1006")                                                                             # first message at NOW
    for m in (10, 20, 30):
        says_at(conn, "SHP1006", NOW + timedelta(minutes=m))                                             # then a 'thanks' every 10 minutes
    assert [c["shipment_id"] for c in priority.waiting_competitors(conn, "SHP1012", NOW + timedelta(minutes=29))] == ["SHP1006"]
    assert priority.waiting_competitors(conn, "SHP1012", NOW + timedelta(minutes=31)) == []              # one stretch protects for at most 30 minutes
    says_at(conn, "SHP1006", NOW + timedelta(minutes=70))                                                # after a long pause a NEW stretch starts
    assert [c["shipment_id"] for c in priority.waiting_competitors(conn, "SHP1012", NOW + timedelta(minutes=71))] == ["SHP1006"]


def test_future_timestamps_never_make_a_truck_waiting(conn):
    waiting(conn, "SHP1006", now=NOW + timedelta(minutes=10))                                            # its only message is 10 minutes in the future
    assert priority.active_stretch_start(conn, "DRV006", NOW) is None
    assert priority.waiting_competitors(conn, "SHP1012", NOW) == []


def test_the_newest_exception_decides_whether_a_truck_is_waiting(conn):
    waiting(conn, "SHP1006")
    assert [c["shipment_id"] for c in priority.waiting_competitors(conn, "SHP1012", NOW)] == ["SHP1006"]
    conn.execute("INSERT INTO driver_exceptions(exception_id,shipment_id,driver_id,thread_id,exception_type,reported_at,severity_code,exception_status,description) "
                 "SELECT 'EXC-NEWER', shipment_id, driver_id, thread_id, 'DELAY', ?, 'HIGH', 'NEEDS_INFORMATION', 'newer' FROM driver_exceptions "
                 "WHERE shipment_id='SHP1006' AND exception_status='OPEN' LIMIT 1", ((NOW + timedelta(minutes=1)).isoformat(),))
    assert priority.waiting_competitors(conn, "SHP1012", NOW + timedelta(minutes=2)) == []               # the newer exception needs information: not waiting


def test_equal_rank_protectors_are_ordered_by_who_has_been_waiting_longest(conn, monkeypatch):
    monkeypatch.setenv("SETUHAUL_BATCH_WINDOW_MIN", "15")
    waiting(conn, "SHP1006", now=NOW - timedelta(minutes=8))
    says_at(conn, "SHP1006", NOW)
    waiting(conn, "SHP1016", delay=40, now=NOW - timedelta(minutes=2))
    says_at(conn, "SHP1016", NOW)
    order = [c["shipment_id"] for c in priority.waiting_competitors(conn, "SHP1012", NOW)]
    assert order == ["SHP1006", "SHP1016"]                                                               # oldest stretch first


def test_a_failing_competitor_never_breaks_an_unrelated_drivers_offers(conn, monkeypatch):
    waiting(conn, "SHP1006")
    real_rank = priority.rank
    monkeypatch.setattr(priority, "rank", lambda c, s, n: (_ for _ in ()).throw(ValueError("bad row")) if s == "SHP1006" else real_rank(c, s, n))
    c = waiting(conn, "SHP1012")
    r = call(c, "list_options", shipment_id="SHP1012")
    assert r["options"] and "error" not in r and "must_tell_driver" not in r                              # the broken competitor is skipped; nobody is protected
    monkeypatch.undo()
    waiting(conn, "SHP1013")
    real_list = sc.list_options
    monkeypatch.setattr(sc, "list_options", lambda c, s, n, **kw: (_ for _ in ()).throw(ValueError("scan failed")) if (s == "SHP1006" and kw.get("limit") == 1) else real_list(c, s, n, **kw))
    r2 = call(ctx_for(conn, "SHP1013", turn="MSG-P2"), "list_options", shipment_id="SHP1013")
    assert r2["options"] and "error" not in r2


def test_the_whole_policy_failing_means_nobody_is_protected_not_an_error(conn, monkeypatch):
    waiting(conn, "SHP1006")
    monkeypatch.setattr(priority, "rank", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert priority.protected_slots(conn, "SHP1012", NOW) == (frozenset(), 0)
    assert call(waiting(conn, "SHP1012"), "list_options", shipment_id="SHP1012")["options"]


def test_an_empty_list_after_the_never_starve_fallback_is_a_real_handoff_without_priority_noise(conn, monkeypatch):
    monkeypatch.setattr(priority, "protected_slots", lambda *a, **k: (frozenset({"SLOT-JAI-019"}), 1))     # something is 'protected'...
    c = ctx_for(conn, "SHP1015")                                                                         # ...but this reefer has no feasible slot at all
    call(c, "declare_eta", shipment_id="SHP1015", stated_eta="18:30", latest_finish="21:00")
    r = call(dataclasses.replace(c, user_text="I will be there by 18:30"), "list_options", shipment_id="SHP1015")
    assert r["options"] == [] and r["escalated"] is True
    assert sc.RESERVED_FOR_HIGHER_PRIORITY not in r["no_option_reasons"]
    assert conn.execute("SELECT count(*) FROM driver_exceptions WHERE driver_id='DRV015' AND exception_status='ESCALATED' AND exception_id LIKE 'EXC-%'").fetchone()[0] == 1


def test_a_protected_slot_beyond_the_scanned_options_hides_nothing_and_says_nothing(conn, monkeypatch):
    far = sc.list_options(conn, "SHP1012", NOW, latest_finish=sc._dt("2026-08-04T21:00:00+05:30"), limit=30).options[-1].slot_ids[0]
    monkeypatch.setattr(priority, "protected_slots", lambda *a, **k: (frozenset({far}), 1))
    r = call(waiting(conn, "SHP1012"), "list_options", shipment_id="SHP1012")
    assert len(r["options"]) == 3 and "must_tell_driver" not in r                                        # the scan stopped before reaching it: nothing was held back


def test_the_number_of_protecting_trucks_is_capped(conn, monkeypatch):
    for ship in ("SHP1006", "SHP1016", "SHP1010", "SHP1009"):
        waiting(conn, ship)
    monkeypatch.setattr(priority, "MAX_PROTECTORS", 2)
    protected, n = priority.protected_slots(conn, "SHP1012", NOW)
    assert 1 <= n <= 2 and protected


def test_a_multi_slot_option_overlapping_a_protected_slot_is_left_out(conn):
    waiting(conn, "SHP1009", delay=60)                                                                   # CRITICAL, 75 minute unload: its option spans two slots
    protected, n = priority.protected_slots(conn, "SHP1005", NOW)                                       # SHP1005 (HIGH) ranks below the CRITICAL truck
    assert n == 1 and len(protected) == 2
    res = sc.list_options(conn, "SHP1005", NOW, latest_finish=sc._dt("2026-08-04T21:00:00+05:30"), limit=5, exclude_slots=protected)
    assert res.options and all(not (set(o.slot_ids) & protected) for o in res.options)
    assert res.rejected.get(sc.RESERVED_FOR_HIGHER_PRIORITY, 0) >= 1
