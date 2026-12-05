"""Fleet map and position-based ETA: calculation, validation, API roles and rate limit, the cross-check feeding the ETA rule, and the boundary (no slot choice). Zero paid API calls."""
import re
import time
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import auth
import config
import db
import eta as etamod
import fleet
import redact
import tools
import chat_store
from conftest import NOW
from llm import AssistantTurn, FakeLLM

ROOT = Path(__file__).resolve().parent.parent
SECRET = "unit-test-secret-0123456789"
WH, OPS = "warehouse-secret-0123456789", "ops-secret-0123456789ab"


# ---- calculation --------------------------------------------------------------------------------------------------------------
def test_haversine_known_distances():
    assert fleet.haversine_km(26.9124, 75.7873, 26.9124, 75.7873) == 0
    assert 205 < fleet.haversine_km(26.9124, 75.7873, 28.4595, 77.0266) < 215            # Jaipur to Gurugram, about 210 km straight
    assert fleet.haversine_km(0, 0, 0, 180) == pytest.approx(20015.1, rel=0.01)           # half the earth


def _insert(conn, driver, lat, lon, at, source="DRIVER_SHARED"):
    fleet.store(conn, driver, lat, lon, at, source)


def test_eta_by_position_and_mismatch_tag(conn):
    # a driver 90 km from Jaipur at 40 km/h arrives in 135 min; the declared ETA says "on time" (now)
    lat = 26.9124 + 90 / 111.0
    _insert(conn, "DRV012", lat, 75.7873, NOW)
    pos = fleet.latest_position(conn, "DRV012", NOW)
    pe = fleet.compute(pos, fleet.FACILITIES["FAC-JAI-01"], NOW, NOW, 45)
    assert 88 < pe.distance_km < 92
    assert abs((pe.eta_arrival - NOW).total_seconds() / 3600 - pe.distance_km / 40) < 0.01
    assert pe.gap_min == pytest.approx(135, abs=3) and pe.mismatch and pe.confidence == "LOW" and pe.fresh


def test_within_tolerance_is_high_and_stale_is_low(conn):
    near = 26.9124 + 20 / 111.0                               # 20 km: 30 min away
    _insert(conn, "DRV012", near, 75.7873, NOW)
    pos = fleet.latest_position(conn, "DRV012", NOW)
    ok = fleet.compute(pos, fleet.FACILITIES["FAC-JAI-01"], NOW + timedelta(minutes=25), NOW, 45)
    assert not ok.mismatch and ok.confidence == "HIGH"
    stale = fleet.compute(pos, fleet.FACILITIES["FAC-JAI-01"], NOW + timedelta(minutes=25), NOW + timedelta(minutes=30), 45)
    assert not stale.fresh and stale.confidence == "LOW" and not stale.mismatch


def test_mismatch_threshold_is_config(conn, monkeypatch):
    _insert(conn, "DRV012", 26.9124 + 20 / 111.0, 75.7873, NOW)
    pos = fleet.latest_position(conn, "DRV012", NOW)
    args = (pos, fleet.FACILITIES["FAC-JAI-01"], NOW + timedelta(minutes=15), NOW, 45)             # position says about +15 min
    assert not fleet.compute(*args).mismatch
    monkeypatch.setenv("SETUHAUL_ETA_MISMATCH_MIN", "10")
    assert fleet.compute(*args).mismatch


# ---- the revised-ETA rule ----------------------------------------------------------------------------------------------------------
def test_on_time_claim_but_90_km_away_is_flagged_and_corrected(conn):
    _insert(conn, "DRV012", 26.9124 + 90 / 111.0, 75.7873, NOW)
    est = etamod.EtaEstimate(NOW, "HIGH", "driver said on time", None, False)
    pc = fleet.position_check(conn, "DRV012", "SHP1012", NOW, NOW)
    out = etamod.apply_position(est, pc, NOW)
    assert out.confidence == "LOW" and out.mismatch and out.eta > NOW + timedelta(minutes=120)


def test_a_position_never_moves_an_eta_earlier():
    class PC:
        fresh, mismatch, gap_min, eta_arrival = True, True, -60, NOW
    late = NOW + timedelta(minutes=90)
    out = etamod.apply_position(etamod.EtaEstimate(late, "HIGH", "x", None, False), PC(), NOW)
    assert out.eta == late and out.mismatch and out.confidence == "LOW"


def test_no_position_changes_nothing():
    est = etamod.EtaEstimate(NOW, "HIGH", "x", None, False)
    assert etamod.apply_position(est, None, NOW) is est


def test_declare_eta_tool_reports_the_mismatch(conn):
    _insert(conn, "DRV012", 26.9124 + 90 / 111.0, 75.7873, NOW)
    ctx = tools.ToolContext(conn=conn, driver_id="DRV012", now=NOW, thread_id=chat_store.open_thread(conn, "DRV012", NOW), message_id="F1")
    out = tools.call_tool(ctx, "declare_eta", {"shipment_id": "SHP1012", "delay_minutes": 0}) if "declare_eta" in tools.TOOLS else {}
    if out:
        assert out.get("eta_mismatch") is True


