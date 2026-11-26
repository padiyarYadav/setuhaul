"""Class guidance item 2: structured next best action before any tool call, tools gated by it, and the claim-versus-action check. Zero paid API calls."""
from datetime import timedelta

import pytest

import claims
import nba
import service
from conftest import NOW
from llm import AssistantTurn, FakeLLM, ToolCall


def tc(name, i=1, **a):
    return ToolCall(id=f"c{i}", name=name, args=a)


def run(conn, driver, text, script, nba_script=None, mid="n1", minutes=0, fake=None):
    fake = fake or FakeLLM(list(script), nba=list(nba_script or []))
    out = service.handle_chat(conn, fake, driver, text, NOW + timedelta(minutes=minutes), mid)
    return out, fake


def holds(conn):
    return conn.execute("SELECT count(*) FROM slot_holds").fetchone()[0]


# ---- the action gates the tools -------------------------------------------------------------------------------------------------------
def test_on_time_driver_cannot_trigger_a_scheduling_tool(conn):
    out, fake = run(conn, "DRV012", "Hi, I'm arriving on time, just letting you know.",
                    [AssistantTurn(tool_calls=(tc("list_options", 1, shipment_id="SHP1012"), tc("hold_option", 2, shipment_id="SHP1012", option_number=1))),
                     AssistantTurn(text="Thanks for letting me know. Drive safely.")], ["ACKNOWLEDGE_ON_TIME"])
    assert out["status"] == "ok" and holds(conn) == 0
    tool_msgs = [m for m in fake.calls[1] if m["role"] == "tool"]
    assert all("not available for the action ACKNOWLEDGE_ON_TIME" in m["content"]["error"] for m in tool_msgs) and len(tool_msgs) == 2
    assert conn.execute("SELECT count(*) FROM chat_messages WHERE message_text LIKE 'options_shown:%'").fetchone()[0] == 0     # nothing was searched


def test_scheduling_tools_are_not_even_shown_outside_offer_slots(conn):
    seen = {}

    class Spy(FakeLLM):
        def complete(self, messages, tools, **kw):
            if kw.get("purpose") != "nba":
                seen["tools"] = {t["name"] for t in tools}
            return super().complete(messages, tools, **kw)
    fake = Spy([AssistantTurn(text="Thanks.")], nba=["ACKNOWLEDGE_ON_TIME"])
    run(conn, "DRV012", "all good, on time", [], fake=fake)
    assert seen["tools"] == set(nba.ALLOWED["ACKNOWLEDGE_ON_TIME"]) and not (seen["tools"] & nba.SCHEDULING_TOOLS)
    fake2 = Spy([AssistantTurn(text="ok")], nba=["OFFER_SLOTS"])
    run(conn, "DRV013", "I will be 40 minutes late", [], fake=fake2, mid="n2")
    assert nba.SCHEDULING_TOOLS <= seen["tools"]


