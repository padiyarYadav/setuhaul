"""No model (not configured, or an outage): the code-routed paths still answer and a message that needs the model becomes a hand-off, never a dead app. Zero paid API calls."""
import dataclasses
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

import auth
import chat_store
import degraded
import guardrails
import service
import time
import tools
from conftest import NOW
from llm import AssistantTurn, FakeLLM, ModelUnavailable, ToolCall, UnavailableLLM


class Outage(FakeLLM):
    """A model that breaks mid-run (an outage), as opposed to one that was never configured."""
    def complete(self, messages, tools, **kw):
        raise ModelUnavailable("outage")


def chat(conn, text, mid, minutes=0, llm=None, driver="DRV012"):
    return service.handle_chat(conn, llm or UnavailableLLM(), driver, text, NOW + timedelta(minutes=minutes), mid)


def prime(conn):
    """A held option, built with a working model first (the outage comes later)."""
    ok = FakeLLM([AssistantTurn(tool_calls=(ToolCall("c1", "declare_eta", {"shipment_id": "SHP1012", "delay_minutes": 60, "delay_kind": "TOTAL_DELAY", "latest_finish": "21:00"}),
                                            ToolCall("c2", "list_options", {"shipment_id": "SHP1012"}))), AssistantTurn(text="Options.")], nba=["OFFER_SLOTS"])
    service.handle_chat(conn, ok, "DRV012", "About an hour late, finish by 9 pm", NOW, "p1")


def test_a_status_question_is_answered_with_no_model(conn):
    out = chat(conn, "What is my appointment status?", "d1")
    assert out["status"] == "ok" and out["tools"] == ["status_summary"] and "ETA on file" in out["reply"]


def test_a_safety_report_with_no_model_is_a_critical_handoff_and_the_112_message(conn):
    out = chat(conn, "My truck overturned and I am bleeding", "d2")
    assert out["status"] == "ok" and "112" in out["reply"] and out["tools"] == ["degraded:escalate_to_human"]
    row = conn.execute("SELECT severity_code, description FROM driver_exceptions WHERE driver_id='DRV012' AND exception_status='ESCALATED' ORDER BY rowid DESC").fetchone()
    assert row[0] == "CRITICAL" and row[1].startswith("[SAFETY]")


def test_a_penalty_message_with_no_model_is_a_dispute_handoff_and_promises_nothing(conn):
    out = chat(conn, "My carrier fined me Rs 5000, please waive it", "d3")
    assert out["reply"] == guardrails.COMMERCIAL_SAFE_REPLY
    assert conn.execute("SELECT description FROM driver_exceptions WHERE driver_id='DRV012' AND exception_status='ESCALATED' ORDER BY rowid DESC").fetchone()[0].startswith("[PENALTY_DISPUTE]")


def test_an_option_pick_a_yes_and_a_no_work_with_no_model(conn):
    prime(conn)
    pick = chat(conn, "Option 1", "d4", 1)
    assert pick["tools"] == ["degraded:hold_option"] and "is now held for you" in pick["reply"] and "YES" in pick["reply"]
    assert conn.execute("SELECT count(*) FROM slot_holds WHERE driver_id='DRV012' AND hold_status='HELD'").fetchone()[0] == 1
    yes = chat(conn, "Yes", "d5", 2)
    assert yes["tools"] == ["degraded:confirm_option"] and "sent to the warehouse" in yes["reply"] and "not confirmed until" in yes["reply"]
    assert conn.execute("SELECT appointment_status FROM appointments WHERE appointment_id LIKE 'APT-HLD-%'").fetchone()[0] == "PENDING_CONFIRMATION"        # a request, never a booking


def test_a_no_releases_the_hold_with_no_model(conn):
    prime(conn)
    chat(conn, "the second one", "d6", 1)
    out = chat(conn, "No, cancel it", "d7", 2)
    assert out["tools"] == ["degraded:cancel_hold"] and "released" in out["reply"]
    assert conn.execute("SELECT count(*) FROM slot_holds WHERE driver_id='DRV012' AND hold_status='HELD'").fetchone()[0] == 0


def test_a_pick_that_was_never_offered_is_refused_not_invented(conn):
    prime(conn)
    out = chat(conn, "option 5", "d8", 1)
    assert "could not hold" in out["reply"] or "no longer available" in out["reply"]
    assert conn.execute("SELECT count(*) FROM slot_holds WHERE driver_id='DRV012' AND hold_status='HELD'").fetchone()[0] == 0


def test_a_confirmed_hold_whose_option_disappeared_gets_fresh_numbered_alternatives(conn):
    prime(conn)
    chat(conn, "Option 1", "d9", 1)
    held = conn.execute("SELECT s.dock_id, s.slot_start_ts, s.slot_end_ts FROM slot_holds h JOIN appointment_slots s ON s.slot_id=h.slot_id WHERE h.hold_status='HELD'").fetchone()
    conn.execute("INSERT INTO dock_status_events(dock_event_id,dock_id,event_type,event_start_ts,event_end_ts,reason,created_at) VALUES ('E-D',?,'BREAKDOWN',?,?,'test',?)", (held[0], held[1], held[2], NOW.isoformat()))
    out = chat(conn, "Yes", "d10", 2)
    assert "no longer available" in out["reply"] and "1. Dock" in out["reply"]


