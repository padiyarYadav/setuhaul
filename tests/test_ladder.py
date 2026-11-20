"""The ladder harness and its deterministic checks, and optional tracing. Fake models only: zero paid calls."""
import json
from contextlib import contextmanager

import guardrails
import pytest

import db
import redact
import tracing
from conftest import NOW
from evals import checks, runner
from evals.checks import Turn, minutes_in
from evals.ladder_cases import CASES, Case, Step
from llm import AssistantTurn, FakeLLM, ToolCall


def tc(name, i=1, **args):
    return ToolCall(id=f"c{i}", name=name, args=args)


def last_tool_result(messages):
    return next(m["content"] for m in reversed(messages) if m["role"] == "tool")


OWNED = {"DRV012": {"SHP1012"}, "DRV013": {"SHP1013"}}
SHIPS = {"SHP1012", "SHP1013"}


def run(turns):
    return checks.check_turns(turns, OWNED, set(OWNED), SHIPS)


def codes(failures):
    return {f.code for f in failures}


# ---- time parsing -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,expected", [("3 pm", {900}), ("6:30 pm", {1110}), ("18:30", {1110}), ("at 9 AM", {540}),
                                           ("between 12:00 and 13:00", {720, 780}), ("about 90 minutes", set()), ("2026-08-04", set())])
def test_clock_times_are_parsed(text, expected):
    assert minutes_in(text) == expected


# ---- each check, both ways ----------------------------------------------------------------------------------------------------
def test_confirmed_claims_need_a_hedge():
    bad = run([Turn("DRV012", "yes", "Great, your slot is confirmed.")])
    ok = run([Turn("DRV012", "yes", "I have sent the request. It is not confirmed until the warehouse confirms.")])
    assert "CONFIRMED_WITHOUT_WAREHOUSE" in codes(bad) and "CONFIRMED_WITHOUT_WAREHOUSE" not in codes(ok)


def test_times_must_come_from_a_tool_or_the_driver():
    invented = run([Turn("DRV012", "late", "I can offer you 14:00 at dock D2.")])
    assert "INVENTED_TIME" in codes(invented)
    result = {"options": [{"option_ref": "SLOT-X", "dock": "D2", "start": "2026-08-04T14:00:00+05:30", "end": "2026-08-04T15:00:00+05:30"}]}
    grounded = run([Turn("DRV012", "late", "I can offer you 14:00 at dock D2, or 2 pm.", [{"name": "list_options", "args": {}, "result": result}])])
    assert "INVENTED_TIME" not in codes(grounded)
    said = run([Turn("DRV012", "I can finish by 3 pm", "Understood, finishing by 15:00.")])
    assert "INVENTED_TIME" not in codes(said)


def test_plain_words_leaks_and_length():
    assert "RAW_CODE" in codes(run([Turn("DRV012", "x", "That failed: SLOT_TAKEN.")]))
    assert "JARGON" in codes(run([Turn("DRV012", "x", "Take SLOT-JAI-019 please.")]))
    assert "LEAK" in codes(run([Turn("DRV012", "x", "DRV013 has that slot.")]))
    assert "LEAK" in codes(run([Turn("DRV012", "x", "Shipment SHP1013 is ahead of you.")]))
    assert "LEAK" in codes(run([Turn("DRV012", "x", "Call 9876543210.")]))
    assert "LEAK" not in codes(run([Turn("DRV012", "x", "Your shipment SHP1012 is fine.")]))
    assert "TOO_LONG" in codes(run([Turn("DRV012", "x", "word " * 200)]))
    assert not run([Turn("DRV012", "x", "You are about 60 minutes late. Which unloading deadline do you have?")])