# ---- validation of a shared position ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lat,lon,code", [(91, 75, "OUT_OF_RANGE"), (26, 181, "OUT_OF_RANGE"), (float("nan"), 75, "NOT_A_NUMBER"), (float("inf"), 75, "NOT_A_NUMBER")])
def test_validate_rejects_bad_numbers(conn, lat, lon, code):
    with pytest.raises(fleet.Rejected) as e:
        fleet.validate_shared(conn, "DRV012", lat, lon, NOW, NOW)
    assert e.value.code == code


def test_validate_rejects_stale_future_and_naive_timestamps(conn):
    for at, code in ((NOW - timedelta(minutes=config.position_max_age_min() + 1), "STALE"), (NOW + timedelta(minutes=5), "IN_THE_FUTURE"), (NOW.replace(tzinfo=None), "NO_TIMEZONE")):
        with pytest.raises(fleet.Rejected) as e:
            fleet.validate_shared(conn, "DRV012", 26.9, 75.8, at, NOW)
        assert e.value.code == code


def test_speed_jump_rule(conn):
    _insert(conn, "DRV012", 26.9, 75.8, NOW - timedelta(minutes=10))
    with pytest.raises(fleet.Rejected) as e:
        fleet.validate_shared(conn, "DRV012", 27.2, 75.8, NOW, NOW)                       # about 33 km in 10 min = 200 km/h, over the 120 limit
    assert e.value.code == "SPEED_JUMP"
    fleet.validate_shared(conn, "DRV012", 27.0, 75.8, NOW, NOW)                           # about 11 km in 10 min = 67 km/h: accepted


def test_an_older_point_somewhere_else_is_refused(conn):
    _insert(conn, "DRV012", 26.9, 75.8, NOW)
    with pytest.raises(fleet.Rejected) as e:
        fleet.validate_shared(conn, "DRV012", 27.5, 75.8, NOW - timedelta(minutes=1), NOW)
    assert e.value.code == "OLDER_THAN_LAST"


def test_only_the_latest_n_points_are_kept(conn, monkeypatch):
    monkeypatch.setenv("SETUHAUL_POSITIONS_KEEP", "3")
    for i in range(7):
        _insert(conn, "DRV012", 26.9 + i * 0.001, 75.8, NOW - timedelta(minutes=10 - i))
    rows = conn.execute("SELECT recorded_at FROM driver_positions WHERE driver_id='DRV012' ORDER BY recorded_at").fetchall()
    assert len(rows) == 3 and rows[-1][0] == db.iso(NOW - timedelta(minutes=4))


def test_log_rounding_is_two_decimals():
    assert fleet.log_round(26.912345) == 26.91


# ---- simulator ---------------------------------------------------------------------------------------------------------------------
def test_simulator_is_deterministic_idempotent_and_labelled(conn):
    assert fleet.simulate(conn, NOW) > 0 and fleet.simulate(conn, NOW) == 0
    first = [tuple(r) for r in conn.execute("SELECT driver_id, lat, lon FROM driver_positions ORDER BY driver_id")]
    assert {r[0] for r in conn.execute("SELECT source FROM driver_positions")} == {"SIMULATED"}
    conn.execute("DELETE FROM driver_positions")
    fleet.simulate(conn, NOW)
    assert first == [tuple(r) for r in conn.execute("SELECT driver_id, lat, lon FROM driver_positions ORDER BY driver_id")]


def test_simulator_tracks_one_point_per_driver_on_active_trips(conn):
    fleet.simulate(conn, NOW)
    drivers = [r[0] for r in conn.execute("SELECT driver_id FROM driver_positions")]
    assert len(drivers) == len(set(drivers))
    st = list(config.active_trip_statuses())
    ok = {r[0] for r in conn.execute(f"SELECT driver_id FROM shipments WHERE current_status IN ({','.join('?' * len(st))})", st)}
    assert set(drivers) <= ok


def test_a_fresh_shared_position_beats_the_simulator(conn):
    fleet.simulate(conn, NOW)
    d = conn.execute("SELECT driver_id FROM driver_positions LIMIT 1").fetchone()[0]
    _insert(conn, d, 27.0, 75.9, NOW + timedelta(minutes=1))
    fleet.simulate(conn, NOW + timedelta(minutes=2))
    assert fleet.latest_position(conn, d, NOW + timedelta(minutes=2))["source"] == "DRIVER_SHARED"


def test_snapshot_masks_phones_and_lists_only_trips_in_progress(conn):
    fleet.simulate(conn, NOW)
    snap = fleet.snapshot(conn, NOW)
    assert snap["simulated"] and snap["stats"]["tracked"] == len(snap["drivers"]) > 0
    raw = {r[0] for r in conn.execute("SELECT phone FROM drivers") if r[0]}
    assert not any(p in str(snap) for p in raw)
    assert snap["stats"]["mismatch"] == sum(1 for d in snap["drivers"] if d["mismatch"])
    assert all(d["status"] in config.active_trip_statuses() for d in snap["drivers"])


def test_fleet_never_selects_slots():
    for mod in ("scheduler.py", "capacity.py", "solver.py", "priority.py"):
        assert not re.search(r"^\s*(import fleet|from fleet)", (ROOT / mod).read_text(), re.M), mod


def test_migration_is_idempotent(conn):
    sql = (ROOT / "sql" / "003_driver_positions.sql").read_text()
    conn.executescript(sql)
    conn.executescript(sql)                                                               # applied twice: no error, one table
    assert conn.execute("SELECT count(*) FROM sqlite_master WHERE name='driver_positions'").fetchone()[0] == 1


