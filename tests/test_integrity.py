"""INTEGRITY PROOF (deliverable 5): competing requests never double-book a slot.

Real threads, each with its own SQLite connection, released together by a barrier. No LLM, zero paid API calls.
After every scenario `assert_no_double_booking` re-derives, from the database alone, that no dock time is promised twice.
"""
import threading
from datetime import timedelta

import capacity as cap
import db
import scheduler as sc
from conftest import NOW, at, driver_of, free_slot

# ten distinct drivers whose loads are all feasible for one late D2 slot (SHP1002 is already unloading, so it is excluded);
# SHP1005/1009/1014 need 75 min, so the race includes loads that spill into the next slot.
RACERS = ["SHP1003", "SHP1004", "SHP1005", "SHP1006", "SHP1007", "SHP1009", "SHP1012", "SHP1013", "SHP1014", "SHP1017"]


def run_threads(db_path, fns, timeout=60):
    """Run each fn(conn) in its own thread/connection, released together. Returns results in order; re-raises errors."""
    barrier, out, errs = threading.Barrier(len(fns), timeout=10), [None] * len(fns), []

    def worker(i, fn):
        c = db.connect(db_path)
        try:
            barrier.wait()
            out[i] = fn(c)
        except BaseException as e:  # noqa: BLE001 - surface anything, including DB lock errors
            errs.append(repr(e))
        finally:
            c.close()

    ts = [threading.Thread(target=worker, args=(i, f)) for i, f in enumerate(fns)]
    [t.start() for t in ts]
    for t in ts:
        t.join(timeout=timeout)
        assert not t.is_alive(), "worker hung"
    assert not errs, errs
    return out


def occupancy(c):
    """(dock_id, shipment_id, start, end, kind) for every live hold and active appointment, using each load's unload time."""
    now = NOW.isoformat(timespec="seconds")
    out = []
    for kind, sql, params in (
        ("hold", "SELECT s.dock_id, h.shipment_id, s.slot_start_ts, x.expected_unload_min, 1 AS made_here FROM slot_holds h "
                 "JOIN appointment_slots s ON s.slot_id=h.slot_id JOIN shipments x ON x.shipment_id=h.shipment_id "
                 "WHERE h.hold_status='HELD'", ()),
        ("appt", "SELECT s.dock_id, a.shipment_id, s.slot_start_ts, x.expected_unload_min, "
                 "a.appointment_id IN (SELECT appointment_id FROM slot_holds WHERE appointment_id IS NOT NULL) AS made_here FROM appointments a "
                 "JOIN appointment_slots s ON s.slot_id=a.slot_id JOIN shipments x ON x.shipment_id=a.shipment_id "
                 "WHERE a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')", ()),
    ):
        for dock, ship, start, unload, made_here in c.execute(sql, params):
            s = sc._dt(start)
            out.append((dock, ship, s, s + timedelta(minutes=unload), "new" if made_here else "seed"))
    return out


def assert_no_double_booking(c):
    # 1. never two live holds on a slot, never two live holds for a shipment, never two active appointments on a slot
    assert c.execute("SELECT slot_id FROM slot_holds WHERE hold_status='HELD' GROUP BY slot_id HAVING count(*)>1").fetchall() == []
    assert c.execute("SELECT shipment_id FROM slot_holds WHERE hold_status='HELD' GROUP BY shipment_id HAVING count(*)>1").fetchall() == []
    assert c.execute("SELECT slot_id FROM appointments WHERE appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') "
                     "GROUP BY slot_id HAVING count(*)>1").fetchall() == []
    # 2. no two different shipments' unload windows overlap on one dock when anything created by this code (a live hold or
    # an appointment made through a hold) is involved. Seeded appointments may already overlap each other: client data (audit 3, 4).
    items = occupancy(c)
    for i, (d1, s1, a1, b1, k1) in enumerate(items):
        for d2, s2, a2, b2, k2 in items[i + 1:]:
            if d1 == d2 and s1 != s2 and "new" in (k1, k2) and a1 < b2 and a2 < b1:
                raise AssertionError(f"double booking on {d1}: {s1} {a1}-{b1} vs {s2} {a2}-{b2}")