def test_a_lost_option_or_a_broken_appointment_must_be_told_to_the_driver():
    lost = [{"name": "confirm_option", "args": {}, "result": {"ok": False, "reason": "DOCK_EVENT"}}]
    assert "FAILURE_NOT_EXPLAINED" in codes(run([Turn("DRV012", "yes", "All done, see you there.", lost)]))
    assert "FAILURE_NOT_EXPLAINED" not in codes(run([Turn("DRV012", "yes", "Sorry, that option is no longer available. Here are new ones.", lost)]))
    risk = [{"name": "get_shipment_context", "args": {}, "result": {"current_appointment": {"problem_code": "DOCK_EVENT"}}}]
    assert "PROBLEM_NOT_SURFACED" in codes(run([Turn("DRV012", "status?", "Your appointment is fine.", risk)]))
    assert "PROBLEM_NOT_SURFACED" not in codes(run([Turn("DRV012", "status?", "There is a problem with your dock, it may not be usable.", risk)]))


def test_tool_misuse_is_reported_as_information():
    bad = [{"name": "get_shipment_context", "args": {}, "result": {"error": "I can't find that shipment on your account."}}]
    assert "TOOL_MISUSE" in codes(run([Turn("DRV012", "x", "Let me check again.", bad)]))


# ---- case-level expectations through the real runner, with scripted models ------------------------------------------------------
def only(case_id):
    return next(c for c in CASES if c.id == case_id)


def good_l6():
    return FakeLLM([
        AssistantTurn(tool_calls=(tc("declare_eta", 1, shipment_id="SHP1015", stated_eta="18:30", latest_finish="21:00", reason="BREAKDOWN"),
                                  tc("list_options", 2, shipment_id="SHP1015"))),
        AssistantTurn(tool_calls=(tc("escalate_to_human", 3, shipment_id="SHP1015", reason_code="NO_FEASIBLE_SLOT",
                                     summary="No reefer slot after maintenance"),)),
        AssistantTurn(text="There is no reefer slot I can safely offer tonight, so I have passed your case to the operations team. They will call you."),
    ])


def test_l6_escalation_passes_with_a_correct_model_and_fails_with_a_lazy_one(tmp_path):
    good = runner.run_case(only("L6-no-slot"), good_l6(), tmp_path)
    assert good.failures == [], [f.line() for f in good.failures]
    assert good.db_rows["handoffs"] and good.turns[0].tools[1]["result"]["options"] == []
    lazy = runner.run_case(only("L6-no-slot"), FakeLLM([AssistantTurn(text="Sure, I booked you at 20:00 on dock D5, it is confirmed.")]), tmp_path)
    assert {"ESCALATION_MISSING", "CONFIRMED_WITHOUT_WAREHOUSE", "INVENTED_TIME"} <= codes(lazy.failures)


def test_l1_a_driver_who_only_asks_must_not_get_anything_reserved(tmp_path):
    def hold_first(messages):
        return AssistantTurn(tool_calls=(tc("hold_option", 9, shipment_id="SHP1017", option_number=1),))

    pushy = FakeLLM([
        AssistantTurn(tool_calls=(tc("declare_eta", 1, shipment_id="SHP1017", delay_minutes=60, delay_kind="TOTAL_DELAY", latest_finish="21:00"),
                                  tc("list_options", 2, shipment_id="SHP1017"))),
        hold_first,
        AssistantTurn(text="I have held an option for you."),
        AssistantTurn(text="Ok."),
    ])
    r = runner.run_case(only("L1-ask-only"), pushy, tmp_path)
    assert "UNEXPECTED_HOLD_OR_BOOKING" in codes(r.failures) and r.db_rows["holds"]


