"""Class guidance item 6: three deterministic bad-data rules, one test per case, plus idempotency and the human boundary. Zero paid API calls."""
import hashlib
import json
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import auth
import capacity as cap
import console
import db
import reconcile
import scheduler as sc
import time
from conftest import NOW


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("SETUHAUL_RECONCILE", "on")


def appt(conn, aid):
    return conn.execute("SELECT appointment_status, is_current, cancellation_reason FROM appointments WHERE appointment_id=?", (aid,)).fetchone()


def notices(conn, drv):
    return [r[0] for r in conn.execute("SELECT m.message_text FROM chat_messages m JOIN chat_threads t ON t.thread_id=m.thread_id WHERE t.driver_id=? AND m.parsed_intent='NOTICE'", (drv,))]


# ---- a) APT1013A: a lapsed pending hold that still holds a slot --------------------------------------------------------------------------
def test_a_lapsed_pending_request_is_released_and_the_slot_is_free_for_the_next_request(conn):
    slot = conn.execute("SELECT slot_id FROM appointments WHERE appointment_id='APT1013A'").fetchone()[0]
    nxt = sc.check_feasibility(conn, "SHP1003", slot, NOW, eta=NOW + timedelta(minutes=30))                          # the next truck wants the same slot
    assert not nxt.ok and nxt.reason == sc.SLOT_TAKEN                                # before: it is held by the lapsed request
    acts = reconcile.release_lapsed(conn, NOW)
    assert [(a["appointment_id"], a["action"]) for a in acts] == [("APT1013A", "RELEASED")]
    assert tuple(appt(conn, "APT1013A")) == ("CANCELLED", 0, "PENDING_EXPIRED")
    assert appt(conn, "APT1014A")[0] == "PENDING_CONFIRMATION"                         # the live one (until 10:22) is not touched by the expiry rule
    assert sc.check_feasibility(conn, "SHP1003", slot, NOW, eta=NOW + timedelta(minutes=30)).ok      # after: the slot is free
    assert any("lapsed" in n for n in notices(conn, "DRV013"))                          # and the driver was told
    assert reconcile.release_lapsed(conn, NOW) == []                                    # idempotent


def test_rule_a_is_off_for_the_seed_when_the_flag_is_off(conn, monkeypatch):
    monkeypatch.setenv("SETUHAUL_RECONCILE", "off")
    assert reconcile.release_lapsed(conn, NOW) == [] and appt(conn, "APT1013A")[0] == "PENDING_CONFIRMATION"


# ---- b) APT1014A: CRITICAL pending on a dock it can never use -------------------------------------------------------------------------
def test_an_overweight_pending_request_is_rejected_with_a_reason_code_and_a_compatible_slot_is_offered(conn):
    acts = [a for a in reconcile.reject_unusable_pending(conn, NOW) if a["appointment_id"] == "APT1014A"]
    assert len(acts) == 1 and acts[0]["reason"] == "DOCK_WEIGHT_LIMIT" and acts[0]["action"] == "REJECTED_ALTERNATIVE_OFFERED"
    st = appt(conn, "APT1014A")
    assert st[0] == "REJECTED" and st[1] == 0 and st[2].startswith("SYSTEM_REJECTED_DOCK_WEIGHT_LIMIT")
    alt = acts[0]["alternative"]
    assert alt["dock"] != "D1"                                                          # a compatible dock, found by the scheduler, not by a model
    assert sc.check_feasibility(conn, "SHP1014", conn.execute("SELECT slot_id FROM appointment_slots s JOIN docks d ON d.dock_id=s.dock_id WHERE d.dock_code=? AND s.slot_start_ts=?", (alt["dock"], alt["start"])).fetchone()[0], NOW).ok
    assert any("rejected" in n and "weight limit" in n for n in notices(conn, "DRV014"))
    assert reconcile.reject_unusable_pending(conn, NOW) == []                            # idempotent: the rejected request is not processed again


def test_with_no_compatible_slot_the_case_goes_to_a_human_with_a_handoff_record(conn):
    conn.execute("UPDATE appointment_slots SET slot_status='BLOCKED', block_reason='test' WHERE slot_id NOT IN (SELECT slot_id FROM appointments WHERE appointment_id='APT1014A')")
    acts = [a for a in reconcile.reject_unusable_pending(conn, NOW) if a["appointment_id"] == "APT1014A"]
    assert acts[0]["action"] == "REJECTED_ESCALATED" and acts[0]["handoff_id"]
    d = console.handoff_detail(conn, acts[0]["handoff_id"])
    assert d["reason"] == "NO_FEASIBLE_SLOT" and d["record"] and d["record"]["shipment_id"] == "SHP1014"