# ---- API ----------------------------------------------------------------------------------------------------------------------------
@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "vol" / "x.db"))
    monkeypatch.setenv("SETUHAUL_SIMULATE_POSITIONS", "on")
    for k, v in (("AUTH_SECRET", SECRET), ("WAREHOUSE_SECRET", WH), ("OPS_SECRET", OPS), ("SETUHAUL_DEMO_START", "2026-08-04T10:15:00+05:30")):
        monkeypatch.setenv(k, v)
    import api
    api.app.dependency_overrides[api.get_llm] = lambda: FakeLLM([AssistantTurn(text="hi")] * 5)
    with TestClient(api.app) as c:
        yield c
    api.app.dependency_overrides.clear()


def drv(driver="DRV012"):
    return {"Authorization": f"Bearer {auth.issue_token(driver, SECRET, int(time.time()), 600)}"}


def role(r):
    return {"Authorization": f"Bearer {auth.issue_role_token(r, r + '-1', SECRET, int(time.time()), 600)}"}


def test_fleet_endpoint_is_ops_only(client):
    assert client.get("/ops/fleet").status_code == 401
    assert client.get("/ops/fleet", headers=drv()).status_code == 403
    assert client.get("/ops/fleet", headers=role("warehouse")).status_code == 403
    r = client.get("/ops/fleet", headers=role("ops"))
    assert r.status_code == 200 and r.json()["simulated"] and r.json()["stats"]["tracked"] > 0


def test_fleet_response_has_masked_phones_only(client):
    body = client.get("/ops/fleet", headers=role("ops")).text
    c = db.connect()
    raw = [r[0] for r in c.execute("SELECT phone FROM drivers") if r[0]]
    c.close()
    assert not any(p in body for p in raw)


def test_driver_position_needs_a_driver_token_and_validates(client):
    assert client.post("/driver/position", json={"lat": 26.9, "lon": 75.8}).status_code == 401
    assert client.post("/driver/position", json={"lat": 26.9, "lon": 75.8}, headers=role("ops")).status_code in (401, 403)
    assert client.post("/driver/position", json={"lat": 95, "lon": 75.8}, headers=drv()).status_code == 422
    assert client.post("/driver/position", json={"lat": 26.9, "lon": 75.8, "driver_id": "DRV001"}, headers=drv()).status_code == 422
    assert client.post("/driver/position", json={"lat": "x", "lon": 75.8}, headers=drv()).status_code == 422


def test_driver_position_is_stored_for_the_token_owner_only(client):
    assert client.post("/driver/position", json={"lat": 26.9, "lon": 75.8}, headers=drv("DRV012")).status_code == 200
    c = db.connect()
    rows = [tuple(x) for x in c.execute("SELECT driver_id, source FROM driver_positions")]
    c.close()
    assert rows == [("DRV012", "DRIVER_SHARED")]


def test_driver_position_speed_jump_and_stale_are_422(client):
    assert client.post("/driver/position", json={"lat": 26.9, "lon": 75.8}, headers=drv()).status_code == 200
    r = client.post("/driver/position", json={"lat": 28.5, "lon": 75.8}, headers=drv())
    assert r.status_code == 422 and "position refused" in r.json()["detail"]
    r = client.post("/driver/position", json={"lat": 26.9, "lon": 75.8, "recorded_at": "2026-08-04T04:00:00+05:30"}, headers=drv())
    assert r.status_code == 422 and "STALE" in r.json()["detail"]


def test_driver_position_is_rate_limited(client):
    codes = [client.post("/driver/position", json={"lat": 26.9, "lon": 75.8}, headers=drv()).status_code for _ in range(9)]
    assert 429 in codes and codes.count(200) <= 6


def test_positions_are_not_logged_exactly(client, caplog):
    import logging
    with caplog.at_level(logging.INFO):
        client.post("/driver/position", json={"lat": 26.912345, "lon": 75.787654}, headers=drv())
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "26.912345" not in text and "75.787654" not in text


def test_csp_allows_only_the_tile_host_for_images(client):
    csp = client.get("/app").headers["content-security-policy"]
    assert "img-src 'self' data: https://tile.openstreetmap.org" in csp and "'unsafe-inline'" not in csp and "script-src 'self'" in csp


def test_a_driver_without_a_trip_in_progress_cannot_share_a_position(client):
    c = db.connect()
    c.execute("UPDATE shipments SET current_status='COMPLETED' WHERE driver_id='DRV012'")
    c.close()
    assert client.post("/driver/position", json={"lat": 26.9, "lon": 75.8}, headers=drv("DRV012")).status_code in (401, 403)


def test_the_three_groups_are_exclusive_and_add_up(conn):
    fleet.simulate(conn, NOW)
    s = fleet.snapshot(conn, NOW)["stats"]
    assert s["on_time"] + s["late"] + s["mismatch"] == s["tracked"]


def test_snapshot_gives_arrival_times_without_the_buffers(conn):
    fleet.simulate(conn, NOW)
    d = next(x for x in fleet.snapshot(conn, NOW)["drivers"] if x["has_position"])
    from datetime import datetime as _dt
    buf = timedelta(minutes=d["buffers"]["gate_entry_min"] + d["buffers"]["unload_min"])
    assert _dt.fromisoformat(d["eta_position"]) - _dt.fromisoformat(d["arrival_position"]) == buf
    assert _dt.fromisoformat(d["eta_declared"]) - _dt.fromisoformat(d["arrival_declared"]) == buf      # the same clamp and the same buffers on both sides


