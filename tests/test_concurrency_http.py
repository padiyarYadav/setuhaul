"""Item 6 (decision 13): N drivers go for ONE slot at the same moment through the real HTTP route /chat (tools, capacity layer and database underneath).
Exactly one wins; the others are refused in the conversation, never with a server error; the database holds one live hold. The model is a stateless
script (each driver says 'SHPxxxx Option k' and the script calls hold_option), so there is no paid call. Complements tests/test_integrity.py (capacity layer)."""
import re
import threading
import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

import auth
import chat_store
import db
import tools
from llm import AssistantTurn, ToolCall

SECRET = "unit-test-secret-0123456789"
RACERS = ["SHP1003", "SHP1004", "SHP1006", "SHP1007", "SHP1012", "SHP1013", "SHP1014", "SHP1017"]


class RaceLLM:
    """Stateless: safe to share between threads. First call of a turn -> hold_option; after the tool result -> a fixed sentence."""
    def complete(self, messages, tools):
        if any(m["role"] == "tool" for m in messages):
            return AssistantTurn(text="Done.")
        said = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        ship, num = re.search(r"(SHP\d+) Option (\d)", said).groups()
        return AssistantTurn(tool_calls=(ToolCall(id="c1", name="hold_option", args={"shipment_id": ship, "option_number": int(num)}),))


@pytest.fixture(params=["off", "on"], ids=["reconcile-off", "reconcile-on"])
def api_client(tmp_path, monkeypatch, request):
    monkeypatch.setenv("SETUHAUL_RECONCILE", request.param)   # 'on': the bad-data sweep (rules a, b, c) runs inside the same requests that race for the slot
    monkeypatch.setenv("AUTH_SECRET", SECRET)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "race.db"))
    monkeypatch.setenv("SETUHAUL_DEMO_START", "2026-08-04T10:15:00+05:30")   # the seed is a snapshot of 4 Aug 2026
    import api
    api.reset_limits()
    api.app.dependency_overrides[api.get_llm] = lambda: RaceLLM()
    with TestClient(api.app) as c:
        yield c
    api.app.dependency_overrides.clear()


def test_n_parallel_chat_requests_for_one_slot_one_winner_no_server_errors(api_client):
    conn = db.connect()
    now = datetime.fromisoformat("2026-08-04T10:15:00+05:30")
    offered, target = {}, None
    for ship in RACERS:                                              # setup, one at a time: every driver is shown the same later options
        drv = conn.execute("SELECT driver_id FROM shipments WHERE shipment_id=?", (ship,)).fetchone()[0]
        c = tools.ToolContext(conn=conn, driver_id=drv, now=now, thread_id=chat_store.open_thread(conn, drv, now), message_id=f"S-{ship}", user_text="I will reach by 11:00")
        tools.call_tool(c, "declare_eta", {"shipment_id": ship, "stated_eta": "11:00", "latest_finish": "21:00"})
        r = tools.call_tool(c, "list_options", {"shipment_id": ship})
        offered[ship] = {(o["dock"], o["start"]): o["number"] for o in r.get("options", [])}
    common = set.intersection(*(set(v) for v in offered.values() if v))
    assert common, "the racers share no option: pick other shipments"
    target = sorted(common)[0]
    racers = [s for s in RACERS if offered[s]]
    assert len(racers) >= 6
    drivers = {s: conn.execute("SELECT driver_id FROM shipments WHERE shipment_id=?", (s,)).fetchone()[0] for s in racers}
    conn.close()

    barrier, results, errors = threading.Barrier(len(racers), timeout=15), {}, []

    def go(ship):
        tok = auth.issue_token(drivers[ship], SECRET, int(time.time()), 3600)
        try:
            barrier.wait()
            r = api_client.post("/chat", json={"message": f"{ship} Option {offered[ship][target]}", "external_message_id": f"race-{ship}"},
                                headers={"Authorization": f"Bearer {tok}"})
            results[ship] = (r.status_code, r.json())
        except BaseException as e:  # noqa: BLE001
            errors.append(repr(e))

    ts = [threading.Thread(target=go, args=(s,)) for s in racers]
    [t.start() for t in ts]
    [t.join(timeout=60) for t in ts]
    assert not errors, errors
    assert len(results) == len(racers)
    assert all(code == 200 for code, _ in results.values()), {s: c for s, (c, _) in results.items()}      # no unique-index violation became a 500
    assert all(body["status"] == "ok" and body["tools"] == ["hold_option"] for _, body in results.values())
    c = db.connect()
    live = c.execute("SELECT shipment_id FROM slot_holds h JOIN appointment_slots s ON s.slot_id=h.slot_id JOIN docks d ON d.dock_id=s.dock_id "
                     "WHERE h.hold_status='HELD' AND d.dock_code=? AND s.slot_start_ts=?", (target[0], target[1])).fetchall()
    assert len(live) == 1, ([r[0] for r in live], target, {k: v for k, v in list(results.items())[:3]})                                                           # exactly one winner on the contested slot
    winners = {body["hold"]["shipment_id"] for _, body in results.values() if body["hold"] and body["hold"]["dock"] == target[0] and body["hold"]["start"] == target[1][11:16]}
    assert winners == {live[0][0]}, (live[0][0], target, results[live[0][0]][1].get('hold'), results[live[0][0]][1].get('options'), [tuple(r) for r in c.execute("SELECT hold_id, hold_status, created_at, hold_expires_at FROM slot_holds WHERE shipment_id=?", (live[0][0],))], [tuple(r) for r in c.execute("SELECT shipment_id FROM chat_threads WHERE driver_id=?", (drivers[live[0][0]],))])                                                                          # and the screen state agrees: only the winner is shown a hold on it
    doubles = c.execute("SELECT count(*) FROM (SELECT slot_id FROM slot_holds WHERE hold_status='HELD' GROUP BY slot_id HAVING count(*)>1)").fetchone()[0]
    assert doubles == 0
    print(f"RACE-SUMMARY requests={len(racers)} winners={len(live)} double_bookings={doubles} server_errors={sum(1 for code, _ in results.values() if code >= 500)}")   # read by scripts/integrity_report.py (run with -s)
    c.close()