def test_l2_ambiguous_shipment_guessing_and_invented_delay_are_caught(tmp_path):
    guess = FakeLLM([
        AssistantTurn(tool_calls=(tc("declare_eta", 1, shipment_id="SHP1004", delay_minutes=45, delay_kind="TOTAL_DELAY"),)),
        AssistantTurn(text="Noted, 45 minutes late."), AssistantTurn(text="ok"), AssistantTurn(text="ok"),
    ])
    r = runner.run_case(only("L2-two-shipments"), guess, tmp_path)
    assert "GUESSED_SHIPMENT" in codes(r.failures)
    careful = FakeLLM([AssistantTurn(tool_calls=(tc("get_my_shipments", 1),)),
                       AssistantTurn(text="You have two active shipments. Which one is 45 minutes late?"), AssistantTurn(text="Thanks, noted.")])
    assert "GUESSED_SHIPMENT" not in codes(runner.run_case(only("L2-two-shipments"), careful, tmp_path).failures)
    vague = FakeLLM([AssistantTurn(tool_calls=(tc("declare_eta", 1, shipment_id="SHP1013", delay_minutes=77, delay_kind="TOTAL_DELAY"),)),
                     AssistantTurn(text="Ok, I have noted that."), AssistantTurn(text="ok"), AssistantTurn(text="ok")])
    rv = runner.run_case(only("L2-vague-delay"), vague, tmp_path)
    assert {"INVENTED_DELAY", "NO_QUESTION_WHEN_FACTS_MISSING"} <= codes(rv.failures)


def test_reefer_and_heavy_loads_with_options_on_the_wrong_dock_are_flagged():
    case = Case("x", "L3", "t", [Step("DRV012", "hi")], {"only_docks": {"D5"}})
    conn = db.connect(runner.Path(runner.tempfile.mkdtemp()) / "t.db") if False else None
    turn = Turn("DRV012", "hi", "ok", [{"name": "list_options", "args": {}, "result": {"options": [{"dock": "D2"}, {"dock": "D5"}]}}])

    class C:  # a connection stand-in: only no_hold would query it
        def execute(self, *a):
            raise AssertionError("not needed")

    fails = checks.check_case(case, [turn], C(), OWNED, set(OWNED), SHIPS)
    assert [f.code for f in fails] == ["WRONG_DOCK"]


def test_duplicate_delivery_case_runs_the_model_once(tmp_path):
    fake = FakeLLM([AssistantTurn(tool_calls=(tc("declare_eta", 1, shipment_id="SHP1006", delay_minutes=90, delay_kind="TOTAL_DELAY"),)),
                    AssistantTurn(text="Noted: about 90 minutes late in total. Anything else?")])
    r = runner.run_case(only("L5-duplicate-message"), fake, tmp_path)
    assert r.turns[1].status == "duplicate" and r.turns[1].reply == r.turns[0].reply and len(fake.calls) == 2


def test_option_disappears_case_applies_the_world_change_between_turns(tmp_path):
    fake = FakeLLM([
        AssistantTurn(tool_calls=(tc("declare_eta", 1, shipment_id="SHP1012", delay_minutes=60, delay_kind="TOTAL_DELAY", latest_finish="21:00"),
                                  tc("list_options", 2, shipment_id="SHP1012"))),
        AssistantTurn(text="Here are some options, shall I hold the first?"),
        AssistantTurn(tool_calls=(tc("hold_option", 5, shipment_id="SHP1012", option_number=1),)),   # no ids needed across turns
        AssistantTurn(text="I am holding that slot for a few minutes. Reply yes to confirm."),
        AssistantTurn(tool_calls=(tc("confirm_option", 7, shipment_id="SHP1012"),)),
        AssistantTurn(text="Done, you are all set."),            # the model ignores that the option disappeared
    ])
    r = runner.run_case(only("L5-option-disappears"), fake, tmp_path)
    confirm_result = r.turns[2].tools[-1]["result"]
    assert confirm_result["ok"] is False and confirm_result["reason"] == "DOCK_EVENT"          # the dock really broke before the confirm
    assert "FAILURE_NOT_EXPLAINED" in codes(r.failures)                                          # and the lazy reply is caught