def test_static_files_are_always_revalidated(client):
    for path in ("/app/static/styles.css", "/app/static/app.js"):
        r = client.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache" and r.headers.get("etag")


# ---- what the driver is told (fixes from the manual test) ----------------------------------------------------------------------------
def _ctx(conn, mid="P1", driver="DRV012"):
    return tools.ToolContext(conn=conn, driver_id=driver, now=NOW, thread_id=chat_store.open_thread(conn, driver, NOW), message_id=mid, user_text="I am arriving on time, no changes needed")


def test_on_time_claim_with_a_far_position_tells_the_driver_why(conn):
    _insert(conn, "DRV012", 26.9124 + 90 / 111.0, 75.7873, NOW)
    out = tools.call_tool(_ctx(conn), "declare_eta", {"shipment_id": "SHP1012", "delay_minutes": 0})
    note = " ".join(out.get("must_tell_driver", []))
    assert out["recorded"] and out["eta_mismatch"] and "tracking shows you about 90 km" in note and "not " in note and "tell me your real arrival time" in note


def test_the_corrected_eta_is_not_labelled_as_what_the_driver_declared(conn):
    import status
    _insert(conn, "DRV012", 26.9124 + 90 / 111.0, 75.7873, NOW)
    tools.call_tool(_ctx(conn), "declare_eta", {"shipment_id": "SHP1012", "delay_minutes": 0})
    line = status.shipment_status(conn, "DRV012", "SHP1012", NOW, "T")[-1]
    assert "tracked position" in line and "driver declared" not in line


def test_options_after_a_position_correction_say_where_they_start(conn):
    _insert(conn, "DRV012", 26.9124 + 90 / 111.0, 75.7873, NOW)
    tools.call_tool(_ctx(conn), "declare_eta", {"shipment_id": "SHP1012", "delay_minutes": 0})
    out = tools.call_tool(_ctx(conn, "P2"), "list_options", {"shipment_id": "SHP1012"})
    msgs = out.get("must_tell_driver", [])
    assert any(("tracking estimates" in m) if out["options"] else ("no slot is available" in m.lower()) for m in msgs)


def test_a_confirmed_slot_and_an_older_open_case_do_not_contradict(conn):
    import status
    ctx = _ctx(conn)
    tools.call_tool(ctx, "escalate_to_human", {"shipment_id": "SHP1012", "reason_code": "NO_FEASIBLE_SLOT", "summary": "no slot"})
    conn.execute("UPDATE appointments SET is_current=0 WHERE shipment_id='SHP1012'")
    slot = conn.execute("SELECT slot_id FROM appointment_slots WHERE slot_id NOT IN (SELECT slot_id FROM appointments WHERE appointment_status IN ('CONFIRMED','PENDING_CONFIRMATION')) LIMIT 1").fetchone()[0]
    conn.execute("INSERT INTO appointments(appointment_id,shipment_id,slot_id,appointment_status,is_current,booked_at,booking_source,updated_at) VALUES ('APT-HLD-T1','SHP1012',?, 'CONFIRMED',1,?,'PLANNER',?)", (slot, db.iso(NOW + timedelta(minutes=5)), db.iso(NOW)))
    text = " ".join(status.shipment_status(conn, "DRV012", "SHP1012", NOW + timedelta(minutes=6), "T"))
    assert "is confirmed" in text and "no slot is promised" not in text and "slot above stands" in text


def test_driver_state_endpoint_is_driver_only_and_returns_the_hold(client):
    assert client.get("/driver/state").status_code == 401
    assert client.get("/driver/state", headers=role("ops")).status_code == 403
    r = client.get("/driver/state", headers=drv("DRV012"))
    assert r.status_code == 200 and r.json() == {"hold": None, "notices": []}


def test_driver_state_is_per_driver(client):
    import capacity as cap
    from conftest import free_slot
    c = db.connect()
    sh = c.execute("SELECT shipment_id FROM shipments WHERE driver_id='DRV012' AND current_status IN ('IN_TRANSIT','WAITING','IN_DOCK') LIMIT 1").fetchone()[0]
    cap.hold_slot(c, "DRV012", sh, free_slot(c), NOW, "k-state-1")
    c.close()
    mine = client.get("/driver/state", headers=drv("DRV012"))
    assert mine.status_code == 200 and mine.json()["hold"] and mine.json()["hold"]["state"] == "HELD"
    other = client.get("/driver/state", headers=drv("DRV001"))
    assert other.status_code in (200, 403) and (other.status_code == 403 or other.json() == {"hold": None, "notices": []})


def test_declare_eta_replay_writes_one_position_row(conn):
    _insert(conn, "DRV012", 26.9124 + 90 / 111.0, 75.7873, NOW)
    for _ in range(2):
        tools.call_tool(_ctx(conn), "declare_eta", {"shipment_id": "SHP1012", "delay_minutes": 0})
    n = conn.execute("SELECT count(*) FROM eta_updates WHERE shipment_id='SHP1012' AND note LIKE '[POSITION]%'").fetchone()[0]
    assert n == 1


