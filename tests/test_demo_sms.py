"""Simulated SMS: /auth/request-code returns the login code only when SETUHAUL_DEMO_SMS=on, never reveals which phones are drivers, is rate limited. Zero paid API calls."""
import pytest
from fastapi.testclient import TestClient

import db
from llm import AssistantTurn, FakeLLM

SECRET = "unit-test-secret-0123456789"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_SECRET", SECRET)
    monkeypatch.setenv("WAREHOUSE_SECRET", "unit-test-warehouse-0123456789")
    monkeypatch.setenv("OPS_SECRET", "unit-test-ops-secret-0123456789")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "sms.db"))
    monkeypatch.setenv("SETUHAUL_DEMO_START", "2026-08-04T10:15:00+05:30")
    import api
    api.reset_limits()
    api.app.dependency_overrides[api.get_llm] = lambda: FakeLLM([AssistantTurn(text="ok")] * 5)
    with TestClient(api.app) as c:
        yield c
    api.app.dependency_overrides.clear()


def phone(driver="DRV012"):
    conn = db.connect()
    p = conn.execute("SELECT phone FROM drivers WHERE driver_id=?", (driver,)).fetchone()[0]
    conn.close()
    return p


def test_off_by_default_the_endpoint_does_not_exist_for_clients(client):
    assert client.post("/auth/request-code", json={"phone": phone()}).status_code == 404


def test_on_the_returned_code_logs_the_driver_in(client, monkeypatch):
    monkeypatch.setenv("SETUHAUL_DEMO_SMS", "on")
    r = client.post("/auth/request-code", json={"phone": phone()})
    assert r.status_code == 200 and len(r.json()["demo_code"]) == 6
    assert client.post("/auth/login", json={"phone": phone(), "code": r.json()["demo_code"]}).status_code == 200


def test_an_unknown_phone_looks_the_same_but_its_code_never_logs_in(client, monkeypatch):
    monkeypatch.setenv("SETUHAUL_DEMO_SMS", "on")
    r = client.post("/auth/request-code", json={"phone": "+91 90000 00000"})
    assert r.status_code == 200 and set(r.json()) == {"sent", "demo_code", "valid_minutes"} and len(r.json()["demo_code"]) == 6
    assert client.post("/auth/login", json={"phone": "+91 90000 00000", "code": r.json()["demo_code"]}).status_code == 401


def test_requests_are_rate_limited_per_phone(client, monkeypatch):
    monkeypatch.setenv("SETUHAUL_DEMO_SMS", "on")
    codes = [client.post("/auth/request-code", json={"phone": phone()}).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