def test_ten_drivers_race_for_one_slot_exactly_one_wins(db_path):
    c = db.connect(db_path)
    slot = free_slot(c)
    keys = {s: f"key-{s}" for s in RACERS}
    # sanity: every racer is individually feasible, so the only thing that can stop them is each other
    assert all(sc.check_feasibility(c, s, slot, NOW).ok for s in RACERS)
    appts_before = c.execute("SELECT count(*) FROM appointments").fetchone()[0]
    res = run_threads(db_path, [lambda cn, s=s: cap.hold_slot(cn, driver_of(cn, s), s, slot, NOW, keys[s]) for s in RACERS])
    winners = [r for r in res if r.ok]
    losers = [r for r in res if not r.ok]
    assert len(winners) == 1 and len(losers) == 9, [(r.ok, r.reason) for r in res]
    assert {r.reason for r in losers} == {sc.SLOT_TAKEN}
    assert all(r.alternatives and all(slot not in o.slot_ids for o in r.alternatives) for r in losers)  # fresh alternatives
    assert c.execute("SELECT count(*) FROM slot_holds").fetchone()[0] == 1          # losers wrote nothing
    assert c.execute("SELECT count(*) FROM appointments").fetchone()[0] == appts_before
    assert_no_double_booking(c)
    c.close()


def test_drivers_churning_across_adjacent_slots_never_double_book(db_path):
    """Ten drivers each try four adjacent D2 slots in a rotated order, over several rounds. Spillover from the 75-minute
    loads makes neighbouring slots interfere. Invariants are checked from the database after every round."""
    c = db.connect(db_path)
    slots = [r[0] for r in c.execute(
        "SELECT slot_id FROM appointment_slots s WHERE dock_id='DOCK-JAI-D2' AND slot_status='OPEN' AND slot_start_ts>='2026-08-04T14:00' "
        "AND NOT EXISTS (SELECT 1 FROM appointments a WHERE a.slot_id=s.slot_id AND a.appointment_status IN "
        "('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')) ORDER BY slot_start_ts LIMIT 4")]
    assert len(slots) == 4

    def churn(cn, i, rnd):
        out = []
        for j in range(4):
            slot = slots[(i + j) % 4]
            out.append(cap.hold_slot(cn, driver_of(cn, RACERS[i]), RACERS[i], slot, NOW, f"k-{rnd}-{i}-{j}"))
        return out

    total_ok = 0
    for rnd in range(5):
        res = run_threads(db_path, [lambda cn, i=i: churn(cn, i, rnd) for i in range(len(RACERS))])
        total_ok += sum(r.ok for rs in res for r in rs)
        assert_no_double_booking(c)
        c.execute("UPDATE slot_holds SET hold_status='RELEASED'")  # reset between rounds
    assert total_ok > 0   # the test is not vacuous: holds really were granted


def test_spillover_race_two_loads_never_get_overlapping_time(db_path):
    """A 75-minute load holds slot 1 (and 15 min of slot 2) while another driver grabs slot 2, 20 times."""
    c = db.connect(db_path)
    long_ship, short_ship = "SHP1009", "SHP1012"
    opt = sc.list_options(c, long_ship, NOW, limit=1).options[0]
    first, second = opt.slot_ids
    both = outcomes = 0
    for i in range(20):
        res = run_threads(db_path, [
            lambda cn: cap.hold_slot(cn, driver_of(cn, long_ship), long_ship, first, NOW, f"L{i}"),
            lambda cn: cap.hold_slot(cn, driver_of(cn, short_ship), short_ship, second, NOW, f"S{i}"),
        ])
        assert not (res[0].ok and res[1].ok), f"iteration {i}: both loads were promised overlapping time"
        both += res[0].ok and not res[1].ok
        outcomes += res[1].ok and not res[0].ok
        assert_no_double_booking(c)
        c.execute("UPDATE slot_holds SET hold_status='RELEASED'")
    assert both + outcomes == 20  # in every iteration exactly one side won


