"""Class guidance item 5: facility ownership. OWN books directly; THIRD_PARTY sends a confirmation request with 2 to 3 tentative times, a configurable timeout and a
dummy email reply. Zero paid API calls."""
import dataclasses
import json
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

import auth
import capacity as cap
import chat_store
import config
import console
import db
import tools
from conftest import NOW, driver_of

FAC = "FAC-JAI-01"


def ctx_for(conn, ship, mid="MSG-O1", now=NOW):
    drv = driver_of(conn, ship)
    return tools.ToolContext(conn=conn, driver_id=drv, now=now, thread_id=chat_store.open_thread(conn, drv, now), message_id=mid)


def call(c, name, **a):
    return tools.call_tool(c, name, a)


def next_turn(c, n=2):
    return dataclasses.replace(c, message_id=f"MSG-NEXT{n}", turn_key=None, user_text="yes please")


def held(conn, ship="SHP1012"):
    c = ctx_for(conn, ship)
    call(c, "declare_eta", shipment_id=ship, delay_minutes=60, delay_kind="TOTAL_DELAY", latest_finish="21:00")
    opts = call(c, "list_options", shipment_id=ship)["options"]
    assert call(c, "hold_option", shipment_id=ship, option_number=1)["ok"]
    return c, opts


def appts(conn, ship):
    return [tuple(r) for r in conn.execute("SELECT appointment_id, appointment_status, is_current, slot_id FROM appointments WHERE shipment_id=? ORDER BY rowid", (ship,))]


# ---- config -------------------------------------------------------------------------------------------------------------------------------
def test_ownership_defaults_to_third_party_and_is_read_from_config(monkeypatch):
    monkeypatch.delenv("SETUHAUL_FACILITY_OWNERSHIP", raising=False)
    assert config.facility_ownership(FAC) == "THIRD_PARTY"
    monkeypatch.setenv("SETUHAUL_FACILITY_OWNERSHIP", "FAC-JAI-01=OWN, FAC-GGN-01=third_party")
    assert config.facility_ownership(FAC) == "OWN" and config.facility_ownership("FAC-GGN-01") == "THIRD_PARTY" and config.facility_ownership("FAC-NEW") == "THIRD_PARTY"


@pytest.mark.parametrize("bad", ["FAC-JAI-01", "FAC-JAI-01=MINE", "=OWN"])
def test_a_malformed_ownership_entry_stops_the_start(monkeypatch, bad):
    monkeypatch.setenv("SETUHAUL_FACILITY_OWNERSHIP", bad)
    with pytest.raises(RuntimeError):
        config.check_startup()


@pytest.mark.parametrize("bad", ["abc", "0", "5000"])
def test_a_bad_timeout_stops_the_start(monkeypatch, bad):
    monkeypatch.setenv("SETUHAUL_PENDING_TTL_MIN", bad)
    with pytest.raises(RuntimeError):
        config.check_startup()


# ---- OWN: direct booking ---------------------------------------------------------------------------------------------------------------------
def test_own_facility_books_directly_with_no_warehouse_step_and_no_email(conn, monkeypatch):
    monkeypatch.setenv("SETUHAUL_FACILITY_OWNERSHIP", f"{FAC}=OWN")
    c, _ = held(conn)
    r = call(next_turn(c), "confirm_option", shipment_id="SHP1012")
    assert r["ok"] and r["status"] == "CONFIRMED" and "Booked directly" in r["next"]
    a = appts(conn, "SHP1012")
    assert [x[1:3] for x in a if x[0].startswith("APT-HLD")] == [("CONFIRMED", 1)]
    assert conn.execute("SELECT warehouse_confirmation_ref FROM appointments WHERE appointment_id LIKE 'APT-HLD-%'").fetchone()[0] == "OWN-DIRECT"
    assert conn.execute("SELECT count(*) FROM operational_messages WHERE channel='EMAIL' AND appointment_id LIKE 'APT-HLD-%'").fetchone()[0] == 0
    assert console.list_requests(conn, NOW) == [x for x in console.list_requests(conn, NOW) if x["shipment_id"] != "SHP1012"]    # nothing waits for the warehouse
    again = call(next_turn(c, 3), "confirm_option", shipment_id="SHP1012")
    assert again["ok"] and again["replayed"] and len([x for x in appts(conn, "SHP1012") if x[0].startswith("APT-HLD")]) == 1     # idempotent


