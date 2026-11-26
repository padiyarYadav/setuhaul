"""Class guidance item 4: at most 2 clarifying follow-ups then escalate; option timeout 10 minutes normally and 5 in a spike; nudge once, message again, then a ticket and a
queued email; manual trigger. Zero paid API calls."""
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

import auth
import capacity as cap
import chat_store
import config
import ladder
import service
import tools
from conftest import NOW, driver_of
from llm import AssistantTurn, FakeLLM


def say(conn, drv, text, mid, minutes=0, script=None, nba=None):
    fake = FakeLLM(list(script or [AssistantTurn(text="How late will you be in total?")]), nba=list(nba or ["ASK_CLARIFY"]))
    return service.handle_chat(conn, fake, drv, text, NOW + timedelta(minutes=minutes), mid), fake


# ---- clarifying follow-ups ---------------------------------------------------------------------------------------------------------------------
def test_two_clarifying_questions_are_allowed_the_third_becomes_an_escalation_made_by_code(conn):
    a, _ = say(conn, "DRV011", "I might be late", "c1")
    b, _ = say(conn, "DRV011", "not sure", "c2", 1)
    assert a["tools"] == [] and b["tools"] == [] and "total" in b["reply"]                     # follow-up 1 and 2: asked
    c, fake = say(conn, "DRV011", "dunno", "c3", 2)                                              # the model would ask a third time: the ladder escalates instead
    assert c["status"] == "ok" and "passed your case to the operations team" in c["reply"] and fake.calls == []   # the model was not even asked for words
    row = conn.execute("SELECT description FROM driver_exceptions WHERE driver_id='DRV011' AND exception_status='ESCALATED' ORDER BY rowid DESC").fetchone()[0]
    assert row.startswith("[CLARIFICATION_LIMIT]")
    entry = conn.execute("SELECT message_text FROM chat_messages WHERE message_text LIKE 'next_best_action:%' ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    assert "ladder:clarify_limit" in entry


def test_a_real_answer_in_between_resets_the_count(conn):
    say(conn, "DRV011", "I might be late", "d1")
    say(conn, "DRV011", "not sure", "d2", 1)
    say(conn, "DRV011", "About an hour late, finish by 9 pm", "d3", 2, script=[AssistantTurn(text="Here are options.")], nba=["OFFER_SLOTS"])
    out, _ = say(conn, "DRV011", "hmm", "d4", 3)                                                 # a new clarifying question is the FIRST one again
    assert "passed your case" not in out["reply"]


def test_the_clarification_limit_is_config(conn, monkeypatch):
    monkeypatch.setenv("SETUHAUL_CLARIFY_LIMIT", "1")
    say(conn, "DRV011", "I might be late", "e1")
    out, _ = say(conn, "DRV011", "not sure", "e2", 1)
    assert "passed your case" in out["reply"]


# ---- option timeouts ---------------------------------------------------------------------------------------------------------------------------
def test_the_hold_lasts_ten_minutes_normally_and_five_in_a_spike(conn, monkeypatch):
    assert cap.hold_ttl() == timedelta(minutes=10)
    monkeypatch.setenv("SETUHAUL_SPIKE", "on")
    assert cap.hold_ttl() == timedelta(minutes=5)
    monkeypatch.setenv("SETUHAUL_HOLD_TTL_SPIKE_MIN", "3")
    assert cap.hold_ttl() == timedelta(minutes=3)


@pytest.mark.parametrize("name,value", [("SETUHAUL_HOLD_TTL_NORMAL_MIN", "0"), ("SETUHAUL_HOLD_TTL_SPIKE_MIN", "x"), ("SETUHAUL_CLARIFY_LIMIT", "99")])
def test_bad_timeouts_stop_the_start(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError):
        config.check_startup()


def offer(conn, drv="DRV012", ship="SHP1012"):
    out, _ = say(conn, drv, "About an hour late, finish by 9 pm", "o1", script=[AssistantTurn(tool_calls=(
        tools_call("declare_eta", ship, delay_minutes=60, delay_kind="TOTAL_DELAY", latest_finish="21:00"), tools_call("list_options", ship, i=2))), AssistantTurn(text="Here are options.")],
        nba=["OFFER_SLOTS"])
    return out


def tools_call(name, ship, i=1, **a):
    from llm import ToolCall
    return ToolCall(id=f"c{i}", name=name, args={"shipment_id": ship, **a})


def notices(conn, drv):
    return [r[0] for r in conn.execute("SELECT m.message_text FROM chat_messages m JOIN chat_threads t ON t.thread_id=m.thread_id WHERE t.driver_id=? AND m.parsed_intent='NOTICE'", (drv,))]


def test_the_ladder_nudges_once_messages_again_then_opens_a_ticket_with_an_email(conn):
    offer(conn)
    t = lambda m: NOW + timedelta(minutes=m)
    assert ladder.run(conn, t(5)) == []                                                          # inside the 10-minute timeout: nothing
    a1 = ladder.run(conn, t(11))
    assert [x["action"] for x in a1] == ["NUDGE"] and "timed out" in notices(conn, "DRV012")[-1]
    assert ladder.run(conn, t(12)) == []                                                          # idempotent: the nudge is sent ONCE
    a2 = ladder.run(conn, t(21))
    assert [x["action"] for x in a2] == ["MESSAGE_AGAIN"] and "not heard from you" in notices(conn, "DRV012")[-1]
    a3 = ladder.run(conn, t(31))
    assert [x["action"] for x in a3] == ["TICKET_AND_EMAIL"] and a3[0]["handoff_id"]
    d = conn.execute("SELECT description, exception_status FROM driver_exceptions WHERE exception_id=?", (a3[0]["handoff_id"],)).fetchone()
    assert d["exception_status"] == "ESCALATED" and d["description"].startswith("[DRIVER_NO_RESPONSE]")
    assert conn.execute("SELECT count(*) FROM operational_messages WHERE subject LIKE 'ESCALATION DRIVER_NO_RESPONSE%' AND delivery_status='QUEUED'").fetchone()[0] == 1   # the queued email
    assert ladder.run(conn, t(60)) == []                                                          # finished: a case is open, nothing repeats


def test_a_late_sweep_catches_up_in_order_without_repeating(conn):
    offer(conn)
    acts = ladder.run(conn, NOW + timedelta(minutes=45))                                         # nobody swept for 45 minutes
    assert [x["action"] for x in acts] == ["TICKET_AND_EMAIL"]                                   # only the latest due step acts: the driver is not hit with three messages at once
    logged = [e["action"] for e in chat_store.system_entries(conn, conn.execute("SELECT thread_id FROM chat_threads WHERE driver_id='DRV012' ORDER BY rowid DESC LIMIT 1").fetchone()[0], "ladder")]
    assert logged == ["SKIPPED_LATE_SWEEP", "SKIPPED_LATE_SWEEP", "TICKET_AND_EMAIL"]
    assert ladder.run(conn, NOW + timedelta(minutes=46)) == []


def test_in_a_spike_every_step_comes_twice_as_fast(conn, monkeypatch):
    monkeypatch.setenv("SETUHAUL_SPIKE", "on")
    offer(conn)
    assert [x["action"] for x in ladder.run(conn, NOW + timedelta(minutes=6))] == ["NUDGE"]       # 5-minute option timeout
    assert [x["action"] for x in ladder.run(conn, NOW + timedelta(minutes=11))] == ["MESSAGE_AGAIN"]
    assert [x["action"] for x in ladder.run(conn, NOW + timedelta(minutes=16))] == ["TICKET_AND_EMAIL"]


def test_the_ladder_stops_when_the_driver_answers(conn):
    offer(conn)
    assert [x["action"] for x in ladder.run(conn, NOW + timedelta(minutes=11))] == ["NUDGE"]
    say(conn, "DRV012", "yes still need one, option 2 please", "o2", 12, script=[AssistantTurn(text="Held.")], nba=["ASK_CLARIFY"])
    assert ladder.run(conn, NOW + timedelta(minutes=45)) == []                                   # they replied after the offer: no second message, no ticket


def test_the_ladder_leaves_other_conversations_and_open_cases_alone(conn):
    offer(conn)
    say(conn, "DRV013", "hello", "x1")                                                            # nothing was offered to DRV013
    acts = ladder.run(conn, NOW + timedelta(minutes=45))
    assert {a["driver_id"] for a in acts} == {"DRV012"}


def test_the_ladder_endpoint_is_for_ops_only(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_SECRET", "unit-test-secret-0123456789")
    monkeypatch.setenv("WAREHOUSE_SECRET", "warehouse-secret-0123456789")
    monkeypatch.setenv("OPS_SECRET", "ops-secret-abcdefghij0123456")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "l.db"))
    import api
    api.reset_limits()
    with TestClient(api.app) as c:
        ops = {"Authorization": "Bearer " + c.post("/auth/operator-login", json={"role": "ops", "secret": "ops-secret-abcdefghij0123456"}).json()["token"]}
        wh = {"Authorization": "Bearer " + c.post("/auth/operator-login", json={"role": "warehouse", "secret": "warehouse-secret-0123456789"}).json()["token"]}
        drv = {"Authorization": "Bearer " + auth.issue_token("DRV012", "unit-test-secret-0123456789", int(time.time()), 3600)}
        assert c.post("/ops/ladder").status_code == 401
        assert c.post("/ops/ladder", headers=wh).status_code == 403 and c.post("/ops/ladder", headers=drv).status_code == 403
        r = c.post("/ops/ladder", headers=ops)
        assert r.status_code == 200 and r.json() == {"actions": []}