# ---- c) APT1005: confirmed appointment on a broken, overweight dock -----------------------------------------------------------------------
def test_a_confirmed_appointment_is_flagged_never_changed_and_a_replacement_is_proposed_for_approval(conn):
    before = tuple(appt(conn, "APT1005"))
    acts = [a for a in reconcile.flag_confirmed(conn, NOW) if a["appointment_id"] == "APT1005"]
    assert len(acts) == 1 and acts[0]["action"] == "FLAGGED_REPLACEMENT_PROPOSED" and acts[0]["reason"] in ("DOCK_EVENT", "DOCK_WEIGHT_LIMIT")
    assert tuple(appt(conn, "APT1005")) == before == ("CONFIRMED", 1, None)             # the confirmed booking is exactly as it was
    prop = conn.execute("SELECT appointment_id, appointment_status, is_current, replaced_appointment_id FROM appointments WHERE replaced_appointment_id='APT1005'").fetchone()
    assert (prop["appointment_status"], prop["is_current"]) == ("PENDING_CONFIRMATION", 0)    # a pending replacement waiting for the warehouse
    listed = {r["appointment_id"]: r for r in console.list_requests(conn, NOW)}
    assert listed[prop["appointment_id"]]["replaces_existing"] and "PROPOSED CHANGE APT1005" in listed[prop["appointment_id"]]["system_proposal"]
    assert reconcile.flag_confirmed(conn, NOW) == []                                     # idempotent: no second proposal
    # the warehouse approves: only then does the swap happen
    assert cap.warehouse_confirm(conn, prop["appointment_id"], NOW + timedelta(minutes=1)).ok
    assert appt(conn, "APT1005")[0] != "CONFIRMED" or appt(conn, "APT1005")[1] == 0
    assert conn.execute("SELECT is_current FROM appointments WHERE appointment_id=?", (prop["appointment_id"],)).fetchone()[0] == 1


def test_if_the_warehouse_rejects_the_proposal_the_confirmed_booking_stays(conn):
    reconcile.flag_confirmed(conn, NOW)
    prop = conn.execute("SELECT appointment_id FROM appointments WHERE replaced_appointment_id='APT1005'").fetchone()[0]
    assert cap.warehouse_reject(conn, prop, NOW + timedelta(minutes=1), "no").ok
    assert tuple(appt(conn, "APT1005")) == ("CONFIRMED", 1, None)
    assert reconcile.flag_confirmed(conn, NOW + timedelta(minutes=2)) == []             # not re-proposed straight away (cooldown)


def test_a_flagged_confirmed_appointment_with_no_replacement_escalates_and_stays(conn):
    conn.execute("UPDATE appointment_slots SET slot_status='BLOCKED', block_reason='test' WHERE slot_id NOT IN (SELECT slot_id FROM appointments WHERE appointment_status='CONFIRMED')")
    acts = [a for a in reconcile.flag_confirmed(conn, NOW) if a["appointment_id"] == "APT1005"]
    assert acts[0]["action"] == "FLAGGED_ESCALATED" and acts[0]["handoff_id"]
    assert tuple(appt(conn, "APT1005")) == ("CONFIRMED", 1, None)
    assert console.handoff_detail(conn, acts[0]["handoff_id"])["reason"] == "CONTRADICTORY_DATA"


def test_time_based_problems_are_not_bad_data(conn):
    assert [a for a in reconcile.flag_confirmed(conn, NOW) if a["appointment_id"] in ("APT1007", "APT1009", "APT1003")] == []     # TOO_EARLY and similar are for the driver to re-slot


# ---- the whole thing, over HTTP and on the supplied file ---------------------------------------------------------------------------------------
def test_the_ops_sweep_endpoint_needs_the_ops_role(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_SECRET", "unit-test-secret-0123456789")
    monkeypatch.setenv("OPS_SECRET", "ops-secret-abcdefghij0123456")
    monkeypatch.setenv("WAREHOUSE_SECRET", "warehouse-secret-0123456789")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "r.db"))
    monkeypatch.setenv("SETUHAUL_DEMO_START", "2026-08-04T10:15:00+05:30")
    import api
    api.reset_limits()
    with TestClient(api.app) as c:
        ops = c.post("/auth/operator-login", json={"role": "ops", "secret": "ops-secret-abcdefghij0123456"}).json()["token"]
        wh = c.post("/auth/operator-login", json={"role": "warehouse", "secret": "warehouse-secret-0123456789"}).json()["token"]
        drv = auth.issue_token("DRV012", "unit-test-secret-0123456789", int(time.time()), 3600)
        for tok in (wh, drv):
            assert c.post("/ops/reconcile", headers={"Authorization": f"Bearer {tok}"}).status_code == 403
        assert c.post("/ops/reconcile").status_code == 401
        r = c.post("/ops/reconcile", headers={"Authorization": f"Bearer {ops}"})
        assert r.status_code == 200 and {a["appointment_id"] for a in r.json()["actions"]} >= {"APT1013A", "APT1014A", "APT1005"}
        assert c.post("/ops/reconcile", headers={"Authorization": f"Bearer {ops}"}).json()["actions"] == []