def test_own_facility_swaps_the_old_appointment_in_one_step(conn, monkeypatch):
    monkeypatch.setenv("SETUHAUL_FACILITY_OWNERSHIP", f"{FAC}=OWN")
    c, _ = held(conn, "SHP1006")                       # SHP1006 has the confirmed APT1006
    assert call(next_turn(c), "confirm_option", shipment_id="SHP1006")["status"] == "CONFIRMED"
    rows = {x[0]: x[1:3] for x in appts(conn, "SHP1006")}
    assert rows["APT1006"] == ("CANCELLED", 0) and sum(1 for v in rows.values() if v == ("CONFIRMED", 1)) == 1


def test_an_unlisted_facility_still_asks_the_warehouse(conn, monkeypatch):
    monkeypatch.setenv("SETUHAUL_FACILITY_OWNERSHIP", "FAC-GGN-01=OWN")      # the Jaipur facility is not listed: third party
    c, _ = held(conn)
    assert call(next_turn(c), "confirm_option", shipment_id="SHP1012")["status"] == "CONFIRMED_PENDING"


# ---- THIRD_PARTY: request with tentative times, timeout, dummy reply ------------------------------------------------------------------------------
def pending_request(conn):
    c, _ = held(conn)
    r = call(next_turn(c), "confirm_option", shipment_id="SHP1012")
    assert r["status"] == "CONFIRMED_PENDING"
    appt = conn.execute("SELECT appointment_id FROM appointments WHERE appointment_id LIKE 'APT-HLD-%'").fetchone()[0]
    return c, appt


def test_the_request_to_a_third_party_carries_two_to_three_tentative_times_the_first_is_the_choice(conn):
    _, appt = pending_request(conn)
    body = json.loads(conn.execute("SELECT message_body FROM operational_messages WHERE appointment_id=? AND channel='EMAIL'", (appt,)).fetchone()[0])
    times = body["tentative_times"]
    assert 2 <= len(times) <= 3 and times[0]["n"] == 1
    assert times[0]["slot_id"] == conn.execute("SELECT slot_id FROM appointments WHERE appointment_id=?", (appt,)).fetchone()[0]
    assert len({t["slot_id"] for t in times}) == len(times)                                   # distinct times
    assert conn.execute("SELECT count(*) FROM slot_holds WHERE hold_status='HELD'").fetchone()[0] == 0     # proposed, never held
    listed = [r for r in console.list_requests(conn, NOW) if r["appointment_id"] == appt][0]
    assert len(listed["tentative_times"]) == len(times) and "slot_id" not in json.dumps(listed)


def test_the_dummy_reply_accepting_another_tentative_time_books_that_time(conn):
    _, appt = pending_request(conn)
    times = json.loads(conn.execute("SELECT message_body FROM operational_messages WHERE appointment_id=? AND channel='EMAIL'", (appt,)).fetchone()[0])["tentative_times"]
    r = console.email_reply(conn, appt, 2, NOW + timedelta(minutes=5))
    assert r["ok"] and r["status"] == "CONFIRMED"
    row = conn.execute("SELECT slot_id, appointment_status, is_current, warehouse_confirmation_ref FROM appointments WHERE appointment_id=?", (appt,)).fetchone()
    assert (row["slot_id"], row["appointment_status"], row["is_current"], row["warehouse_confirmation_ref"]) == (times[1]["slot_id"], "CONFIRMED", 1, "EMAIL-REPLY-2")
    note = [n for n in [m[0] for m in conn.execute("SELECT message_text FROM chat_messages WHERE parsed_intent='NOTICE'")] if "CONFIRMED" in n][-1]
    assert times[1]["start"][11:16] in note                                                   # the driver is told the time that was accepted, not the first one


def test_accepting_the_first_time_declining_and_a_bad_choice(conn):
    _, appt = pending_request(conn)
    assert console.email_reply(conn, appt, 7, NOW)["reason"] == "BAD_CHOICE" and console.email_reply(conn, appt, 0, NOW)["reason"] == "BAD_CHOICE"
    assert conn.execute("SELECT appointment_status FROM appointments WHERE appointment_id=?", (appt,)).fetchone()[0] == "PENDING_CONFIRMATION"     # nothing changed
    assert console.email_reply(conn, appt, 1, NOW + timedelta(minutes=1))["status"] == "CONFIRMED"