# ---- reviewer additions -------------------------------------------------------------------------------------------------------------------
def test_two_sweeps_at_once_send_each_step_once(db_path):
    import threading
    import db as dbm
    c0 = dbm.connect(db_path)
    dbm.apply_migrations(c0)
    offer(c0)
    c0.close()
    out = []

    def sweep():
        c = dbm.connect(db_path)
        try:
            out.append(ladder.run(c, NOW + timedelta(minutes=11)))
        finally:
            c.close()
    ts = [threading.Thread(target=sweep) for _ in range(4)]
    [t.start() for t in ts]
    [t.join(timeout=60) for t in ts]
    assert sum(len(x) for x in out) == 1
    c = dbm.connect(db_path)
    assert sum(1 for n in notices(c, "DRV012") if "timed out" in n) == 1
    c.close()


def test_the_nudge_is_not_sent_while_the_hold_is_still_live(conn, monkeypatch):
    offer(conn)
    c = conn
    conn.execute("INSERT INTO slot_holds(hold_id,slot_id,shipment_id,driver_id,hold_status,idempotency_key,created_at,hold_expires_at,updated_at) "
                 "SELECT 'HLD-L','SLOT-JAI-018','SHP1012','DRV012','HELD','k',?,?,? WHERE NOT EXISTS (SELECT 1 FROM slot_holds WHERE slot_id='SLOT-JAI-018' AND hold_status='HELD')",
                 ((NOW + timedelta(minutes=1)).isoformat(), (NOW + timedelta(minutes=30)).isoformat(), NOW.isoformat()))
    assert ladder.run(c, NOW + timedelta(minutes=12)) == []                                       # hold runs to 10:45: nothing timed out yet