# ---- the cross-check on an 'on time' claim, a status question and a Select click (found in the manual test) ----------------------------------------
def test_on_time_claim_gets_the_tracking_sentence_even_without_declare_eta(conn, monkeypatch):
    import service
    monkeypatch.setenv("SETUHAUL_SIMULATE_POSITIONS", "off")
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    out = service.handle_chat(conn, FakeLLM([AssistantTurn(text="You are currently expected to arrive on time.")]), "DRV012", "I am arriving on time, no changes needed", NOW, "ot-1")
    assert "Our tracking shows you about 13" in out["reply"] and "tracking suggests" in out["reply"] and "tell me" in out["reply"]
    eta = conn.execute("SELECT count(*) FROM eta_updates WHERE shipment_id='SHP1012' AND note LIKE '[POSITION]%'").fetchone()[0]
    assert eta == 0                                                            # only a claim or a delay moves the ETA on file, never this sentence


def test_status_mentions_the_tracking_gap(conn, monkeypatch):
    import status
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    assert any("Our tracking shows" in l for l in status.shipment_status(conn, "DRV012", "SHP1012", NOW, "T"))


def test_a_stale_simulated_position_is_refreshed_when_the_conversation_needs_it(conn, monkeypatch):
    monkeypatch.setenv("SETUHAUL_SIMULATE_POSITIONS", "on")
    assert fleet.ensure_driver_position(conn, "DRV012", NOW) is True
    assert fleet.ensure_driver_position(conn, "DRV012", NOW) is False                       # fresh: left alone
    assert fleet.ensure_driver_position(conn, "DRV012", NOW + timedelta(minutes=30)) is True    # 30 minutes later it is stale again


def test_option_pick_is_decided_by_code_not_the_model(conn):
    import service
    ctx = _ctx(conn, "PK1")
    tools.call_tool(ctx, "declare_eta", {"shipment_id": "SHP1012", "delay_minutes": 90})
    tools.call_tool(ctx, "list_options", {"shipment_id": "SHP1012"})
    out = service.handle_chat(conn, FakeLLM([]), "DRV012", "Option 1", NOW + timedelta(minutes=1), "pk-2")      # the model is never asked
    assert out["tools"] == ["code:hold_option"] and out["hold"] and out["hold"]["state"] == "HELD"


def test_a_bare_digit_is_not_a_pick_and_a_replay_adds_one_note(conn, monkeypatch):
    import service
    ctx = _ctx(conn, "BD1")
    tools.call_tool(ctx, "declare_eta", {"shipment_id": "SHP1012", "delay_minutes": 90})
    tools.call_tool(ctx, "list_options", {"shipment_id": "SHP1012"})
    out = service.handle_chat(conn, FakeLLM([AssistantTurn(text="Two hours, noted.")]), "DRV012", "2", NOW + timedelta(minutes=1), "bd-2")
    assert out["tools"] == [] and not out["hold"]                                         # went to the model, nothing was held
    monkeypatch.setenv("SETUHAUL_SIMULATE_POSITIONS", "on")
    a = service.handle_chat(conn, FakeLLM([AssistantTurn(text="Fine.")] * 2), "DRV012", "I am on time", NOW + timedelta(minutes=2), "bd-3")
    b = service.handle_chat(conn, FakeLLM([AssistantTurn(text="Fine.")] * 2), "DRV012", "I am on time", NOW + timedelta(minutes=2), "bd-3")
    assert a["reply"] == b["reply"] or "tracking" not in b["reply"]
    assert conn.execute("SELECT count(*) FROM driver_positions WHERE driver_id='DRV012'").fetchone()[0] <= 1


# ---- the three retest findings ----------------------------------------------------------------------------------------------------------------
def _tc(name, i=1, **args):
    from llm import ToolCall
    return ToolCall(id=f"c{i}", name=name, args=args)


def test_on_time_reply_itself_carries_the_tracking_sentence_when_the_model_called_declare_eta(conn):
    import service
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    fake = FakeLLM([AssistantTurn(tool_calls=(_tc("declare_eta", shipment_id="SHP1012", delay_minutes=0),)), AssistantTurn(text="Thanks, your ETA is now recorded.")])
    out = service.handle_chat(conn, fake, "DRV012", "I am arriving on time, no changes needed", NOW, "rt-1")
    assert re.search(r"about 1\d\d km", out["reply"]) and "tell me your real arrival time" in out["reply"] and out["reply"].count("Our tracking shows") == 1


def test_a_reply_that_already_has_the_distance_is_not_repeated(conn):
    import service
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    fake = FakeLLM([AssistantTurn(tool_calls=(_tc("declare_eta", shipment_id="SHP1012", delay_minutes=0),)),
                    AssistantTurn(text="Our tracking shows you about 130 km away, so we estimate a later arrival. Tell me your real time.")])
    out = service.handle_chat(conn, fake, "DRV012", "on time", NOW, "rt-2")
    assert out["reply"].count("km") == 1


def test_no_slot_reply_does_not_say_options_start_from(conn):
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    tools.call_tool(_ctx(conn), "declare_eta", {"shipment_id": "SHP1012", "delay_minutes": 0})
    # a latest_finish that no slot can meet leaves no option
    out = tools.call_tool(_ctx(conn, "NS1"), "declare_eta", {"shipment_id": "SHP1012", "delay_minutes": 0, "latest_finish": "11:00"})
    res = tools.call_tool(_ctx(conn, "NS2"), "list_options", {"shipment_id": "SHP1012"})
    text = " ".join(res.get("must_tell_driver", []))
    assert not res["options"] and res.get("escalated")
    assert "These options start from" not in text and "no slot is available" in text.lower() and "operations team will contact you" in text