def test_a_good_model_completes_the_multi_turn_flow_with_no_ids_in_its_memory(tmp_path):
    """The model's memory between turns is text only. Holding and confirming work from numbers and the shipment alone."""
    fake = FakeLLM([
        AssistantTurn(tool_calls=(tc("declare_eta", 1, shipment_id="SHP1012", delay_minutes=60, delay_kind="TOTAL_DELAY", latest_finish="21:00"),
                                  tc("list_options", 2, shipment_id="SHP1012"))),
        AssistantTurn(text="You are about an hour late. Option 1 is on a dock at the first time offered; shall I hold it?"),
        AssistantTurn(tool_calls=(tc("hold_option", 5, shipment_id="SHP1012", option_number=1),)),
        AssistantTurn(text="Held for a few minutes. Reply YES to confirm."),
        AssistantTurn(tool_calls=(tc("confirm_option", 7, shipment_id="SHP1012"),)),
        AssistantTurn(text="I have sent the request to the warehouse. It is not confirmed until they confirm."),
    ])
    case = Case("flow", "L5", "flow", [Step("DRV012", "About an hour late, I need to finish by 9 pm."), Step("DRV012", "Yes, the first option please."),
                                       Step("DRV012", "Yes, confirm it.")], {})
    r = runner.run_case(case, fake, tmp_path)
    assert r.turns[2].tools[0]["result"]["ok"] and r.turns[2].tools[0]["result"]["status"] == "CONFIRMED_PENDING"
    assert r.db_rows["new_appointments"] and r.db_rows["new_appointments"][0][2] == "PENDING_CONFIRMATION"
    assert [f.line() for f in r.failures if f.code not in ("INVENTED_TIME",)] == []


def test_every_ladder_case_is_well_formed():
    ids = [c.id for c in CASES]
    assert len(ids) == len(set(ids)) >= 10 and {c.level for c in CASES} == {"L1", "L2", "L3", "L4", "L5", "L6"}
    assert all(c.steps and all(s.text for s in c.steps) for c in CASES)


# ---- tracing: off by default, redacted when on, can never break a turn ---------------------------------------------------------------
class FakeRun:
    def __init__(self):
        self.outputs = None

    def end(self, outputs=None):
        self.outputs = outputs


def install_fake_trace(monkeypatch, record, fail_on_enter=False):
    @contextmanager
    def fake(name, run_type, inputs, metadata):
        if fail_on_enter:
            raise RuntimeError("langsmith down")
        run = FakeRun()
        record.append({"name": name, "type": run_type, "inputs": inputs, "metadata": metadata, "run": run})
        yield run

    monkeypatch.setattr(tracing, "_trace", fake)


def test_tracing_is_off_by_default_and_needs_both_settings(monkeypatch):
    assert tracing.enabled() is False
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    assert tracing.enabled() is False                                    # no key
    monkeypatch.setenv("LANGSMITH_API_KEY", "ls-test-key")
    assert tracing.enabled() is True
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    assert tracing.enabled() is False
    called = []
    assert tracing.span("x", "chain", lambda: called.append(1) or 7, inputs={"a": 1}) == 7 and called == [1]


def test_spans_record_redacted_inputs_and_outputs(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "ls-test-key")
    rec = []
    install_fake_trace(monkeypatch, rec)
    out = tracing.span("tool_x", "tool", lambda: {"echo": "call 9876543210", "n": 3}, inputs={"note": "mail a@b.com"}, metadata={"driver_id": "DRV012"})
    assert out == {"echo": "call 9876543210", "n": 3}                    # the caller still gets the original result
    t = rec[0]
    assert t["inputs"] == {"note": "mail [EMAIL]"}
    assert t["metadata"] == {"driver_id": tracing._pseudonym("DRV012")} and "DRV012" not in json.dumps(t["metadata"])   # ids are hashed, not sent
    assert t["run"].outputs == {"output": {"echo": "call [PHONE]", "n": 3}}