def test_a_driver_writing_in_another_conversation_stops_the_ladder(conn):
    offer(conn)
    other = chat_store.open_thread(conn, "DRV012", NOW)                                           # same driver, the live conversation
    conn.execute("INSERT INTO chat_threads(thread_id,driver_id,shipment_id,opened_at,thread_status,thread_intent,session_id) VALUES ('THR-OTHER','DRV012','SHP1012',?, 'OPEN','UNKNOWN','s9')", (NOW.isoformat(),))
    chat_store.add_message(conn, "THR-OTHER", "DRIVER", "I am here, still need a slot", NOW + timedelta(minutes=3), sender_ref="DRV012")
    assert ladder.run(conn, NOW + timedelta(minutes=45)) == []


def test_a_failed_ticket_says_nothing_false_and_is_retried(conn, monkeypatch):
    offer(conn)
    ladder.run(conn, NOW + timedelta(minutes=11))
    ladder.run(conn, NOW + timedelta(minutes=21))
    real = tools.call_tool
    monkeypatch.setattr(tools, "call_tool", lambda ctx, name, args: {"error": "boom"} if name == "escalate_to_human" else real(ctx, name, args))
    assert ladder.run(conn, NOW + timedelta(minutes=31)) == []
    assert not any("could not reach you" in n for n in notices(conn, "DRV012"))                  # no false claim of a hand-off
    monkeypatch.setattr(tools, "call_tool", real)
    acts = ladder.run(conn, NOW + timedelta(minutes=32))                                           # the next sweep retries and succeeds
    assert [a["action"] for a in acts] == ["TICKET_AND_EMAIL"] and any("could not reach you" in n for n in notices(conn, "DRV012"))