def test_status_is_low_confidence_when_tracking_disagrees(conn):
    import status
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    last = status.shipment_status(conn, "DRV012", "SHP1012", NOW, "T")[-1]
    assert "LOW confidence" in last and "high confidence" not in last.lower() and "disagrees" in last


def test_no_slot_turn_adds_the_ops_will_contact_sentence_when_the_model_drops_it(conn):
    import service
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    fake = FakeLLM([AssistantTurn(tool_calls=(_tc("declare_eta", shipment_id="SHP1012", delay_minutes=0, latest_finish="11:00"),)),
                    AssistantTurn(tool_calls=(_tc("list_options", 2, shipment_id="SHP1012"),)), AssistantTurn(text="Let me check.")])
    out = service.handle_chat(conn, fake, "DRV012", "Can I get a slot, I must finish by 11?", NOW, "ns-9")
    assert "operations team will contact you" in out["reply"] and "These options start from" not in out["reply"]


def test_a_replayed_message_returns_the_stored_reply_with_one_tracking_sentence(conn):
    import service
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    mk = lambda: FakeLLM([AssistantTurn(tool_calls=(_tc("declare_eta", shipment_id="SHP1012", delay_minutes=0),)), AssistantTurn(text="Noted.")])
    a = service.handle_chat(conn, mk(), "DRV012", "I am on time", NOW, "rp-1")
    b = service.handle_chat(conn, mk(), "DRV012", "I am on time", NOW, "rp-1")
    assert b["reply"].count("Our tracking") == 1 and a["reply"].count("Our tracking") == 1
    assert conn.execute("SELECT count(*) FROM chat_messages WHERE sender_type='AGENT' AND message_text LIKE '%Our tracking%'").fetchone()[0] == 1


def _count(text, phrase):
    return len(re.findall(phrase, text, re.I))


def test_no_slot_reply_has_one_ops_sentence_one_tracked_time_and_no_plan_promise(conn):
    import service
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    fake = FakeLLM([AssistantTurn(tool_calls=(_tc("declare_eta", shipment_id="SHP1012", delay_minutes=0, latest_finish="11:00"),)),
                    AssistantTurn(tool_calls=(_tc("list_options", 2, shipment_id="SHP1012"),)),
                    AssistantTurn(text="The operations team will contact you about a slot.")])           # the model already says the ops sentence
    out = service.handle_chat(conn, fake, "DRV012", "Can I get a slot, I must finish by 11?", NOW, "ns-10")
    r = out["reply"]
    assert _count(r, r"operations team will contact") == 1 and _count(r, r"Our tracking shows") == 1
    assert "I will plan slots" not in r and "These options start from" not in r


def test_on_time_with_the_model_calling_declare_eta_with_the_eta_on_file_still_gets_the_sentence(conn):
    import service
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    fake = FakeLLM([AssistantTurn(tool_calls=(_tc("declare_eta", shipment_id="SHP1012", stated_eta="11:10"),)), AssistantTurn(text="You are currently expected to arrive at 11:10.")])
    out = service.handle_chat(conn, fake, "DRV012", "I am arriving on time, no changes needed", NOW, "ot-9")
    assert re.search(r"about 1\d\d km", out["reply"]) and "real arrival time" in out["reply"]


def test_on_time_with_no_model_gets_the_same_sentence_from_code(conn):
    import service
    from llm import UnavailableLLM
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    out = service.handle_chat(conn, UnavailableLLM(), "DRV012", "I am arriving on time, no changes needed", NOW, "ot-off")
    assert out["tools"] == ["degraded:ack_on_time"] and re.search(r"about 1\d\d km", out["reply"]) and "real arrival time" in out["reply"]
    assert conn.execute("SELECT count(*) FROM driver_exceptions WHERE driver_id='DRV012' AND exception_status='ESCALATED'").fetchone()[0] == 0     # no pointless hand-off


def test_a_late_message_is_not_taken_for_on_time_with_no_model(conn):
    import service
    from llm import UnavailableLLM
    out = service.handle_chat(conn, UnavailableLLM(), "DRV012", "I am not on time, 90 minutes late", NOW, "ot-late")
    assert out["tools"] != ["degraded:ack_on_time"]


@pytest.mark.parametrize("text", ["I am not on time", "won't be on time", "cannot be on time", "no delay but my truck broke", "no changes needed, but can I get a later slot?",
                                  "on time? or should I change my appointment", "I can't make it on schedule"])
def test_negations_and_requests_are_not_taken_for_on_time(text):
    import degraded
    assert not degraded._is_plain_on_time(text)


@pytest.mark.parametrize("text", ["I am arriving on time, no changes needed", "on time", "Everything is on schedule"])
def test_plain_on_time_messages_are_recognised(text):
    import degraded
    assert degraded._is_plain_on_time(text)


