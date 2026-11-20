"""Item 3: ops and warehouse screens, logs and traces never carry a full phone number. Regex, not Presidio: the numbers here are Indian mobiles and
landlines with a fixed shape, the patterns already guard ids and times (tests/test_llm_openrouter.py), there is no new dependency and no model download.
Presidio would add free-text NAMES (not covered: phase two). Zero paid API calls."""
import logging

import redact
import auth
import db
import time
from fastapi.testclient import TestClient
import pytest

PHONE = "+91-9000010012"
DIGITS = "9000010012"


@pytest.mark.parametrize("raw,masked", [("+91-9000010012", "******0012"), ("9000010012", "******0012"), ("+91 90000 10012", "******0012"), (None, None), ("12", "******")])
def test_mask_phone_keeps_the_last_four_digits(raw, masked):
    assert redact.mask_phone(raw) == masked


def test_mask_in_free_text_and_nested_data_but_not_ids_or_times():
    obj = {"driver_phone": PHONE, "summary": f"Call driver on {PHONE} or +91 90000 10012 about SHP1012 at 2026-08-04T10:15", "record": [{"note": "9000010012", "alt": "call 9000 010 012 or 90000-10012"}]}
    out = redact.mask_phones_obj(obj)
    blob = str(out)
    assert "9000 010 012" not in blob and DIGITS not in blob and "90000 10012" not in blob and "9000010012" not in blob.replace("******0012", "")
    assert "SHP1012" in blob and "2026-08-04T10:15" in blob and out["driver_phone"] == "******0012"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_SECRET", "unit-test-secret-0123456789")
    monkeypatch.setenv("WAREHOUSE_SECRET", "warehouse-secret-0123456789")
    monkeypatch.setenv("OPS_SECRET", "ops-secret-abcdefghij0123456")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "vol.db"))
    import api
    api.reset_limits()
    with TestClient(api.app) as c:
        yield c


def test_no_ops_or_warehouse_response_and_no_log_line_has_the_unmasked_number(client, caplog):
    import service, tools, chat_store
    from datetime import datetime
    conn = db.connect()
    drv = "DRV012"
    assert DIGITS in conn.execute("SELECT phone FROM drivers WHERE driver_id=?", (drv,)).fetchone()[0].replace("-", "")
    now = datetime.fromisoformat("2026-08-04T10:15:00+05:30")
    c = tools.ToolContext(conn=conn, driver_id=drv, now=now, thread_id=chat_store.open_thread(conn, drv, now), message_id="M1")
    tools.call_tool(c, "escalate_to_human", {"shipment_id": "SHP1012", "reason_code": "SAFETY", "summary": f"driver says call me on {PHONE}"})
    conn.close()
    caplog.set_level(logging.DEBUG)
    ops = client.post("/auth/operator-login", json={"role": "ops", "secret": "ops-secret-abcdefghij0123456"}).json()["token"]
    wh = client.post("/auth/operator-login", json={"role": "warehouse", "secret": "warehouse-secret-0123456789"}).json()["token"]
    bodies = []
    listing = client.get("/ops/handoffs", headers={"Authorization": f"Bearer {ops}"})
    bodies.append(listing.text)
    for h in listing.json()["handoffs"]:
        bodies.append(client.get(f"/ops/handoffs/{h['handoff_id']}", headers={"Authorization": f"Bearer {ops}"}).text)
    bodies.append(client.get("/warehouse/requests", headers={"Authorization": f"Bearer {wh}"}).text)
    for b in bodies:
        assert DIGITS not in b.replace("-", "").replace(" ", ""), b[:200]
    assert any("******0012" in b for b in bodies)                                   # the masked form IS there, so the test would notice a missing field
    assert DIGITS not in caplog.text.replace("-", "").replace(" ", "")