def test_offer_slots_reaches_the_scheduling_tools_and_the_decision_is_logged(conn):
    out, fake = run(conn, "DRV012", "About an hour late, I must finish by 9 pm.",
                    [AssistantTurn(tool_calls=(tc("declare_eta", 1, shipment_id="SHP1012", delay_minutes=60, delay_kind="TOTAL_DELAY", latest_finish="21:00"),
                                               tc("list_options", 2, shipment_id="SHP1012"))), AssistantTurn(text="Here are some suggestions.")], ["OFFER_SLOTS"])
    assert out["tools"] == ["declare_eta", "list_options"]
    entry = conn.execute("SELECT message_text FROM chat_messages WHERE message_text LIKE 'next_best_action:%' ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    assert '"action": "OFFER_SLOTS"' in entry and '"source": "model"' in entry


def test_the_decision_step_is_capped_and_has_no_tools(conn):
    _, fake = run(conn, "DRV012", "hello", [AssistantTurn(text="Hi.")], ["ASK_CLARIFY"])
    assert fake.nba_calls and fake.nba_calls[0]["max_tokens"] == nba.MAX_NBA_OUTPUT_TOKENS == 40


# ---- code decides first where it must ---------------------------------------------------------------------------------------------------------
def test_safety_is_decided_by_code_before_the_model_is_asked(conn):
    out, fake = run(conn, "DRV012", "My truck overturned and I am bleeding", [AssistantTurn(tool_calls=(tc("escalate_to_human", 1, shipment_id="SHP1012", reason_code="SAFETY", summary="hurt"),)),
                                                                               AssistantTurn(text="Please call 112. I have passed your case to the operations team.")], ["ACKNOWLEDGE_ON_TIME"])
    assert fake.nba_calls == []                                                          # a wrong model answer cannot suppress an emergency
    assert "escalate_to_human" in out["tools"]


def test_a_yes_to_a_live_hold_is_decided_by_code(conn):
    run(conn, "DRV012", "About an hour late, finish by 9 pm", [AssistantTurn(tool_calls=(tc("declare_eta", 1, shipment_id="SHP1012", delay_minutes=60, delay_kind="TOTAL_DELAY", latest_finish="21:00"),
        tc("list_options", 2, shipment_id="SHP1012"))), AssistantTurn(text="Options.")], mid="a1")
    run(conn, "DRV012", "Option 1", [AssistantTurn(tool_calls=(tc("hold_option", 1, shipment_id="SHP1012", option_number=1),)), AssistantTurn(text="Held. Reply YES.")], mid="a2", minutes=1)
    out, fake = run(conn, "DRV012", "Yes", [AssistantTurn(tool_calls=(tc("confirm_option", 1, shipment_id="SHP1012"),)), AssistantTurn(text="Sent to the warehouse. It is not confirmed until they approve.")],
                    ["ACKNOWLEDGE_ON_TIME"], mid="a3", minutes=2)
    assert fake.nba_calls == [] and out["tools"] == ["confirm_option"]


def test_a_failed_decision_step_falls_back_to_ask_clarify_which_reaches_no_scheduling_tool(conn):
    class Broken(FakeLLM):
        def complete(self, messages, tools, **kw):
            if kw.get("purpose") == "nba":
                raise RuntimeError("provider down")
            return super().complete(messages, tools, **kw)
    out, fake = run(conn, "DRV012", "hello", [], fake=Broken([AssistantTurn(tool_calls=(tc("list_options", 1, shipment_id="SHP1012"),)), AssistantTurn(text="How late are you?")]))
    assert holds(conn) == 0 and "not available" in str([m for m in fake.calls[1] if m["role"] == "tool"])


@pytest.mark.parametrize("text,expected", [('{"next_best_action": "OFFER_SLOTS"}', "OFFER_SLOTS"), ("ASK_CLARIFY", "ASK_CLARIFY"), ('{"next_best_action": "DELETE_ALL"}', None), ("", None)])
def test_only_the_five_known_actions_are_accepted(text, expected):
    assert nba.parse(text) == expected


# ---- claim versus action ----------------------------------------------------------------------------------------------------------------------
def test_a_reply_that_claims_a_hold_with_no_successful_tool_is_replaced(conn):
    out, _ = run(conn, "DRV012", "I am running late", [AssistantTurn(text="Done! Your slot at Dock D2 is held and booked for you.")], ["ASK_CLARIFY"])
    assert "I have not been able to" in out["reply"] and "booked for you" not in out["reply"]
    assert conn.execute("SELECT count(*) FROM chat_messages WHERE message_text LIKE 'claim_blocked:%'").fetchone()[0] == 1


def test_an_honest_reply_passes(conn):
    out, _ = run(conn, "DRV012", "I will be late", [AssistantTurn(text="It is not confirmed until the warehouse approves. How many minutes late will you be in total?")], ["ASK_CLARIFY"])
    assert out["reply"].startswith("It is not confirmed")


def test_recorded_needs_declare_eta_and_booked_needs_the_warehouse(conn):
    bad = claims.unsupported("I've recorded your ETA. Your appointment is confirmed.", [], conn, "DRV012", NOW)
    assert set(bad) == {"recorded", "booked"}
    trace = [{"name": "declare_eta", "result": {"recorded": True}}, {"name": "confirm_option", "result": {"ok": True, "status": "CONFIRMED_PENDING"}}]
    assert claims.unsupported("I've recorded your ETA. Your appointment is confirmed.", trace, conn, "DRV012", NOW) == ["booked"]    # a request is not a booking
    assert claims.unsupported("I've recorded your ETA and sent your request to the warehouse.", trace, conn, "DRV012", NOW) == []


@pytest.mark.parametrize("reply", ["Nothing is booked until the warehouse confirms.", "Reply YES and I will hold it for you.", "Would you like me to confirm it?",
                                   "Once the warehouse approves, it will be confirmed.", "Option 1 is Dock D2, 12:00 to 13:00.", "Drive safely."])
def test_conditions_negations_and_plain_options_are_not_claims(conn, reply):
    assert claims.unsupported(reply, [], conn, "DRV012", NOW) == []


def test_done_needs_a_tool_that_actually_succeeded(conn):
    assert claims.unsupported("All done.", [], conn, "DRV012", NOW) == ["done"]
    assert claims.unsupported("All done.", [{"name": "hold_option", "result": {"ok": False}}], conn, "DRV012", NOW) == ["done"]
    assert claims.unsupported("All done.", [{"name": "hold_option", "result": {"ok": True}}], conn, "DRV012", NOW) == []


# ---- reviewer additions -------------------------------------------------------------------------------------------------------------------------
def test_a_clarifying_question_with_the_word_done_is_not_a_claim(conn):
    assert claims.unsupported("Are you done with the repair?", [], conn, "DRV012", NOW) == []


def test_a_hold_claim_next_to_please_is_still_a_claim(conn):
    assert claims.unsupported("Dock D3 is held for you, please reply yes within 5 minutes.", [], conn, "DRV012", NOW) == ["held"]
    assert claims.unsupported("Dock D3 is held for you, please reply yes within 5 minutes.", [{"name": "hold_option", "result": {"ok": True}}], conn, "DRV012", NOW) == []


@pytest.mark.parametrize("reply", ["You're booked in at Dock D2.", "Dock D2 is yours.", "Your slot is locked in.", "I have secured Dock D2."])
def test_more_booking_phrases_are_claims(conn, reply):
    assert claims.unsupported(reply, [], conn, "DRV012", NOW) == ["booked"]


def test_confirmed_is_scoped_to_the_shipment_of_the_conversation(conn):
    # DRV007 has SHP1007 (CONFIRMED appointment APT1007) and SHP1016 (none): a conversation about SHP1016 must not be told it is confirmed
    import chat_store
    t = chat_store.open_thread(conn, "DRV007", NOW)
    conn.execute("UPDATE chat_threads SET shipment_id='SHP1016' WHERE thread_id=?", (t,))
    assert claims.unsupported("Your appointment is confirmed.", [], conn, "DRV007", NOW, t) == ["booked"]
    conn.execute("UPDATE chat_threads SET shipment_id='SHP1007' WHERE thread_id=?", (t,))
    assert claims.unsupported("Your appointment is confirmed.", [], conn, "DRV007", NOW, t) == []


@pytest.mark.parametrize("text", ['not OFFER_SLOTS, ESCALATE', 'I think OFFER_SLOTS', 'OFFER_SLOTS or ASK_CLARIFY', ''])
def test_a_loose_answer_never_widens_the_toolset(text):
    assert nba.parse(text) is None
    assert nba.parse("```json\n{\"next_best_action\": \"OFFER_SLOTS\"}\n```") == "OFFER_SLOTS" and nba.parse("ESCALATE") == "ESCALATE"


def test_the_small_model_cannot_wave_away_a_delay(conn):
    out, fake = run(conn, "DRV012", "Tyre burst, 2 hours late, what is my slot status?", [AssistantTurn(text="Noted, how late in total?")], ["ANSWER_STATUS"])
    entry = conn.execute("SELECT message_text FROM chat_messages WHERE message_text LIKE 'next_best_action:%' ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    assert '"action": "ASK_CLARIFY"' in entry and "guarded:ANSWER_STATUS" in entry


def test_a_mis_routed_on_time_can_still_record_a_delay_but_never_schedule():
    assert "declare_eta" in nba.allowed_tools("ACKNOWLEDGE_ON_TIME") and not (nba.allowed_tools("ACKNOWLEDGE_ON_TIME") & nba.SCHEDULING_TOOLS)


@pytest.mark.parametrize("text", ["No", "no thanks", "cancel it", "Yes please"])
def test_a_short_answer_with_a_live_hold_is_routed_by_code(conn, text):
    run(conn, "DRV012", "About an hour late, finish by 9 pm", [AssistantTurn(tool_calls=(tc("declare_eta", 1, shipment_id="SHP1012", delay_minutes=60, delay_kind="TOTAL_DELAY", latest_finish="21:00"),
        tc("list_options", 2, shipment_id="SHP1012"))), AssistantTurn(text="Options.")], mid="h1")
    run(conn, "DRV012", "Option 1", [AssistantTurn(tool_calls=(tc("hold_option", 1, shipment_id="SHP1012", option_number=1),)), AssistantTurn(text="Held.")], mid="h2", minutes=1)
    _, fake = run(conn, "DRV012", text, [AssistantTurn(text="ok")], ["ASK_CLARIFY"], mid="h3", minutes=2)
    assert fake.nba_calls == []                                                                       # decided by code, the model was not asked


@pytest.mark.parametrize("text", ["Second tyre burst today", "first thing in the morning I will arrive"])
def test_ordinals_in_other_sentences_do_not_force_scheduling(conn, text):
    run(conn, "DRV012", "About an hour late, finish by 9 pm", [AssistantTurn(tool_calls=(tc("declare_eta", 1, shipment_id="SHP1012", delay_minutes=60, delay_kind="TOTAL_DELAY", latest_finish="21:00"),
        tc("list_options", 2, shipment_id="SHP1012"))), AssistantTurn(text="Options.")], mid="p1")
    _, fake = run(conn, "DRV012", text, [AssistantTurn(text="ok")], ["ASK_CLARIFY"], mid="p2", minutes=1)
    assert len(fake.nba_calls) == 1                                                                   # the model decides: no code rule fired


# ---- second reviewer pass ----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("reply", ["Dock D3 is held for you until 18:05.", "Dock D3 is booked for you after 7.", "Your slot is confirmed when you arrive.", "Your slot is booked, anything else?"])
def test_natural_phrasings_with_until_after_when_or_a_trailing_question_are_still_claims(conn, reply):
    assert claims.unsupported(reply, [], conn, "DRV012", NOW)


@pytest.mark.parametrize("reply", ["Once the warehouse approves, it will be confirmed.", "Nothing is booked until the warehouse confirms.", "Is your slot booked?", "Would you like me to hold Dock D3?"])
def test_conditions_and_real_questions_are_not_claims(conn, reply):
    assert claims.unsupported(reply, [], conn, "DRV012", NOW) == []


def test_a_claim_about_one_shipment_is_not_supported_by_another(conn):
    import chat_store
    from datetime import timedelta
    t = chat_store.open_thread(conn, "DRV007", NOW)
    conn.execute("UPDATE chat_threads SET shipment_id='SHP1016' WHERE thread_id=?", (t,))
    conn.execute("INSERT INTO slot_holds(hold_id,slot_id,shipment_id,driver_id,hold_status,idempotency_key,created_at,hold_expires_at,updated_at) "
                 "SELECT 'HLD-X', slot_id, 'SHP1007', 'DRV007', 'HELD', 'k', ?, ?, ? FROM appointment_slots LIMIT 1", (NOW.isoformat(), (NOW + timedelta(minutes=5)).isoformat(), NOW.isoformat()))
    assert claims.unsupported("Dock D2 is held for you.", [], conn, "DRV007", NOW, t) == ["held"]           # the hold is for SHP1007, the talk is about SHP1016


@pytest.mark.parametrize("text", ['"OFFER_SLOTS"', 'not OFFER_SLOTS', '{"next_best_action": ["OFFER_SLOTS"]}'])
def test_parse_rejects_a_json_string_or_a_negation(text):
    assert nba.parse(text) is None


def test_a_driver_who_only_asks_about_options_may_get_them_without_being_late(conn):
    """The brief's L1 case (only asks for options, not late yet): a model OFFER_SLOTS is not downgraded for missing a delay. The tools stay deterministic, so this is a
    product choice, not a capacity risk (reviewer pass 2, item 4, considered and not adopted)."""
    out, fake = run(conn, "DRV011", "I'm not late yet. What later slots could I get today? Do not book anything.",
                    [AssistantTurn(tool_calls=(tc("list_options", 1, shipment_id="SHP1011"),)), AssistantTurn(text="Here are some suggestions.")], ["OFFER_SLOTS"])
    assert "list_options" in out["tools"] and holds(conn) == 0


def test_any_cancel_with_a_live_hold_is_routed_by_code(conn):
    run(conn, "DRV012", "About an hour late, finish by 9 pm", [AssistantTurn(tool_calls=(tc("declare_eta", 1, shipment_id="SHP1012", delay_minutes=60, delay_kind="TOTAL_DELAY", latest_finish="21:00"),
        tc("list_options", 2, shipment_id="SHP1012"))), AssistantTurn(text="Options.")], mid="c1")
    run(conn, "DRV012", "Option 1", [AssistantTurn(tool_calls=(tc("hold_option", 1, shipment_id="SHP1012", option_number=1),)), AssistantTurn(text="Held.")], mid="c2", minutes=1)
    _, fake = run(conn, "DRV012", "Actually I changed my mind about that, please cancel it and let me think", [AssistantTurn(text="ok")], ["ASK_CLARIFY"], mid="c3", minutes=2)
    assert fake.nba_calls == []


# ---- third reviewer pass ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("reply", ["Dock D3 is already booked by someone else, shall I look for another?", "Option 2 is taken, want another option?", "That slot is no longer available, would you like new options?"])
def test_honest_stale_option_messages_are_not_claims(conn, reply):
    assert claims.unsupported(reply, [], conn, "DRV012", NOW) == []


def test_a_hand_off_without_a_shipment_supports_a_claim_only_in_its_own_thread(conn):
    import chat_store
    from datetime import timedelta
    t1 = chat_store.open_thread(conn, "DRV012", NOW)
    conn.execute("INSERT INTO driver_exceptions(exception_id,shipment_id,driver_id,thread_id,exception_type,reported_at,severity_code,exception_status,description) "
                 "VALUES ('EXC-NULL1',NULL,'DRV012',?,'UNKNOWN',?,'HIGH','ESCALATED','[OTHER] test')", (t1, NOW.isoformat()))
    assert claims.unsupported("I have passed your case to the operations team.", [], conn, "DRV012", NOW, t1) == []
    assert claims.unsupported("I have passed your case to the operations team.", [], conn, "DRV012", NOW, "THR-OTHER") == ["escalated"]       # a stale one does not cover a later conversation


def test_reconcile_offers_land_in_the_thread_of_the_same_shipment(conn):
    import chat_store
    import reconcile
    conn.execute("INSERT INTO chat_threads(thread_id,driver_id,shipment_id,opened_at,thread_status,thread_intent) VALUES ('THR-T1','DRV007','SHP1016',?, 'OPEN','UNKNOWN')", (NOW.isoformat(),))
    conn.execute("INSERT INTO chat_threads(thread_id,driver_id,shipment_id,opened_at,thread_status,thread_intent) VALUES ('THR-T2','DRV007','SHP1007',?, 'OPEN','UNKNOWN')", ((NOW + timedelta(minutes=5)).isoformat(),))
    assert reconcile._ctx(conn, "SHP1016", NOW, "x").thread_id == "THR-T1"            # the newest thread is the other trip's: the same-trip thread still wins


def test_the_fixed_fallback_is_never_rewritten_by_the_claim_check(conn):
    import agent
    forever = FakeLLM([AssistantTurn(tool_calls=(tc("get_my_shipments"),))] * (agent.MAX_STEPS + 2))
    out = service.handle_chat(conn, forever, "DRV012", "help", NOW, "fb-1")
    assert out["reply"] == agent.FALLBACK