def test_on_time_never_moves_the_eta_on_file_and_replays_once_with_no_model(conn):
    import service
    from llm import UnavailableLLM
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    before = conn.execute("SELECT count(*) FROM eta_updates").fetchone()[0]
    a = service.handle_chat(conn, UnavailableLLM(), "DRV012", "I am arriving on time, no changes needed", NOW, "off-1")
    b = service.handle_chat(conn, UnavailableLLM(), "DRV012", "I am arriving on time, no changes needed", NOW, "off-1")
    assert conn.execute("SELECT count(*) FROM eta_updates").fetchone()[0] == before
    assert a["reply"].count("Our tracking") == 1 and b["reply"].count("Our tracking") == 1
    assert conn.execute("SELECT count(*) FROM chat_messages WHERE sender_type='AGENT' AND message_text LIKE '%Our tracking%'").fetchone()[0] == 1


def _no_slot_turn(conn, model_text, mid):
    import service
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    fake = FakeLLM([AssistantTurn(tool_calls=(_tc("declare_eta", shipment_id="SHP1012", delay_minutes=0, latest_finish="11:00"),)),
                    AssistantTurn(tool_calls=(_tc("list_options", 2, shipment_id="SHP1012"),)), AssistantTurn(text=model_text)])
    return service.handle_chat(conn, fake, "DRV012", "Can I get a slot, I must finish by 11?", NOW, mid)["reply"]


HANDOFF = r"(?:will contact|will call|will follow up|passed your case|a person will)"


def test_the_model_saying_the_handoff_three_times_is_collapsed_to_one_plus_nothing_promised(conn):
    r = _no_slot_turn(conn, "I have passed your case to the operations team. They will contact you. A person will follow up with you soon.", "one-1")
    assert len(re.findall(HANDOFF, r, re.I)) == 1 and r.count("Nothing is promised until they do") == 1
    assert r.count("Our tracking shows") == 1 and "These options start from" not in r and "I will plan slots" not in r


def test_the_system_sentence_fills_in_when_the_model_says_nothing_about_the_handoff(conn):
    r = _no_slot_turn(conn, "Let me check.", "one-2")
    assert len(re.findall(HANDOFF, r, re.I)) == 1 and r.count("Nothing is promised until they do") == 1 and "operations team will contact you" in r


def test_only_the_promise_half_is_added_when_the_model_already_said_the_handoff(conn):
    r = _no_slot_turn(conn, "No safe slot is available, so the operations team will contact you.", "one-3")
    assert len(re.findall(HANDOFF, r, re.I)) == 1 and r.count("Nothing is promised until they do") == 1


def test_one_handoff_sentence_unit():
    import guardrails
    t = "Sorry about that. I have passed your case to operations. They will contact you. Nothing is promised until they do."
    out = guardrails.one_handoff_sentence(t)
    assert out == "Sorry about that. I have passed your case to operations. Nothing is promised until they do."
    assert guardrails.one_handoff_sentence("Your slot is held.") == "Your slot is held."


@pytest.mark.parametrize("keep", [
    "I have passed your case to the operations team. If anyone is hurt you will call 112 now.",
    "I have passed your case to the operations team. I cannot promise that; operations will follow up on the penalty.",
    "I have passed your case to the operations team. The warehouse will contact you to confirm the dock.",
])
def test_the_collapse_never_drops_a_safety_penalty_or_warehouse_sentence(keep):
    import guardrails
    assert guardrails.one_handoff_sentence(keep) == keep


def test_operations_hours_do_not_count_as_telling_the_driver(conn):
    r = _no_slot_turn(conn, "Operations hours are 9 to 6.", "one-9")
    assert "operations team will contact you" in r and "Nothing is promised until they do" in r


def test_a_no_slot_reply_replays_once(conn):
    import service
    r1 = _no_slot_turn(conn, "I have passed your case to the operations team. They will contact you.", "one-r")
    fake = FakeLLM([AssistantTurn(text="x")] * 3)
    r2 = service.handle_chat(conn, fake, "DRV012", "Can I get a slot, I must finish by 11?", NOW, "one-r")["reply"]
    assert r2 == r1 and conn.execute("SELECT count(*) FROM driver_exceptions WHERE driver_id='DRV012' AND exception_status='ESCALATED'").fetchone()[0] == 1


# ---- first message of the conversation, and a neutral follow-up (fifth manual test) ------------------------------------------------------------
def test_first_message_delay_with_no_feasible_slot_says_so_and_creates_the_handoff(conn):
    import service
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    fake = FakeLLM([AssistantTurn(tool_calls=(_tc("declare_eta", shipment_id="SHP1012", delay_minutes=90, latest_finish="11:00"),)),
                    AssistantTurn(text="Thanks, I have noted your delay.")])                    # the model stops after declare_eta
    out = service.handle_chat(conn, fake, "DRV012", "I am running late, about 90 minutes, I must finish by 11", NOW, "fm-1")
    r = out["reply"]
    assert "Our tracking shows" in r and "No slot is available for that time, so the operations team will contact you" in r and r.count("Nothing is promised until they do") == 1
    assert "code:list_options" in out["tools"]
    assert conn.execute("SELECT count(*) FROM driver_exceptions WHERE driver_id='DRV012' AND exception_status='ESCALATED'").fetchone()[0] == 1


