"""Admin data screen: admin only, browse every table, edit only the allow-listed contact columns with compare-and-swap, audit file, default admin from the environment."""
import json

import pytest
from fastapi.testclient import TestClient

import auth
import cms
import db
from llm import AssistantTurn, FakeLLM

SECRET = "unit-test-secret-0123456789"


def entry(user, role, pw):
    salt, digest = auth.hash_password(pw)
    return f"{user}:{role}:{salt}:{digest}"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_SECRET", SECRET)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "cms.db"))
    monkeypatch.setenv("SETUHAUL_DEMO_START", "2026-08-04T10:15:00+05:30")
    monkeypatch.setenv("ADMIN_PASSWORD", "default-admin-pass-1")
    monkeypatch.setenv("STAFF_ACCOUNTS", ",".join([entry("ops1", "ops", "ops-pass-123456"), entry("wh1", "warehouse", "wh-pass-1234567")]))
    import api
    import ratelimit
    api.operator_failures = ratelimit.FailureLimiter(5, 900, 900)
    api.staff_user_failures = ratelimit.FailureLimiter(20, 900, 900)
    api.reset_limits()
    api.app.dependency_overrides[api.get_llm] = lambda: FakeLLM([AssistantTurn(text="ok")] * 5)
    with TestClient(api.app) as c:
        yield c
    api.app.dependency_overrides.clear()


def tok(c, u, p):
    r = c.post("/auth/staff-login", json={"username": u, "password": p})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_the_default_admin_comes_from_the_environment_and_a_wrong_password_fails(client):
    r = client.post("/auth/staff-login", json={"username": "admin", "password": "default-admin-pass-1"})
    assert r.status_code == 200 and r.json()["role"] == "admin", r.text
    assert client.post("/auth/staff-login", json={"username": "admin", "password": "wrong-wrong-wrong"}).status_code == 401


def test_a_short_or_unset_admin_password_never_logs_in(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "short")
    assert client.post("/auth/staff-login", json={"username": "admin", "password": "short"}).status_code == 401
    monkeypatch.delenv("ADMIN_PASSWORD")
    assert client.post("/auth/staff-login", json={"username": "admin", "password": ""}).status_code in (401, 422)


def test_only_admin_reaches_the_data_screen(client):
    for who in (tok(client, "ops1", "ops-pass-123456"), tok(client, "wh1", "wh-pass-1234567")):
        assert client.get("/admin/overview", headers=who).status_code == 403
        assert client.get("/admin/tables/drivers", headers=who).status_code == 403
    assert client.get("/admin/overview").status_code == 401


def test_every_listed_table_and_view_can_be_browsed(client):
    a = tok(client, "admin", "default-admin-pass-1")
    ov = client.get("/admin/overview", headers=a).json()
    assert len(ov["tables"]) == len(cms.TABLES) == 24 and "Appointments by status" in ov["breakdowns"]
    for t in ov["tables"]:
        r = client.get(f"/admin/tables/{t['name']}", headers=a)
        assert r.status_code == 200 and r.json()["total"] == t["rows"], t["name"]
    assert client.get("/admin/tables/sqlite_master", headers=a).status_code == 404
    assert client.get("/admin/tables/drivers?q=DRV012", headers=a).json()["total"] == 1


def test_edit_changes_a_contact_field_and_audits_it_masked(client, tmp_path):
    a = tok(client, "admin", "default-admin-pass-1")
    old = client.get("/admin/tables/drivers?q=DRV012", headers=a).json()
    cols = old["columns"]; row = old["rows"][0]; phone = row[cols.index("phone")]
    r = client.patch("/admin/tables/drivers/rows/DRV012", json={"column": "phone", "old": phone, "new": "+91 99999 11111"}, headers=a)
    assert r.status_code == 200
    conn = db.connect(); assert conn.execute("SELECT phone FROM drivers WHERE driver_id='DRV012'").fetchone()[0] == "+91 99999 11111"; conn.close()
    line = json.loads((tmp_path / "admin_audit.jsonl").read_text().splitlines()[-1])
    assert line["who"] == "admin" and line["new"] == "***1111" and phone[-4:] in line["old"] and "99999" not in json.dumps(line)
    assert client.get("/admin/audit", headers=a).json()["entries"][0]["column"] == "phone"


def test_a_stale_edit_is_refused_and_changes_nothing(client):
    a = tok(client, "admin", "default-admin-pass-1")
    r = client.patch("/admin/tables/drivers/rows/DRV012", json={"column": "home_base_city", "old": "somewhere-else", "new": "Pune"}, headers=a)
    assert r.status_code == 409 and r.json()["ok"] is False


@pytest.mark.parametrize("table,key,column", [("appointments", "APT1001", "appointment_status"), ("appointment_slots", "SLT1", "slot_status"), ("drivers", "DRV012", "driver_status"),
                                              ("v_latest_eta", "x", "eta_note"), ("shipments", "SHP1012", "current_status")])
def test_capacity_and_status_columns_and_views_are_read_only(client, table, key, column):
    a = tok(client, "admin", "default-admin-pass-1")
    r = client.patch(f"/admin/tables/{table}/rows/{key}", json={"column": column, "old": None, "new": "X"}, headers=a)
    assert r.status_code in (403, 404)


def test_invalid_values_are_rejected(client):
    a = tok(client, "admin", "default-admin-pass-1")
    assert client.patch("/admin/tables/drivers/rows/DRV012", json={"column": "phone", "old": "x", "new": "not a phone"}, headers=a).status_code == 422