def test_declining_rejects_the_request_and_tells_the_driver(conn):
    _, appt = pending_request(conn)
    r = console.email_reply(conn, appt, None, NOW + timedelta(minutes=2))
    assert r["ok"] and r["status"] == "REJECTED"
    assert any("could not accept" in m[0] for m in conn.execute("SELECT message_text FROM chat_messages WHERE parsed_intent='NOTICE'"))


def test_a_tentative_time_that_stopped_working_is_refused_and_the_request_stays(conn):
    _, appt = pending_request(conn)
    times = json.loads(conn.execute("SELECT message_body FROM operational_messages WHERE appointment_id=? AND channel='EMAIL'", (appt,)).fetchone()[0])["tentative_times"]
    dock = conn.execute("SELECT dock_id FROM appointment_slots WHERE slot_id=?", (times[1]["slot_id"],)).fetchone()[0]
    conn.execute("INSERT INTO dock_status_events(dock_event_id,dock_id,event_type,event_start_ts,event_end_ts,reason,created_at) VALUES ('E-T',?,'BREAKDOWN',?,?,'test',?)",
                 (dock, times[1]["start"], times[1]["end"], NOW.isoformat()))
    r = console.email_reply(conn, appt, 2, NOW + timedelta(minutes=2))
    assert not r["ok"] and r["reason"] == "DOCK_EVENT"
    row = conn.execute("SELECT slot_id, appointment_status FROM appointments WHERE appointment_id=?", (appt,)).fetchone()
    assert (row["slot_id"], row["appointment_status"]) == (times[0]["slot_id"], "PENDING_CONFIRMATION")


def test_the_timeout_is_configurable(conn, monkeypatch):
    _, appt = pending_request(conn)
    assert cap.expire_pending(conn, NOW + timedelta(minutes=11)) == []                          # default 30 minutes: still waiting
    monkeypatch.setenv("SETUHAUL_PENDING_TTL_MIN", "10")
    assert [a for a, _ in cap.expire_pending(conn, NOW + timedelta(minutes=11))] == [appt]      # 10 minutes: lapsed
    late = console.email_reply(conn, appt, 1, NOW + timedelta(minutes=12))
    assert not late["ok"]


def test_a_reply_after_the_default_timeout_lapses_the_request(conn):
    _, appt = pending_request(conn)
    r = console.email_reply(conn, appt, 1, NOW + timedelta(minutes=31))
    assert not r["ok"] and r["reason"] == cap.PENDING_EXPIRED


# ---- over HTTP ---------------------------------------------------------------------------------------------------------------------------------
def test_the_reply_endpoint_is_for_the_warehouse_role_only_and_validates_the_choice(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_SECRET", "unit-test-secret-0123456789")
    monkeypatch.setenv("WAREHOUSE_SECRET", "warehouse-secret-0123456789")
    monkeypatch.setenv("OPS_SECRET", "ops-secret-abcdefghij0123456")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "o.db"))
    import api
    api.reset_limits()
    with TestClient(api.app) as c:
        wh = {"Authorization": "Bearer " + c.post("/auth/operator-login", json={"role": "warehouse", "secret": "warehouse-secret-0123456789"}).json()["token"]}
        ops = {"Authorization": "Bearer " + c.post("/auth/operator-login", json={"role": "ops", "secret": "ops-secret-abcdefghij0123456"}).json()["token"]}
        drv = {"Authorization": "Bearer " + auth.issue_token("DRV012", "unit-test-secret-0123456789", int(time.time()), 3600)}
        url = "/warehouse/requests/APT1013A/reply"
        assert c.post(url, json={"choice": 1}).status_code == 401
        assert c.post(url, json={"choice": 1}, headers=drv).status_code == 403 and c.post(url, json={"choice": 1}, headers=ops).status_code == 403
        assert c.post(url, json={"choice": 9}, headers=wh).status_code == 422
        assert c.post(url, json={"choice": None}, headers=wh).status_code == 200