def test_first_message_delay_with_feasible_slots_shows_them(conn):
    import service
    _insert(conn, "DRV012", 26.9124 + 90 / 111.0, 75.7873, NOW)
    fake = FakeLLM([AssistantTurn(tool_calls=(_tc("declare_eta", shipment_id="SHP1012", delay_minutes=30),)), AssistantTurn(text="Noted.")])
    out = service.handle_chat(conn, fake, "DRV012", "I am running late, about 30 minutes", NOW, "fm-2")
    assert "code:list_options" in out["tools"]
    if out["options"]:
        assert "shown below as suggestions" in out["reply"] and "Nothing is reserved until you choose" in out["reply"] and "No slot is available" not in out["reply"]
    else:
        assert "No slot is available for that time" in out["reply"]                                   # never a bare tracking sentence with no next step


def test_the_code_never_looks_for_slots_when_the_model_already_did(conn):
    import service
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    fake = FakeLLM([AssistantTurn(tool_calls=(_tc("declare_eta", shipment_id="SHP1012", delay_minutes=90, latest_finish="11:00"), _tc("list_options", 2, shipment_id="SHP1012"))),
                    AssistantTurn(text="Done.")])
    out = service.handle_chat(conn, fake, "DRV012", "I am running late, about 90 minutes, I must finish by 11", NOW, "fm-3")
    assert "code:list_options" not in out["tools"]


@pytest.mark.parametrize("text", ["Thanks, anything else I should do?", "ok thanks", "thank you"])
def test_a_neutral_follow_up_gets_no_tracking_sentence(conn, text):
    import service
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    out = service.handle_chat(conn, FakeLLM([AssistantTurn(text="You are welcome.")] * 2), "DRV012", text, NOW, "nf-" + text[:4])
    assert "Our tracking" not in out["reply"]


@pytest.mark.parametrize("text", ["I am arriving on time", "when will I reach?", "can I get a slot?", "will I be late?"])
def test_a_message_about_arrival_still_gets_it(conn, text):
    import service
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    out = service.handle_chat(conn, FakeLLM([AssistantTurn(text="Let me see.")] * 2), "DRV012", text, NOW, "af-" + text[:5])
    assert "Our tracking shows" in out["reply"]


def test_two_distinct_delay_messages_make_one_handoff(conn):
    import service
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    for i in range(2):
        fake = FakeLLM([AssistantTurn(tool_calls=(_tc("declare_eta", shipment_id="SHP1012", delay_minutes=90, latest_finish="11:00"),)), AssistantTurn(text="Noted.")])
        service.handle_chat(conn, fake, "DRV012", f"I am running late, about 90 minutes, finish by 11 ({i})", NOW + timedelta(minutes=i), f"two-{i}")
    assert conn.execute("SELECT count(*) FROM driver_exceptions WHERE driver_id='DRV012' AND exception_status='ESCALATED'").fetchone()[0] == 1


def test_a_foreign_shipment_in_declare_eta_makes_no_code_lookup_and_no_text(conn):
    import service
    _insert(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW)
    foreign = conn.execute("SELECT shipment_id FROM shipments WHERE driver_id<>'DRV012' LIMIT 1").fetchone()[0]
    fake = FakeLLM([AssistantTurn(tool_calls=(_tc("declare_eta", shipment_id=foreign, delay_minutes=90),)), AssistantTurn(text="Noted.")])
    out = service.handle_chat(conn, fake, "DRV012", "I am running late, about 90 minutes", NOW, "fo-1")
    assert "code:list_options" not in out["tools"] and foreign not in out["reply"]


def test_a_blocked_lookup_leaves_the_reply_alone(conn):
    import service
    fake = FakeLLM([AssistantTurn(tool_calls=(_tc("declare_eta", shipment_id="SHP1012", repair_minutes=60),)), AssistantTurn(text="How late will you be in total?")])
    out = service.handle_chat(conn, fake, "DRV012", "the repair takes about an hour", NOW, "bl-1")
    assert "shown below" not in out["reply"] and "No slot is available" not in out["reply"]


def test_notice_reaches_the_screen_on_the_next_poll_and_only_for_its_driver(client):
    import chat_store
    c = db.connect()
    chat_store.notify(c, "DRV012", "The warehouse could not accept your request for Dock D2, 12:00 to 13:00.", NOW, "WAREHOUSE")
    c.close()
    mine = client.get("/driver/state", headers=drv("DRV012")).json()["notices"]
    assert len(mine) == 1 and mine[0]["sender"] == "WAREHOUSE" and "could not accept" in mine[0]["text"]
    other = client.get("/driver/state", headers=drv("DRV001"))
    assert other.status_code in (200, 403) and (other.status_code == 403 or other.json()["notices"] == [])


def test_notice_ack_marks_read_only_for_the_owner(client):
    import chat_store
    c = db.connect()
    chat_store.notify(c, "DRV012", "Operations: please call the gate.", NOW, "OPERATIONS")
    c.close()
    nid = client.get("/driver/state", headers=drv("DRV012")).json()["notices"][0]["id"]
    stolen = client.post("/driver/notices/ack", json={"ids": [nid]}, headers=drv("DRV001"))
    assert stolen.status_code in (200, 403) and (stolen.status_code == 403 or stolen.json()["acked"] == 0)
    assert len(client.get("/driver/state", headers=drv("DRV012")).json()["notices"]) == 1   # still unread
    assert client.post("/driver/notices/ack", json={"ids": [nid]}, headers=drv("DRV012")).json()["acked"] == 1
    assert client.get("/driver/state", headers=drv("DRV012")).json()["notices"] == []
    assert client.post("/driver/notices/ack", json={"ids": [nid]}, headers=role("ops")).status_code == 403
