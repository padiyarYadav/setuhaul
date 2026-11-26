"""Staff login: username + password from STAFF_ACCOUNTS (salted scrypt hashes), roles, and the admin hierarchy. Zero paid API calls."""
import pytest
from fastapi.testclient import TestClient

import auth
from llm import AssistantTurn, FakeLLM

SECRET = "unit-test-secret-0123456789"


def entry(user, role, pw):
    salt, digest = auth.hash_password(pw)
    return f"{user}:{role}:{salt}:{digest}"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_SECRET", SECRET)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "staff.db"))
    monkeypatch.setenv("SETUHAUL_DEMO_START", "2026-08-04T10:15:00+05:30")
    monkeypatch.setenv("STAFF_ACCOUNTS", ",".join([entry("admin", "admin", "admin-pass-123456"), entry("ops1", "ops", "ops-pass-123456"), entry("wh1", "warehouse", "wh-pass-1234567")]))
    import api
    import ratelimit
    api.operator_failures = ratelimit.FailureLimiter(5, 900, 900)   # earlier tests swap this module attribute for a fake-clock one and leave it
    api.staff_user_failures = ratelimit.FailureLimiter(20, 900, 900)
    api.reset_limits()
    api.app.dependency_overrides[api.get_llm] = lambda: FakeLLM([AssistantTurn(text="ok")] * 5)
    with TestClient(api.app) as c:
        yield c
    api.app.dependency_overrides.clear()


def login(c, user, pw):
    return c.post("/auth/staff-login", json={"username": user, "password": pw})


def hdr(c, user, pw):
    return {"Authorization": "Bearer " + login(c, user, pw).json()["token"]}


def test_each_account_gets_its_role(client):
    assert [login(client, u, p).json()["role"] for u, p in (("admin", "admin-pass-123456"), ("ops1", "ops-pass-123456"), ("wh1", "wh-pass-1234567"))] == ["admin", "ops", "warehouse"]


def test_wrong_password_unknown_user_and_no_accounts_all_get_the_same_401(client, monkeypatch):
    assert login(client, "ops1", "nope").status_code == 401
    assert login(client, "ghost", "ops-pass-123456").status_code == 401
    monkeypatch.delenv("STAFF_ACCOUNTS")
    assert login(client, "ops1", "ops-pass-123456").status_code == 401


def test_admin_passes_every_role_check_ops_and_warehouse_stay_separate(client):
    admin, ops, wh = hdr(client, "admin", "admin-pass-123456"), hdr(client, "ops1", "ops-pass-123456"), hdr(client, "wh1", "wh-pass-1234567")
    assert client.get("/ops/handoffs", headers=admin).status_code == 200
    assert client.get("/warehouse/requests", headers=admin).status_code == 200
    assert client.get("/ops/handoffs", headers=ops).status_code == 200
    assert client.get("/ops/handoffs", headers=wh).status_code == 403          # warehouse never reaches ops screens
    assert client.post("/warehouse/requests/APT1/confirm", json={}, headers=ops).status_code == 403   # ops cannot confirm; admin passes the role check
    assert client.post("/warehouse/requests/APT1/confirm", json={}, headers=admin).status_code != 403


def test_a_driver_token_is_never_admin(client):
    driver = {"Authorization": "Bearer " + auth.issue_token("DRV012", SECRET, 1_900_000_000 - 10, 3600, session_id="abc")}
    assert client.get("/ops/handoffs", headers=driver).status_code in (401, 403)


def test_failures_lock_the_username_and_a_malformed_entry_is_ignored(client):
    for _ in range(5):
        login(client, "ops1", "wrong")
    assert login(client, "ops1", "ops-pass-123456").status_code == 429
    assert auth.parse_accounts("bad,x:ops:zz:yy,u:root:00:" + "0" * 64) == {}