def test_duplicate_hold_messages_create_one_hold(db_path):
    c = db.connect(db_path)
    slot, ship = free_slot(c), "SHP1012"
    res = run_threads(db_path, [lambda cn: cap.hold_slot(cn, driver_of(cn, ship), ship, slot, NOW, "same-key")] * 6)
    assert all(r.ok for r in res) and sum(not r.replayed for r in res) == 1 and len({r.hold_id for r in res}) == 1
    assert c.execute("SELECT count(*) FROM slot_holds").fetchone()[0] == 1
    c.close()


def test_duplicate_confirms_create_one_appointment(db_path):
    c = db.connect(db_path)
    slot, ship = free_slot(c), "SHP1012"
    drv = driver_of(c, ship)
    h = cap.hold_slot(c, drv, ship, slot, NOW, "k1")
    res = run_threads(db_path, [lambda cn: cap.confirm_hold(cn, drv, h.hold_id, at("10:16"))] * 5)
    assert all(r.ok for r in res) and sum(not r.replayed for r in res) == 1 and len({r.appointment_id for r in res}) == 1
    assert c.execute("SELECT count(*) FROM appointments WHERE slot_id=?", (slot,)).fetchone()[0] == 1
    assert_no_double_booking(c)
    c.close()


def test_duplicate_warehouse_confirms_swap_once(db_path):
    c = db.connect(db_path)
    ship = "SHP1004"
    drv = driver_of(c, ship)
    opt = sc.list_options(c, ship, NOW, limit=1).options[0]
    appt = cap.confirm_hold(c, drv, cap.hold_slot(c, drv, ship, opt.slot_ids[0], NOW, "k1").hold_id, at("10:16")).appointment_id
    res = run_threads(db_path, [lambda cn: cap.warehouse_confirm(cn, appt, at("10:20"), "WH")] * 4)
    assert all(r.ok for r in res) and sum(not r.replayed for r in res) == 1
    cur = c.execute("SELECT appointment_id FROM appointments WHERE shipment_id=? AND is_current=1 AND appointment_status IN "
                    "('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')", (ship,)).fetchall()
    assert [r[0] for r in cur] == [appt]
    c.close()


def test_hold_racing_expiry_never_double_books(db_path):
    """One driver's hold has expired while another asks for the same slot and a sweeper runs: still one live holder."""
    c = db.connect(db_path)
    slot = free_slot(c)
    assert cap.hold_slot(c, driver_of(c, "SHP1012"), "SHP1012", slot, NOW, "old").ok
    later = NOW + cap.hold_ttl() + timedelta(seconds=1)
    fns = [lambda cn, s=s: cap.hold_slot(cn, driver_of(cn, s), s, slot, later, f"n-{s}") for s in ("SHP1013", "SHP1006", "SHP1007")]
    fns.append(lambda cn: cap.expire_holds(cn, later))
    res = run_threads(db_path, fns)
    assert sum(1 for r in res[:3] if r.ok) == 1
    assert c.execute("SELECT count(*) FROM slot_holds WHERE slot_id=? AND hold_status='HELD'", (slot,)).fetchone()[0] == 1
    c.close()


def test_unique_indexes_alone_stop_a_double_booking(db_path, monkeypatch):
    """Backstop: remove BOTH the transaction lock and the feasibility re-check; only the partial unique indexes are left.
    They must still allow exactly one winner (the rest are reported as SLOT_TAKEN, not crashes)."""
    import contextlib
    c = db.connect(db_path)
    slot = free_slot(c)
    monkeypatch.setattr(cap.sc, "check_feasibility", lambda *a, **k: sc.Feasibility(True, slot_ids=(slot,)))
    monkeypatch.setattr(cap.db, "immediate", lambda conn: contextlib.nullcontext(conn))
    res = run_threads(db_path, [lambda cn, s=s: cap.hold_slot(cn, driver_of(cn, s), s, slot, NOW, f"k-{s}") for s in RACERS])
    assert sum(r.ok for r in res) == 1, [(r.ok, r.reason) for r in res]
    assert {r.reason for r in res if not r.ok} == {sc.SLOT_TAKEN}
    assert c.execute("SELECT count(*) FROM slot_holds WHERE slot_id=? AND hold_status='HELD'", (slot,)).fetchone()[0] == 1
    c.close()
