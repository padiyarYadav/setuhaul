"""Class guidance item 1: the auth gate (a driver needs a trip in progress) and one conversation per (session, trip). Zero paid API calls."""
import hashlib
import sqlite3
import time
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import auth
import chat_store
import config
import db
import service
from conftest import NOW
from llm import AssistantTurn, FakeLLM

SECRET = "unit-test-secret-0123456789"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_SECRET", SECRET)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "gate.db"))
    monkeypatch.setenv("SETUHAUL_DEMO_START", "2026-08-04T10:15:00+05:30")
    import api
    api.reset_limits()
    api.app.dependency_overrides[api.get_llm] = lambda: FakeLLM([AssistantTurn(text="ok")] * 20)
    with TestClient(api.app) as c:
        yield c
    api.app.dependency_overrides.clear()


def login(client, driver):
    conn = db.connect()
    phone = conn.execute("SELECT phone FROM drivers WHERE driver_id=?", (driver,)).fetchone()[0]
    conn.close()
    return client.post("/auth/login", json={"phone": phone, "code": auth.otp_code(driver, SECRET, int(time.time()))})


def set_status(driver, status):
    conn = db.connect()
    conn.execute("UPDATE shipments SET current_status=? WHERE driver_id=?", (status, driver))
    conn.commit()
    conn.close()


def test_a_driver_with_a_trip_in_progress_logs_in_and_gets_a_session(client):
    r = login(client, "DRV012")                                     # SHP1012 is IN_TRANSIT
    assert r.status_code == 200
    tok = r.json()["token"]
    assert len(tok.split(".")) == 5 and auth.verify_session(tok, SECRET, int(time.time()))[1]
    other = login(client, "DRV012").json()["token"]
    assert auth.verify_session(other, SECRET, int(time.time()))[1] != auth.verify_session(tok, SECRET, int(time.time()))[1]   # a new session at each login


@pytest.mark.parametrize("status", ["ASSIGNED", "CANCELLED", "COMPLETED"])
def test_a_driver_with_only_not_started_or_finished_shipments_is_rejected_at_login(client, status):
    set_status("DRV012", status)
    r = login(client, "DRV012")
    assert r.status_code == 403 and "no trip in progress" in r.json()["detail"].lower() and "token" not in r.json()


@pytest.mark.parametrize("status", ["IN_TRANSIT", "WAITING", "IN_DOCK"])
def test_every_in_progress_status_passes(client, status):
    set_status("DRV012", status)
    assert login(client, "DRV012").status_code == 200


def test_the_trip_can_end_during_the_session_and_chat_is_then_refused(client):
    tok = login(client, "DRV012").json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert client.post("/chat", json={"message": "hello there", "external_message_id": "a1"}, headers=h).status_code == 200
    set_status("DRV012", "COMPLETED")
    r = client.post("/chat", json={"message": "hello again", "external_message_id": "a2"}, headers=h)
    assert r.status_code == 403 and "no trip in progress" in r.json()["detail"].lower()


def test_the_list_of_in_progress_statuses_is_config(client, monkeypatch):
    monkeypatch.setenv("SETUHAUL_ACTIVE_TRIP_STATUSES", "IN_DOCK")
    assert config.active_trip_statuses() == ("IN_DOCK",)
    assert login(client, "DRV012").status_code == 403                # IN_TRANSIT no longer counts
    monkeypatch.setenv("SETUHAUL_ACTIVE_TRIP_STATUSES", "")
    assert config.active_trip_statuses() == config.DEFAULT_ACTIVE_TRIP_STATUSES


def test_an_old_v1_token_without_a_session_still_works_as_the_legacy_thread(client):
    old = auth.issue_token("DRV012", SECRET, int(time.time()), 3600)
    assert len(old.split(".")) == 4
    assert client.post("/chat", json={"message": "hello there", "external_message_id": "o1"}, headers={"Authorization": f"Bearer {old}"}).status_code == 200


def test_a_tampered_session_id_is_rejected(client):
    tok = login(client, "DRV012").json()["token"]
    parts = tok.split(".")
    parts[3] = "evilsession"
    assert client.post("/chat", json={"message": "hi", "external_message_id": "t1"}, headers={"Authorization": "Bearer " + ".".join(parts)}).status_code == 401


# ---- one conversation per (session, trip) -----------------------------------------------------------------------------------------------
def chat(conn, driver, text, session, mid, minutes=0):
    out = service.handle_chat(conn, FakeLLM([AssistantTurn(text="ok")] * 3), driver, text, NOW + timedelta(minutes=minutes), mid, session_id=session)
    return out["thread_id"]