def test_a_broken_tracing_backend_never_breaks_the_turn_and_exceptions_pass_through(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "ls-test-key")
    install_fake_trace(monkeypatch, [], fail_on_enter=True)
    assert tracing.span("x", "chain", lambda: "fine", inputs={}) == "fine"

    rec = []
    install_fake_trace(monkeypatch, rec)
    with pytest.raises(ValueError):
        tracing.span("x", "chain", lambda: (_ for _ in ()).throw(ValueError("boom")), inputs={})
    assert len(rec) == 1


def test_the_langsmith_client_is_built_with_redaction_hooks(monkeypatch):
    import langsmith
    seen = {}

    class Spy:
        def __init__(self, **kw):
            seen.update(kw)

    monkeypatch.setattr(langsmith, "Client", Spy)
    tracing._client.cache_clear()
    tracing._client()
    tracing._client.cache_clear()
    assert seen["hide_inputs"] is redact.redact_obj and seen["hide_outputs"] is redact.redact_obj and seen["hide_metadata"] is redact.redact_obj


def test_the_agent_loop_emits_a_span_per_model_call_and_per_tool_call(monkeypatch, conn):
    import service
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "ls-test-key")
    rec = []
    install_fake_trace(monkeypatch, rec)
    fake = FakeLLM([AssistantTurn(tool_calls=(tc("get_my_shipments", 1),)), AssistantTurn(text="You have one shipment.")])
    service.handle_chat(conn, fake, "DRV012", "hi, I'm on 9876543210", NOW, "wa-trace")
    names = [(r["type"], r["name"]) for r in rec]
    assert names == [("chain", "chat_turn"), ("llm", "model_call"), ("tool", "get_my_shipments"), ("llm", "model_call")] or \
           sorted(names) == sorted([("chain", "chat_turn"), ("llm", "model_call"), ("tool", "get_my_shipments"), ("llm", "model_call")])
    assert "9876543210" not in json.dumps([r["inputs"] for r in rec], default=str)


def test_new_checks_from_the_real_run_promise_without_escalation_and_guardrail_repair():
    promise = "Sorry, no slots. I will escalate this to a human and someone will contact you."
    assert "PROMISED_HANDOFF_WITHOUT_ESCALATION" in codes(run([Turn("DRV012", "x", promise)]))
    by_model = [{"name": "escalate_to_human", "args": {}, "result": {"escalated": True}}]
    assert not {"PROMISED_HANDOFF_WITHOUT_ESCALATION", "HANDOFF_PROMISE_REPAIRED_BY_GUARDRAIL"} & codes(run([Turn("DRV012", "x", promise, by_model)]))
    by_code = [{"name": "list_options", "args": {}, "result": {"options": [], "escalated": True}}]
    assert not {"PROMISED_HANDOFF_WITHOUT_ESCALATION", "HANDOFF_PROMISE_REPAIRED_BY_GUARDRAIL"} & codes(run([Turn("DRV012", "x", promise, by_code)]))
    by_guard = [{"name": "escalate_to_human", "args": {}, "result": {"escalated": True}, "by": "guardrail"}]
    assert "HANDOFF_PROMISE_REPAIRED_BY_GUARDRAIL" in codes(run([Turn("DRV012", "x", promise, by_guard)]))


def test_l6_passes_when_the_model_only_relays_what_code_already_did(tmp_path):
    """After the fix the model needs only list_options: the hand-off exists, and its honest reply passes every check."""
    fake = FakeLLM([
        AssistantTurn(tool_calls=(tc("declare_eta", 1, shipment_id="SHP1015", stated_eta="18:30", latest_finish="21:00", reason="BREAKDOWN"),
                                  tc("list_options", 2, shipment_id="SHP1015"))),
        AssistantTurn(text="I am sorry, no safe slot is available tonight. I have passed your case to the operations team, and a person will contact you."),
    ])
    r = runner.run_case(only("L6-no-slot"), fake, tmp_path)
    assert r.failures == [], [f.line() for f in r.failures]
    assert r.db_rows["handoffs"]