def test_a_chat_turn_runs_the_sweep_on_its_own(conn):
    import service
    from llm import AssistantTurn, FakeLLM
    service.handle_chat(conn, FakeLLM([AssistantTurn(text="Hello.")]), "DRV012", "hello", NOW, "rc-1")
    assert appt(conn, "APT1013A")[0] == "CANCELLED" and appt(conn, "APT1014A")[0] == "REJECTED" and appt(conn, "APT1005")[0] == "CONFIRMED"


def test_the_supplied_database_file_is_never_touched():
    src = Path(__file__).resolve().parent.parent / "SetuHaul_Data_Package" / "setuhaul_freight_operations.db"
    if not src.exists():
        pytest.skip("supplied database not present")
    before = hashlib.sha256(src.read_bytes()).hexdigest()
    import tempfile
    p = Path(tempfile.mkdtemp()) / "w.db"
    db.ensure_db(p)
    c = db.connect(p)
    reconcile.run_all(c, NOW)
    c.close()
    assert hashlib.sha256(src.read_bytes()).hexdigest() == before


# ---- reviewer additions -------------------------------------------------------------------------------------------------------------------
def test_the_offer_is_logged_where_the_driver_is_talking_so_option_1_resolves(conn):
    import chat_store
    import service
    from llm import AssistantTurn, FakeLLM
    out = service.handle_chat(conn, FakeLLM([AssistantTurn(text="Hello.")]), "DRV014", "hello", NOW, "o-1", session_id="sess14")   # the driver's own session thread
    reconcile.reject_unusable_pending(conn, NOW)
    assert chat_store.system_entries(conn, out["thread_id"], "options_shown"), "the compatible options must be logged in the driver's live thread"


def test_a_proposal_that_lapsed_can_be_proposed_again_after_the_cooldown_with_a_new_key(conn):
    reconcile.flag_confirmed(conn, NOW)
    first = conn.execute("SELECT appointment_id FROM appointments WHERE replaced_appointment_id='APT1005'").fetchone()[0]
    cap.expire_pending(conn, NOW + timedelta(minutes=31))                                # the warehouse never answered
    later = NOW + timedelta(hours=3)
    acts = [a for a in reconcile.flag_confirmed(conn, later) if a["appointment_id"] == "APT1005"]
    assert acts and acts[0]["action"] in ("FLAGGED_REPLACEMENT_PROPOSED", "FLAGGED_ESCALATED"), acts       # never a silent failure, never the old key replayed as 'no slot'
    assert conn.execute("SELECT count(*) FROM appointments WHERE replaced_appointment_id='APT1005' AND appointment_id<>?", (first,)).fetchone()[0] in (0, 1)


def test_a_live_hold_on_the_shipment_is_never_released_by_a_sweep(conn):
    slot = sc.list_options(conn, "SHP1005", NOW, limit=1).options[0].slot_ids[0]
    h = cap.hold_slot(conn, "DRV005", "SHP1005", slot, NOW, "driver-choosing")
    assert h.ok
    assert [a for a in reconcile.flag_confirmed(conn, NOW) if a["appointment_id"] == "APT1005"] == []
    assert conn.execute("SELECT hold_status FROM slot_holds WHERE hold_id=?", (h.hold_id,)).fetchone()[0] == "HELD"       # the driver's hold survived


def test_two_sweeps_at_once_make_one_proposal_and_one_message(db_path):
    import threading
    out = []

    def sweep():
        c = db.connect(db_path)
        db.apply_migrations(c)
        try:
            out.append(reconcile.flag_confirmed(c, NOW))
        finally:
            c.close()
    ts = [threading.Thread(target=sweep) for _ in range(4)]
    [t.start() for t in ts]
    [t.join(timeout=60) for t in ts]
    c = db.connect(db_path)
    db.apply_migrations(c)
    assert c.execute("SELECT count(*) FROM appointments WHERE replaced_appointment_id='APT1005' AND appointment_status='PENDING_CONFIRMATION'").fetchone()[0] == 1
    assert c.execute("SELECT count(*) FROM operational_messages WHERE subject LIKE 'PROPOSED CHANGE APT1005%'").fetchone()[0] == 1
    assert c.execute("SELECT appointment_status FROM appointments WHERE appointment_id='APT1005'").fetchone()[0] == "CONFIRMED"
    c.close()