# ---- reviewer additions -------------------------------------------------------------------------------------------------------------------
def test_a_stale_tentative_time_cannot_be_accepted_and_the_request_stays(conn):
    _, appt = pending_request(conn)
    times = json.loads(conn.execute("SELECT message_body FROM operational_messages WHERE appointment_id=? AND channel='EMAIL'", (appt,)).fetchone()[0])["tentative_times"]
    r = console.email_reply(conn, appt, 3, NOW + timedelta(minutes=20) + timedelta(hours=3, minutes=40))          # the alternative's slot is over by then
    assert not r["ok"] and r["reason"] in (cap.SLOT_PASSED, cap.PENDING_EXPIRED)
    monkey_row = conn.execute("SELECT slot_id, appointment_status FROM appointments WHERE appointment_id=?", (appt,)).fetchone()
    assert monkey_row["slot_id"] != times[2]["slot_id"]


def test_a_stale_alternative_is_refused_even_when_the_timeout_is_long(conn, monkeypatch):
    monkeypatch.setenv("SETUHAUL_PENDING_TTL_MIN", "1440")
    _, appt = pending_request(conn)
    times = json.loads(conn.execute("SELECT message_body FROM operational_messages WHERE appointment_id=? AND channel='EMAIL'", (appt,)).fetchone()[0])["tentative_times"]
    late = NOW + timedelta(hours=5)                                                                               # all three times have ended
    r = console.email_reply(conn, appt, 2, late)
    assert not r["ok"] and r["reason"] == cap.SLOT_PASSED
    assert conn.execute("SELECT slot_id, appointment_status FROM appointments WHERE appointment_id=?", (appt,)).fetchone()[:] == (times[0]["slot_id"], "PENDING_CONFIRMATION")


def test_a_valid_alternative_is_accepted_even_if_the_original_time_has_passed(conn, monkeypatch):
    monkeypatch.setenv("SETUHAUL_PENDING_TTL_MIN", "1440")
    _, appt = pending_request(conn)
    times = json.loads(conn.execute("SELECT message_body FROM operational_messages WHERE appointment_id=? AND channel='EMAIL'", (appt,)).fetchone()[0])["tentative_times"]
    first_end = [t for t in times if t["n"] == 1][0]["end"]
    later = max(NOW, __import__("datetime").datetime.fromisoformat(first_end)) + timedelta(minutes=1)       # the first time is over; the others (13:00-14:00) are not
    r = console.email_reply(conn, appt, 2, later)
    assert r["ok"] and r["status"] == "CONFIRMED"
    assert conn.execute("SELECT slot_id FROM appointments WHERE appointment_id=?", (appt,)).fetchone()[0] == times[1]["slot_id"]


def test_own_booking_over_a_finished_but_still_current_row_works(conn, monkeypatch):
    monkeypatch.setenv("SETUHAUL_FACILITY_OWNERSHIP", f"{FAC}=OWN")
    c, _ = held(conn, "SHP1006")
    conn.execute("UPDATE appointments SET appointment_status='NO_SHOW' WHERE appointment_id='APT1006'")           # finished, but is_current stays 1
    r = call(next_turn(c), "confirm_option", shipment_id="SHP1006")
    assert r["ok"] and r["status"] == "CONFIRMED"


def test_a_reply_body_must_say_what_it_means(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_SECRET", "unit-test-secret-0123456789")
    monkeypatch.setenv("WAREHOUSE_SECRET", "warehouse-secret-0123456789")
    monkeypatch.setenv("OPS_SECRET", "ops-secret-abcdefghij0123456")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "o2.db"))
    import api
    api.reset_limits()
    with TestClient(api.app) as c:
        wh = {"Authorization": "Bearer " + c.post("/auth/operator-login", json={"role": "warehouse", "secret": "warehouse-secret-0123456789"}).json()["token"]}
        url = "/warehouse/requests/APT1013A/reply"
        assert c.post(url, json={}, headers=wh).status_code == 422                              # no silent decline
        assert c.post(url, json={"choise": 2}, headers=wh).status_code == 422
        assert c.get("/warehouse/requests/APT1013A/reply", headers=wh).status_code == 405


def test_a_malformed_email_body_is_a_bad_choice_not_a_crash(conn):
    _, appt = pending_request(conn)
    conn.execute("UPDATE operational_messages SET message_body=? WHERE appointment_id=? AND channel='EMAIL'", (json.dumps({"tentative_times": [{"n": 1}, {"n": 2}]}), appt))
    assert console.email_reply(conn, appt, 2, NOW)["reason"] == "BAD_CHOICE"


def test_an_unknown_appointment_is_refused(conn):
    assert not console.email_reply(conn, "APT-NOPE", 1, NOW)["ok"]