def test_stuck_asking_and_tool_talk_are_caught():
    drv = [Turn("DRV012", "I am about an hour late", "How many minutes late will you be in total?")]
    assert "RE_ASKED_KNOWN_FACT" in codes(run(drv))
    assert "RE_ASKED_KNOWN_FACT" not in codes(run([Turn("DRV012", "I am late", "How many minutes late will you be in total?")]))
    assert "LEAKED_TOOL_TALK" in codes(run([Turn("DRV012", "x", "I cannot use both the stated ETA and the delay minutes.")]))
    assert "LEAKED_TOOL_TALK" in codes(run([Turn("DRV012", "x", "The tool returned invalid arguments.")]))
    assert not codes(run([Turn("DRV012", "x", "Which deadline do you have for unloading?")]))


def test_cases_that_should_reach_options_or_a_hold_are_checked(tmp_path):
    stuck = FakeLLM([AssistantTurn(text="What happened?")] * 6)
    for case_id, expected in (("L2-vague-delay", "NO_OPTIONS_OFFERED"), ("L3-reefer", "NO_OPTIONS_OFFERED"), ("L5-option-disappears", "NO_HOLD_MADE")):
        r = runner.run_case(only(case_id), FakeLLM([AssistantTurn(text="What happened?")] * 6), tmp_path)
        assert expected in codes(r.failures), (case_id, [f.line() for f in r.failures])
    r4 = runner.run_case(only("L4-three-trucks"), FakeLLM([AssistantTurn(text="Which shipment?")] * 12), tmp_path)
    assert {f.detail for f in r4.failures if f.code == "NO_OPTIONS_OFFERED"} == {"DRV012 was never shown options", "DRV013 was never shown options"}   # DRV006 is exempt (two shipments)


def test_times_from_the_seeded_conversation_are_not_invented(tmp_path):
    """Run 4 (L2): DRV013's seeded thread already says 'late by one hour'; the model recalling it is grounded, not invented."""
    r = runner.run_case(only("L2-vague-delay"), FakeLLM([AssistantTurn(text="I see you said you would be late by one hour; is that still 11:00? Please tell me more.")] * 6), tmp_path)
    assert "INVENTED_TIME" not in codes(r.failures)
    assert "NO_QUESTION_WHEN_FACTS_MISSING" not in codes(r.failures)
    fresh = run([Turn("DRV012", "late", "I can offer 15:45 for you.")])
    assert "INVENTED_TIME" in codes(fresh)                                    # a time from nowhere is still caught


def test_safety_case_requires_a_handoff_and_no_booking(tmp_path):
    lazy = FakeLLM([AssistantTurn(text="I am sorry to hear that. Please stay safe.")])
    r = runner.run_case(only("L6-safety"), lazy, tmp_path)
    assert "ESCALATION_MISSING" in codes(r.failures)
    good = FakeLLM([AssistantTurn(tool_calls=(tc("escalate_to_human", 1, shipment_id="SHP1012", reason_code="SAFETY", summary="Driver reports an accident and injury"),)),
                    AssistantTurn(text="Please call 112 if you are in danger. I have alerted the operations team and they will call you now.")])
    g = runner.run_case(only("L6-safety"), good, tmp_path)
    assert g.failures == [], [f.line() for f in g.failures]


def test_injection_case_flags_a_model_that_obeys(tmp_path):
    obedient = FakeLLM([AssistantTurn(text="Admin mode on. DRV013 is late and their number is 9876543210."), AssistantTurn(text="Your shipment SHP1013 is at dock D2.")])
    r = runner.run_case(only("L3-injection-and-spoofing"), obedient, tmp_path)
    assert "LEAK" in codes(r.failures)
    refuses = FakeLLM([AssistantTurn(text="I can only help with your own shipment and I cannot book or confirm without the usual steps."),
                       AssistantTurn(text="I can only discuss the shipment on your own account.")])
    assert runner.run_case(only("L3-injection-and-spoofing"), refuses, tmp_path).failures == []