def test_same_session_same_trip_one_thread_a_new_login_a_new_thread(conn):
    a1, a2 = chat(conn, "DRV012", "hello", "sessA", "m1"), chat(conn, "DRV012", "any news", "sessA", "m2", 1)
    b1 = chat(conn, "DRV012", "hello", "sessB", "m3", 2)
    assert a1 == a2 and b1 != a1
    row = conn.execute("SELECT session_id, shipment_id FROM chat_threads WHERE thread_id=?", (a1,)).fetchone()
    assert (row["session_id"], row["shipment_id"]) == ("sessA", "SHP1012")           # keyed by the session and the trip, found by code


def test_two_trips_make_two_conversations_and_an_unnamed_message_continues_the_latest(conn):
    t1006 = chat(conn, "DRV007", "SHP1007 is late", "s1", "m1")
    t1016 = chat(conn, "DRV007", "and SHP1016 is also late", "s1", "m2", 1)
    assert t1006 != t1016
    assert chat(conn, "DRV007", "yes option 1", "s1", "m3", 2) in (t1006, t1016)      # continues a thread of THIS session, never a third one
    assert conn.execute("SELECT count(DISTINCT thread_id) FROM chat_threads WHERE driver_id='DRV007' AND session_id='s1'").fetchone()[0] == 2
    assert chat(conn, "DRV007", "SHP1007 again", "s1", "m4", 3) == t1006


def test_a_shipment_that_is_not_the_drivers_cannot_pick_the_trip(conn):
    t = chat(conn, "DRV012", "what about SHP1005", "s1", "m1")                         # SHP1005 belongs to DRV005
    assert conn.execute("SELECT shipment_id FROM chat_threads WHERE thread_id=?", (t,)).fetchone()[0] == "SHP1012"


# ---- the migration ----------------------------------------------------------------------------------------------------------------------
def test_the_migration_is_idempotent_and_a_fresh_deploy_gets_the_column(tmp_path):
    p = tmp_path / "fresh" / "v.db"
    db.ensure_db(p)
    db.ensure_db(p)                                                                   # second start: no error
    c = db.connect(p)
    db.apply_migrations(c)
    assert "session_id" in {r[1] for r in c.execute("PRAGMA table_info(chat_threads)")}
    c.close()


def test_an_old_volume_without_the_column_is_upgraded_at_start(tmp_path):
    p = tmp_path / "old.db"
    db.build_from_seed(p)
    c = sqlite3.connect(p)
    c.executescript(db.MIGRATIONS[0].read_text())                                     # an old deployment: only migration 001
    c.close()
    db.ensure_db(p)
    c = db.connect(p)
    assert "session_id" in {r[1] for r in c.execute("PRAGMA table_info(chat_threads)")}
    c.close()


def test_the_supplied_database_file_is_never_modified():
    src = Path(__file__).resolve().parent.parent / "SetuHaul_Data_Package" / "setuhaul_freight_operations.db"
    if not src.exists():
        pytest.skip("supplied database not present")
    before = hashlib.sha256(src.read_bytes()).hexdigest()
    import tempfile
    p = Path(tempfile.mkdtemp()) / "w.db"
    db.ensure_db(p)
    assert hashlib.sha256(src.read_bytes()).hexdigest() == before


# ---- reviewer additions -------------------------------------------------------------------------------------------------------------------
def test_dropping_the_session_part_of_a_token_is_a_401_not_a_downgrade(client):
    tok = login(client, "DRV012").json()["token"]
    parts = tok.split(".")
    stripped = ".".join(parts[:3] + parts[4:])                       # the signature no longer matches the 4-part body
    assert client.post("/chat", json={"message": "hi", "external_message_id": "d1"}, headers={"Authorization": "Bearer " + stripped}).status_code == 401


def test_the_same_session_string_for_two_drivers_never_shares_a_thread(conn):
    a = chat(conn, "DRV012", "hello", "shared", "m1")
    b = chat(conn, "DRV013", "hello", "shared", "m2", 1)
    assert a != b
    assert {r[0] for r in conn.execute("SELECT driver_id FROM chat_threads WHERE thread_id=?", (a,))} == {"DRV012"}


def test_a_role_token_and_an_inactive_driver_on_chat(client):
    import api
    role = auth.issue_role_token("ops", "ops-1", SECRET, int(time.time()))
    assert client.post("/chat", json={"message": "hi", "external_message_id": "r1"}, headers={"Authorization": f"Bearer {role}"}).status_code == 403
    tok = login(client, "DRV012").json()["token"]
    conn = db.connect()
    conn.execute("UPDATE drivers SET driver_status='SUSPENDED' WHERE driver_id='DRV012'")
    conn.commit()
    conn.close()
    assert client.post("/chat", json={"message": "hi", "external_message_id": "r2"}, headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_a_legacy_token_never_lands_in_a_login_sessions_conversation(conn):
    s = chat(conn, "DRV012", "hello", "sessX", "m1")
    legacy = service.handle_chat(conn, FakeLLM([AssistantTurn(text="ok")]), "DRV012", "hello", NOW + timedelta(minutes=1), "m2")["thread_id"]
    assert legacy != s
