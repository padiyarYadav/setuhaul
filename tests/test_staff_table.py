"""Staff users created from the Data screen: stored hashed, admin only, disable / reset, never leaked, survive a demo reset. Zero paid API calls."""
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import auth
import db
from llm import AssistantTurn, FakeLLM

SECRET = "unit-test-secret-0123456789"
ADMIN_PW = "default-admin-pass-1"
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_SECRET", SECRET)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "st.db"))
    monkeypatch.setenv("SETUHAUL_DEMO_START", "2026-08-04T10:15:00+05:30")
    monkeypatch.setenv("ADMIN_PASSWORD", ADMIN_PW)
    import api
    import ratelimit
    api.operator_failures = ratelimit.FailureLimiter(5, 900, 900)
    api.staff_user_failures = ratelimit.FailureLimiter(20, 900, 900)
    api.reset_limits()
    api.app.dependency_overrides[api.get_llm] = lambda: FakeLLM([AssistantTurn(text="ok")] * 5)
    with TestClient(api.app) as c:
        yield c
    api.app.dependency_overrides.clear()


def login(c, u, p):
    return c.post("/auth/staff-login", json={"username": u, "password": p})


def admin(c):
    return {"Authorization": "Bearer " + login(c, "admin", ADMIN_PW).json()["token"]}


def add(c, name="wh1", role="warehouse", pw="warehouse-pass-1234"):
    return c.post("/admin/staff", json={"username": name, "role": role, "password": pw}, headers=admin(c))


def test_a_created_user_logs_in_with_their_role_and_the_hash_is_never_returned(client):
    assert add(client).status_code == 200
    assert login(client, "wh1", "warehouse-pass-1234").json()["role"] == "warehouse"
    listing = client.get("/admin/staff", headers=admin(client))
    assert listing.json()["users"][0]["last_login_at"] and "hash" not in listing.text and "salt" not in listing.text
    names = [t["name"] for t in client.get("/admin/overview", headers=admin(client)).json()["tables"]]
    assert "staff_users" not in names and client.get("/admin/tables/staff_users", headers=admin(client)).status_code == 404
    conn = db.connect(); stored = conn.execute("SELECT password_hash FROM staff_users").fetchone()[0]; conn.close()
    assert "warehouse-pass-1234" not in stored and len(stored) == 64


def test_only_admin_can_manage_users(client):
    add(client, "ops1", "ops", "ops-pass-123456789")
    ops = {"Authorization": "Bearer " + login(client, "ops1", "ops-pass-123456789").json()["token"]}
    assert client.get("/admin/staff", headers=ops).status_code == 403
    assert client.post("/admin/staff", json={"username": "x", "role": "admin", "password": "x" * 14}, headers=ops).status_code == 403
    assert client.get("/admin/staff").status_code == 401


def test_validation_duplicates_and_the_reserved_name(client):
    assert add(client, "bad name!").status_code == 422
    assert add(client, "a", "superuser").status_code == 422
    assert add(client, "a", "ops", "short").status_code == 422
    assert add(client, "admin", "ops").status_code == 409            # the default admin's name is reserved
    assert add(client).status_code == 200 and add(client).status_code == 409


def test_disable_blocks_new_logins_and_enable_restores_them(client):
    add(client)
    a = admin(client)
    assert client.patch("/admin/staff/wh1", json={"active": False}, headers=a).status_code == 200
    assert login(client, "wh1", "warehouse-pass-1234").status_code == 401
    client.patch("/admin/staff/wh1", json={"active": True}, headers=a)
    assert login(client, "wh1", "warehouse-pass-1234").status_code == 200


def test_reset_password_replaces_the_old_one(client):
    add(client)
    assert client.patch("/admin/staff/wh1", json={"password": "a-brand-new-password"}, headers=admin(client)).status_code == 200
    assert login(client, "wh1", "warehouse-pass-1234").status_code == 401
    assert login(client, "wh1", "a-brand-new-password").status_code == 200
    assert client.patch("/admin/staff/wh1", json={"password": "short"}, headers=admin(client)).status_code == 422


def test_a_table_user_cannot_disable_themselves_and_a_disabled_user_does_not_fall_back_to_the_env_entry(client, monkeypatch):
    add(client, "boss", "admin", "boss-password-1234")
    boss = {"Authorization": "Bearer " + login(client, "boss", "boss-password-1234").json()["token"]}
    assert client.patch("/admin/staff/boss", json={"active": False}, headers=boss).status_code == 409
    salt, digest = auth.hash_password("env-password-1234")
    monkeypatch.setenv("STAFF_ACCOUNTS", f"wh1:ops:{salt}:{digest}")
    add(client)
    client.patch("/admin/staff/wh1", json={"active": False}, headers=admin(client))
    assert login(client, "wh1", "env-password-1234").status_code == 401


def test_the_default_admin_works_with_an_empty_staff_table_and_edits_are_audited(client, tmp_path):
    assert login(client, "admin", ADMIN_PW).status_code == 200
    add(client)
    assert "staff_users" in (tmp_path / "admin_audit.jsonl").read_text() and "warehouse-pass-1234" not in (tmp_path / "admin_audit.jsonl").read_text()


def test_staff_users_survive_a_demo_reset(client, tmp_path):
    add(client)
    sqlite3.connect(tmp_path / "st.db").close()
    r = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "reset_demo.py"), "--db", str(tmp_path / "st.db"), "--yes"], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0 and "Kept 1 staff login" in r.stdout, r.stdout + r.stderr
    conn = sqlite3.connect(tmp_path / "st.db")
    assert conn.execute("SELECT username FROM staff_users").fetchall() == [("wh1",)]