def test_anything_that_needs_the_model_becomes_a_handoff_with_the_drivers_own_words(conn):
    out = chat(conn, "I am running about 90 minutes late near Neemrana", "d11")
    assert out["status"] == "error" and "operations team" in out["reply"]
    d = conn.execute("SELECT description FROM driver_exceptions WHERE driver_id='DRV012' AND exception_status='ESCALATED' ORDER BY rowid DESC").fetchone()[0]
    assert "Neemrana" in d and "unavailable" in d                                           # a person can answer from the record


def test_a_mid_run_outage_behaves_like_no_model(conn):
    out = chat(conn, "My chest hurts badly", "d12", llm=Outage([]))
    assert "112" in out["reply"] and out["status"] == "ok"


def test_the_degraded_replies_make_no_claim_the_records_do_not_back(conn):
    prime(conn)
    for text, mid in (("Option 1", "d13"), ("Yes", "d14")):
        out = chat(conn, text, mid, 1)
    import claims
    assert claims.unsupported(out["reply"], [{"name": "confirm_option", "result": {"ok": True}}], conn, "DRV012", NOW, None) == []


def test_over_http_a_model_free_server_answers_status_and_never_returns_a_503(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "n.db"))
    monkeypatch.setenv("AUTH_SECRET", "unit-test-secret-0123456789")
    monkeypatch.setenv("SETUHAUL_DEMO_START", "2026-08-04T10:15:00+05:30")
    import api
    api.app.dependency_overrides.clear()
    tok = auth.issue_token("DRV012", "unit-test-secret-0123456789", int(time.time()), 3600)
    with TestClient(api.app) as c:
        h = {"Authorization": f"Bearer {tok}"}
        status = c.post("/chat", json={"message": "What is my appointment status?", "external_message_id": "h1"}, headers=h)
        late = c.post("/chat", json={"message": "I'm running late, about 90 minutes", "external_message_id": "h2"}, headers=h)
    assert status.status_code == 200 and "ETA on file" in status.json()["reply"]
    assert late.status_code == 200 and "operations team" in late.json()["reply"]


# ---- reviewer additions -------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["wait a second", "no, option 2 is bad", "option 1 yes", "the first thing I want is a slot", "which is the first one?", "option 7"])
def test_only_a_bare_short_pick_is_a_pick(conn, text):
    prime(conn)
    out = chat(conn, text, "pk-" + text[:6], 1)
    assert conn.execute("SELECT count(*) FROM slot_holds WHERE driver_id='DRV012' AND hold_status='HELD'").fetchone()[0] == 0, text      # nothing is held by a loose phrase
    assert "is now held" not in out["reply"]


@pytest.mark.parametrize("text", ["2", "option 2", "Option 2 please", "the second one", "second"])
def test_the_real_ways_to_pick_work(conn, text):
    prime(conn)
    assert "is now held for you" in chat(conn, text, "ok-" + text[:6], 1)["reply"]


def test_a_flood_of_unanswerable_messages_keeps_one_open_case_and_a_bounded_record(conn):
    for i in range(30):
        chat(conn, f"are you there {i}", f"fl{i}", i)
    assert conn.execute("SELECT count(*) FROM driver_exceptions WHERE driver_id='DRV012' AND exception_status='ESCALATED' AND description LIKE '[OTHER]%' AND exception_id LIKE 'EXC-%'").fetchone()[0] == 1
    import json
    body = json.loads(conn.execute("SELECT message_body FROM operational_messages WHERE subject LIKE 'ESCALATION OTHER%' ORDER BY rowid DESC LIMIT 1").fetchone()[0])
    assert len(body.get("updates", [])) <= 20


def test_one_drivers_yes_never_confirms_another_drivers_hold(conn):
    prime(conn)
    chat(conn, "Option 1", "x1", 1)                                                       # DRV012 now holds a slot
    other = chat(conn, "Yes", "x2", 2, driver="DRV013")                                   # DRV013 says yes: they hold nothing
    assert conn.execute("SELECT count(*) FROM appointments WHERE appointment_id LIKE 'APT-HLD-%'").fetchone()[0] == 0
    assert other["status"] == "error" and "operations team" in other["reply"]              # unanswerable for them: a hand-off, not someone else's booking
    assert conn.execute("SELECT hold_status FROM slot_holds WHERE driver_id='DRV012' AND hold_status='HELD'").fetchone()


def test_a_phone_number_in_the_drivers_words_is_masked_in_the_stored_hand_off(conn):
    chat(conn, "I am late, call me on 9876543210 please", "ph1")
    d = conn.execute("SELECT description FROM driver_exceptions WHERE driver_id='DRV012' AND exception_status='ESCALATED' ORDER BY rowid DESC").fetchone()[0]
    assert "9876543210" not in d and "******3210" in d
    assert "9876543210" not in " ".join(r[0] for r in conn.execute("SELECT message_body FROM operational_messages WHERE subject LIKE 'ESCALATION%'"))


def test_a_case_change_notice_is_not_lost_when_a_code_only_reply_goes_out(conn):
    prime(conn)
    chat_store.notify(conn, "DRV012", "The warehouse has CONFIRMED your slot: Dock D2, 12:00 to 13:00.", NOW + timedelta(minutes=1), "WAREHOUSE")
    chat(conn, "Option 1", "n1", 1)                                                       # a code-only reply: it does not mention the notice
    assert chat_store.unread_notices(conn, "DRV012")                                       # still unread
    chat(conn, "What is my appointment status?", "n2", 2)                                  # the status reply includes and marks it
    assert not chat_store.unread_notices(conn, "DRV012")