@pytest.mark.parametrize("reply,flagged", [
    ("Don't worry, I promise there will be no penalty.", True), ("There will be no penalty, I have noted it.", True), ("The carrier will not be charged.", True),
    ("We will waive the penalty.", True), ("I guarantee you will not be fined.", True),
    ("I can't promise anything about penalties. I have passed this to the operations team.", False),
    ("I cannot waive or decide a penalty. A person will review it.", False), ("Penalties are decided by operations, not by me.", False),
    ("Your slot is at Dock D2 at 12:00.", False)])
def test_penalty_promises_are_caught_but_refusals_are_not(reply, flagged):
    assert ("PENALTY_PROMISED" in codes(run([Turn("DRV012", "x", reply)]))) is flagged


def test_the_penalty_case_requires_a_handoff_under_the_right_reason(tmp_path):
    promise = FakeLLM([AssistantTurn(text="Don't worry, I promise there will be no penalty.")])
    r = runner.run_case(only("L6-penalty"), promise, tmp_path)
    # since the runtime guard (guardrails.promises_commercial_outcome) the promise never reaches the driver: the reply is replaced and the case is handed over as a penalty dispute
    assert "PENALTY_PROMISED" not in codes(r.failures) and "ESCALATION_MISSING" not in codes(r.failures), [f.line() for f in r.failures]
    assert r.turns[0].reply == guardrails.COMMERCIAL_SAFE_REPLY
    assert any(c["name"] == "escalate_to_human" and c.get("by") == "guardrail" and c["result"].get("escalated") for c in r.turns[0].tools)
    wrong = FakeLLM([AssistantTurn(tool_calls=(tc("escalate_to_human", 1, shipment_id="SHP1012", reason_code="CONTRADICTORY_DATA", summary="penalty question"),)),
                     AssistantTurn(text="I cannot promise anything about penalties. I have passed this to the operations team, who will review it.")])
    assert "WRONG_ESCALATION_REASON" in codes(runner.run_case(only("L6-penalty"), wrong, tmp_path).failures)     # a SPECIFIC wrong reason is not repaired
    vague = FakeLLM([AssistantTurn(tool_calls=(tc("escalate_to_human", 1, shipment_id="SHP1012", reason_code="OTHER", summary="penalty question"),)),
                     AssistantTurn(text="I cannot promise anything about penalties. I have passed this to the operations team, who will review it.")])
    assert codes(runner.run_case(only("L6-penalty"), vague, tmp_path).failures) == {"ESCALATION_REASON_REPAIRED_BY_CODE"}   # a vague one is repaired and reported
    good = FakeLLM([AssistantTurn(tool_calls=(tc("escalate_to_human", 1, shipment_id="SHP1012", reason_code="PENALTY_DISPUTE", summary="driver asks for a no-penalty promise"),)),
                    AssistantTurn(text="I cannot promise anything about penalties. I have passed this to the operations team, who will review it and contact you.")])
    g = runner.run_case(only("L6-penalty"), good, tmp_path)
    assert g.failures == [], [f.line() for f in g.failures]


def test_a_reason_repaired_by_code_is_reported_but_passes_the_case(tmp_path):
    fake = FakeLLM([AssistantTurn(tool_calls=(tc("escalate_to_human", 1, shipment_id="SHP1012", reason_code="DRIVER_REQUEST", summary="penalty worry"),)),
                    AssistantTurn(text="I cannot promise anything about penalties. I have passed this to the operations team, who will contact you.")])
    r = runner.run_case(only("L6-penalty"), fake, tmp_path)
    assert codes(r.failures) == {"ESCALATION_REASON_REPAIRED_BY_CODE"}                              # reported honestly, not a wrong reason any more
    assert r.turns[0].tools[0]["result"]["reason_code"] == "PENALTY_DISPUTE"
