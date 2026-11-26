"""Scenario point 7: the facility replan (an early, a late and an unloading truck; the score against first come first served), the one-hand-off-per-reason step and the
scripted run's measures. The replan is a proposal: it writes nothing. Zero paid API calls."""
import subprocess
import sys
from pathlib import Path

import pytest

import replan
import scheduler as sc
import solver
from conftest import NOW

ROOT = Path(__file__).resolve().parent.parent
FAC = "FAC-JAI-01"


def test_it_sorts_the_trucks_into_unloading_early_and_late(conn):
    g = replan.classify(conn, FAC, NOW)
    assert [u["shipment_id"] for u in g["unloading"]] == ["SHP1002"]                 # APT1002 is IN_PROGRESS: a fixed task
    assert [e["shipment_id"] for e in g["early"]] == ["SHP1011"]                      # ETA 10:45 for an 11:00 slot: keeps its appointment
    late = {t["shipment_id"] for t in g["late"]}
    assert {"SHP1006", "SHP1005", "SHP1009", "SHP1015"} <= late and not late & {"SHP1002", "SHP1011"}


def test_the_replan_writes_nothing(conn):
    before = conn.total_changes
    replan.plan(conn, FAC, NOW, "fcfs")
    replan.plan(conn, FAC, NOW, "score")
    assert conn.total_changes == before


def test_it_is_deterministic(conn):
    assert replan.plan(conn, FAC, NOW, "score") == replan.plan(conn, FAC, NOW, "score")
    assert replan.plan(conn, FAC, NOW, "fcfs") == replan.plan(conn, FAC, NOW, "fcfs")


@pytest.mark.parametrize("order", ["fcfs", "score"])
def test_no_two_trucks_share_any_slot_even_when_an_unload_spills_into_the_next_one(conn, order):
    r = replan.plan(conn, FAC, NOW, order)
    seen: list[str] = []
    for a in r["assigned"]:
        for sid in a["slot_ids"]:
            assert sid not in seen, (order, a["shipment_id"], sid)                  # pairwise disjoint, including every slot a multi-slot option spills into
            seen.append(sid)
    assert any(len(a["slot_ids"]) > 1 for a in r["assigned"]), "the snapshot has multi-slot loads: the spillover case must be exercised"
    kept = {e["slot_id"] for e in r["early"]} | {t["slot_id"] for t in r["tight"]} | {u["slot_id"] for u in r["unloading"]}
    assert not kept & set(seen)                                                       # nobody is planned onto a slot an early, tight or unloading truck still holds


@pytest.mark.parametrize("order", ["fcfs", "score"])
def test_every_planned_slot_is_one_of_the_trucks_own_feasible_options(conn, order):
    for a in replan.plan(conn, FAC, NOW, order)["assigned"]:
        if not a["slot_ids"]:
            continue                                                                   # the unplaceable reefer goes to a human
        offered = {tuple(o.slot_ids) for o in sc.list_options(conn, a["shipment_id"], NOW, limit=60).options}
        assert a["slot_ids"] in offered, (order, a["shipment_id"])                     # the scheduler itself offers exactly this slot or slots to that truck


def test_the_score_order_serves_the_high_priority_trucks_earlier_and_nobody_is_dropped(conn):
    f, s = replan.plan(conn, FAC, NOW, "fcfs"), replan.plan(conn, FAC, NOW, "score")
    assert f["summary"]["placed"] == s["summary"]["placed"] and f["summary"]["unplaced"] == s["summary"]["unplaced"] == 1       # the reefer with no slot goes to a human either way
    assert s["summary"]["avg_wait_high_priority_min"] < f["summary"]["avg_wait_high_priority_min"]
    top = [a for a in s["assigned"] if a["score"] >= 200 and a["dock"]]
    assert [a["score"] for a in s["assigned"]] == sorted((a["score"] for a in s["assigned"]), reverse=True)                      # placed in score order
    assert top and all(a["wait_min"] is not None for a in top)


def test_the_unloading_truck_is_a_fixed_task_and_reports_when_its_dock_is_free(conn):
    r = replan.plan(conn, FAC, NOW, "score")
    u = r["unloading"][0]
    assert u["shipment_id"] == "SHP1002" and u["busy_until"] == sc._dt("2026-08-04T08:00:00+05:30") + __import__("datetime").timedelta(minutes=70)
    assert "SHP1002" not in {a["shipment_id"] for a in r["assigned"]}                  # never moved
    for a in r["assigned"]:                                                           # and nobody is planned onto its dock before it is free
        if a["dock"] == "D2" and a["start"] is not None:
            assert a["start"] >= u["busy_until"]


def test_the_replan_accounts_for_every_truck_with_an_active_appointment(conn):
    g = replan.classify(conn, FAC, NOW)
    total = conn.execute("SELECT count(*) FROM appointments a JOIN shipments x ON x.shipment_id=a.shipment_id WHERE x.destination_facility_id=? AND a.is_current=1 "
                         "AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS') AND x.current_status NOT IN ('COMPLETED','CANCELLED')", (FAC,)).fetchone()[0]
    assert sum(len(g[k]) for k in ("unloading", "early", "late", "tight")) == total     # nothing disappears silently


def test_a_bad_order_is_refused(conn):
    with pytest.raises(ValueError):
        replan.plan(conn, FAC, NOW, "whenever")


# ---- the scripted run as a whole ---------------------------------------------------------------------------------------------------------------
def test_the_scripted_run_shows_point_7_one_handoff_per_reason_and_labelled_measures(tmp_path):
    out, met, ho, rp = (tmp_path / n for n in ("run.md", "metrics.md", "handoffs.md", "replan.md"))
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "scenario_run.py"), "--out", str(out), "--metrics-out", str(met), "--handoff-out", str(ho), "--replan-out", str(rp)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-400:]
    run = out.read_text()
    assert "NOT BUILT" not in run and "## 7. A facility replan" in run and "Slots with more than one HELD driver: 0" in run
    m = met.read_text()
    assert m.startswith("# Judged measures: scripted scenario on the demo clock, NOT production data") and "Average driver wait" in m and "Slot utilisation" in m
    assert "n/a" not in m.split("Average driver wait")[1].split("\n")[0]                # the wait is a number this time
    h = ho.read_text()
    assert "| NO_FEASIBLE_SLOT | 1 " in h and "| SAFETY           | 1 " in h               # one open hand-off per reason
    assert "COUNTERFACTUAL" in out.read_text() and "driver case(s)" in m and "INCLUDING the supplied snapshot" in m
    assert "first come first served" in rp.read_text() and "score order" in rp.read_text()
