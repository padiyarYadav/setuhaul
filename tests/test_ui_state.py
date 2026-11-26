"""Structured screen facts in the /chat response: read from the database, never from the model's words. Zero paid API calls."""
from datetime import timedelta

import capacity as cap
import service
from conftest import NOW
from llm import AssistantTurn, FakeLLM, ToolCall


def tc(name, i=1, **args):
    return ToolCall(id=f"c{i}", name=name, args=args)


def turn(conn, text, mid, minutes, calls=(), reply="ok", driver="DRV012"):
    script = [AssistantTurn(tool_calls=tuple(calls)), AssistantTurn(text=reply)] if calls else [AssistantTurn(text=reply)]
    return service.handle_chat(conn, FakeLLM(script), driver, text, NOW + timedelta(minutes=minutes), mid)


def test_options_hold_request_and_confirmation_come_from_the_database(conn):
    t1 = turn(conn, "About an hour late, must finish by 9pm", "m1", 0, [tc("declare_eta", shipment_id="SHP1012", delay_minutes=60, delay_kind="TOTAL_DELAY",
              latest_finish="21:00"), tc("list_options", 2, shipment_id="SHP1012")], "Here are your options.")
    assert t1["options"] and t1["hold"] is None
    assert set(t1["options"][0]) == {"number", "dock", "start", "end"}                      # no slot id ever reaches the screen
    t2 = turn(conn, "Option 1", "m2", 1, [tc("hold_option", shipment_id="SHP1012", option_number=1)], "Held for you.")
    assert t2["options"] == [] and t2["hold"]["state"] == "HELD" and 0 < t2["hold"]["seconds_left"] <= cap.hold_ttl().total_seconds()
    assert t2["hold"]["dock"] == t1["options"][0]["dock"]
    t3 = turn(conn, "Yes, confirm it", "m3", 2, [tc("confirm_option", shipment_id="SHP1012")], "Sent.")
    assert t3["hold"]["state"] == "REQUESTED" and t3["hold"]["seconds_left"] > 25 * 60
    appt = conn.execute("SELECT appointment_id FROM appointments WHERE shipment_id='SHP1012' AND appointment_id LIKE 'APT-HLD-%'").fetchone()[0]
    assert cap.warehouse_confirm(conn, appt, NOW + timedelta(minutes=5)).ok
    t4 = turn(conn, "Any news?", "m4", 6, reply="Let me check.")
    assert t4["hold"]["state"] == "CONFIRMED"


def test_a_model_that_says_confirmed_cannot_make_the_screen_say_so(conn):
    t = turn(conn, "Any update?", "m1", 0, reply="Great news, the warehouse has CONFIRMED your slot at Dock D2!")
    assert t["hold"] is None and t["options"] == []


def test_state_is_only_the_callers_own(conn):
    turn(conn, "About an hour late, must finish by 9pm", "m1", 0, [tc("declare_eta", shipment_id="SHP1012", delay_minutes=60, delay_kind="TOTAL_DELAY",
         latest_finish="21:00"), tc("list_options", 2, shipment_id="SHP1012")])
    turn(conn, "Option 1", "m2", 1, [tc("hold_option", shipment_id="SHP1012", option_number=1)])
    other = turn(conn, "Hello", "m9", 2, reply="Hi", driver="DRV013")
    assert other["hold"] is None and other["options"] == []


def test_a_duplicate_message_carries_no_stale_cards(conn):
    turn(conn, "About an hour late, must finish by 9pm", "m1", 0, [tc("declare_eta", shipment_id="SHP1012", delay_minutes=60, delay_kind="TOTAL_DELAY",
         latest_finish="21:00"), tc("list_options", 2, shipment_id="SHP1012")])
    dup = service.handle_chat(conn, FakeLLM([]), "DRV012", "About an hour late, must finish by 9pm", NOW, "m1")
    assert dup["status"] == "duplicate" and "options" not in dup