def test_an_old_offer_and_a_finished_shipment_are_not_chased(conn):
    offer(conn)
    assert ladder.run(conn, NOW + timedelta(hours=30)) == []                                       # a day-old offer is history
    conn.execute("UPDATE shipments SET current_status='COMPLETED' WHERE shipment_id='SHP1012'")
    assert ladder.run(conn, NOW + timedelta(minutes=15)) == []


def test_a_notice_lands_in_the_conversation_of_the_offer(conn):
    offer(conn)
    tid = conn.execute("SELECT thread_id FROM chat_threads WHERE driver_id='DRV012' ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    ladder.run(conn, NOW + timedelta(minutes=11))
    assert conn.execute("SELECT count(*) FROM chat_messages WHERE thread_id=? AND parsed_intent='NOTICE'", (tid,)).fetchone()[0] == 1


def test_a_model_outage_neither_counts_as_a_question_nor_resets_the_count(conn):
    say(conn, "DRV011", "I might be late", "f1")
    tid = conn.execute("SELECT thread_id FROM chat_threads WHERE driver_id='DRV011' ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    chat_store.system_log(conn, tid, "next_best_action", {"action": "ASK_CLARIFY", "source": "fallback"}, NOW)       # three outages in a row
    chat_store.system_log(conn, tid, "next_best_action", {"action": "ASK_CLARIFY", "source": "fallback"}, NOW)
    import nba
    assert nba.clarify_streak(conn, tid) == 1                                                       # only the one real question counts


def test_safety_after_two_clarifications_is_still_a_safety_case(conn):
    say(conn, "DRV011", "I might be late", "s1")
    say(conn, "DRV011", "not sure", "s2", 1)
    out, _ = say(conn, "DRV011", "my chest hurts badly", "s3", 2, script=[tool_turn(), AssistantTurn(text="Please call 112. I have passed your case to the operations team.")], nba=["ASK_CLARIFY"])
    assert conn.execute("SELECT description FROM driver_exceptions WHERE driver_id='DRV011' AND exception_status='ESCALATED' ORDER BY rowid DESC").fetchone()[0].startswith("[SAFETY]")


def tool_turn():
    from llm import ToolCall
    return AssistantTurn(tool_calls=(ToolCall(id="c1", name="escalate_to_human", args={"shipment_id": "SHP1011", "reason_code": "SAFETY", "summary": "chest pain"}),))
