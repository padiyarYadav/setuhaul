"""OpenRouter adapter and PII redaction, against a mocked transport: no network, no key, zero cost."""
import json
import logging

import httpx
import pytest

import redact
import service
import tools
from conftest import NOW
from llm import AssistantTurn
from llm_openrouter import LLMError, OpenRouterLLM

KEY = "sk-or-test-SECRETKEY-0123456789"


def ok_response(content="hello", tool_calls=None, tokens=50):
    msg = {"role": "assistant", "content": content}
    if tool_calls is not None:
        msg["tool_calls"] = tool_calls
    return httpx.Response(200, json={"choices": [{"message": msg}], "usage": {"total_tokens": tokens}})


def make(handler, **kw):
    return OpenRouterLLM(KEY, "test/model", client=httpx.Client(transport=httpx.MockTransport(handler)), **kw)


SCHEMAS = tools.schemas()


# ---- redaction -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("call me on 9876543210", "call me on [PHONE]"),
    ("my number is +91 98765 43210 ok", "my number is [PHONE] ok"),
    ("office +91-124-5001209", "office [PHONE]"),
    ("mail me at ravi.k@example.com please", "mail me at [EMAIL] please"),
    ("truck RJ14 GB 4521 broke down", "truck [VEHICLE_REG] broke down"),
    ("licence RJ14 20110012345", "licence [LICENCE]"),
])
def test_pii_is_redacted(text, expected):
    assert redact.redact_text(text) == expected


@pytest.mark.parametrize("text", ["arrive 2026-08-04T10:15:00+05:30", "SHP1012 on SLOT-JAI-019 dock D2", "about 90 minutes late",
                                  "reach by 19:30 near Neemrana", "APT1005 HLD-ab12cd34ef56 ETA-0011223344", "load 20500 kg"])
def test_ids_times_and_numbers_are_left_alone(text):
    assert redact.redact_text(text) == text


def test_redact_obj_walks_nested_structures():
    r = redact.redact_obj({"a": ["call 9876543210", {"b": "x@y.com"}], "n": 5})
    assert r == {"a": ["call [PHONE]", {"b": "[EMAIL]"}], "n": 5}


# ---- request/response shape ------------------------------------------------------------------------------------------------
def test_request_carries_tools_redacted_text_and_json_tool_results():
    seen = {}

    def handler(req):
        seen["auth"], seen["body"] = req.headers["authorization"], json.loads(req.content)
        return ok_response("fine")

    llm = make(handler)
    llm.complete([
        {"role": "system", "content": "rules"},
        {"role": "user", "content": "I am on 9876543210, RJ14 GB 4521"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "name": "get_my_shipments", "args": {}}]},
        {"role": "tool", "tool_call_id": "c1", "name": "get_my_shipments", "content": {"count": 1, "eta": "2026-08-04T10:15:00+05:30"}},
    ], SCHEMAS)
    b = seen["body"]
    assert seen["auth"] == f"Bearer {KEY}" and b["model"] == "test/model" and b["temperature"] == 0 and b["max_tokens"] <= 500
    assert b["messages"][1]["content"] == "I am on [PHONE], [VEHICLE_REG]"                    # nothing personal leaves the process
    assert b["messages"][2]["tool_calls"][0] == {"id": "c1", "type": "function", "function": {"name": "get_my_shipments", "arguments": "{}"}}
    assert json.loads(b["messages"][3]["content"]) == {"count": 1, "eta": "2026-08-04T10:15:00+05:30"}   # tool results are JSON, untouched
    assert {t["function"]["name"] for t in b["tools"]} == set(tools.TOOLS) and all(t["type"] == "function" for t in b["tools"])
    assert "driver_id" not in json.dumps(b["tools"])                                         # no tool schema accepts an identity


def test_parses_text_and_tool_calls_and_malformed_arguments():
    calls = [{"id": "a", "type": "function", "function": {"name": "declare_eta", "arguments": json.dumps({"shipment_id": "SHP1012", "delay_minutes": 60})}},
             {"id": "b", "type": "function", "function": {"name": "list_options", "arguments": "{not json"}},
             {"id": "c", "type": "function", "function": {"name": "get_my_shipments", "arguments": "[1,2]"}}]
    turn = make(lambda r: ok_response("", calls)).complete([{"role": "user", "content": "hi"}], SCHEMAS)
    assert [c.name for c in turn.tool_calls] == ["declare_eta", "list_options", "get_my_shipments"]
    assert turn.tool_calls[0].args == {"shipment_id": "SHP1012", "delay_minutes": 60}
    assert turn.tool_calls[1].args == {"_malformed_arguments": True} == turn.tool_calls[2].args
    assert make(lambda r: ok_response("hello there")).complete([{"role": "user", "content": "hi"}], SCHEMAS) == AssistantTurn(text="hello there")


def test_malformed_arguments_are_rejected_by_the_tool_layer_not_executed(conn):
    ctx = tools.ToolContext(conn=conn, driver_id="DRV012", now=NOW, thread_id="THR002", message_id="M")
    r = tools.call_tool(ctx, "get_my_shipments", {"_malformed_arguments": True})
    assert r["error"] == "invalid arguments" and r["fields"] == ["_malformed_arguments"]


# ---- failure handling: bounded, generic, no secrets ------------------------------------------------------------------------
def test_retries_once_on_5xx_then_succeeds_and_twice_fails_cleanly():
    n = {"c": 0}

    def flaky(req):
        n["c"] += 1
        return httpx.Response(503, text="overloaded") if n["c"] == 1 else ok_response("recovered")

    assert make(flaky).complete([{"role": "user", "content": "hi"}], SCHEMAS).text == "recovered" and n["c"] == 2
    n["c"] = 0
    with pytest.raises(LLMError, match="^model call failed$"):
        make(lambda r: (n.__setitem__("c", n["c"] + 1), httpx.Response(429, text="slow down"))[1]).complete([{"role": "user", "content": "hi"}], SCHEMAS)
    assert n["c"] == 2                                                                       # one retry, not a storm


def test_errors_and_logs_never_contain_the_key_or_the_provider_body_or_the_prompt(caplog):
    caplog.set_level(logging.DEBUG)
    body = f"invalid key {KEY} for prompt: I am on 9876543210"
    with pytest.raises(LLMError) as e:
        make(lambda r: httpx.Response(401, text=body)).complete([{"role": "user", "content": "my secret 9876543210"}], SCHEMAS)
    shown = str(e.value) + repr(e.value.__cause__) + caplog.text
    assert KEY not in shown and "9876543210" not in shown and "invalid key" not in shown and "401" in caplog.text


def test_network_errors_and_garbage_responses_are_clean_llm_errors(caplog):
    def boom(req):
        raise httpx.ConnectError(f"cannot reach host with {KEY}")
    with pytest.raises(LLMError, match="^model call failed$") as e:
        make(boom).complete([{"role": "user", "content": "hi"}], SCHEMAS)
    assert KEY not in str(e.value) + caplog.text
    for bad in (httpx.Response(200, text="<html>"), httpx.Response(200, json={}), httpx.Response(200, json={"choices": []})):
        with pytest.raises(LLMError, match="unreadable"):
            make(lambda r, bad=bad: bad).complete([{"role": "user", "content": "hi"}], SCHEMAS)


def test_token_budget_reconciles_to_real_usage_then_stops_calls():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return ok_response("x", tokens=60)

    llm = make(handler, max_total_tokens=1_000_000)
    llm.complete([{"role": "user", "content": "a"}], SCHEMAS)
    assert llm.tokens_used == 60                                    # the reservation was replaced by the real usage
    llm._budget = 100                                               # now the remaining budget is smaller than any call's estimate
    with pytest.raises(LLMError, match="budget exhausted"):
        llm.complete([{"role": "user", "content": "b"}], SCHEMAS)
    assert calls["n"] == 1 and llm.tokens_used == 60                # the refused call never left the process and charged nothing


def test_a_response_without_usage_is_charged_its_reserved_estimate():
    for resp in (httpx.Response(200, json={"choices": [{"message": {"content": "x"}}]}),
                 httpx.Response(200, json={"choices": [{"message": {"content": "x"}}], "usage": None}),
                 httpx.Response(200, json={"choices": [{"message": {"content": "x"}}], "usage": {"total_tokens": "lots"}}),
                 httpx.Response(200, json={"choices": [{"message": {"content": "x"}}], "usage": {"total_tokens": True}})):
        llm = make(lambda r, resp=resp: resp)
        llm.complete([{"role": "user", "content": "hi"}], SCHEMAS)
        assert llm.tokens_used > 500                                # not 0: the cap cannot be bypassed by omitting usage


def test_failed_calls_refund_their_reservation():
    llm = make(lambda r: httpx.Response(500, text="down"), sleep=lambda s: None)
    with pytest.raises(LLMError):
        llm.complete([{"role": "user", "content": "hi"}], SCHEMAS)
    assert llm.tokens_used == 0


def test_concurrent_calls_cannot_overshoot_the_budget_by_much():
    """Eight calls arrive together; the provider holds every ACCEPTED call open until the refusals have happened, so all
    reservations are outstanding at once. Only two fit the budget; the other six are refused before leaving the process."""
    import threading
    import time
    release, in_flight, ok, refused = threading.Event(), [], [], []

    def handler(req):
        in_flight.append(1)
        release.wait(timeout=10)
        return ok_response("x", tokens=40)

    probe = make(lambda r: ok_response("x", tokens=40))
    one_call = len(json.dumps({"model": "test/model", "messages": [{"role": "user", "content": "hi"}], "tools": probe._tools(SCHEMAS),
                               "temperature": 0, "max_tokens": 500})) // 3 + 500
    budget = one_call * 2 + 100                                      # room for exactly two reservations
    llm = make(handler, max_total_tokens=budget)

    def worker():
        try:
            llm.complete([{"role": "user", "content": "hi"}], SCHEMAS)
            ok.append(1)
        except LLMError:
            refused.append(1)

    ts = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in ts]
    deadline = time.time() + 10
    while len(refused) < 6 and time.time() < deadline:
        time.sleep(0.01)
    assert len(refused) == 6 and len(in_flight) == 2 and llm.tokens_used <= budget      # reserved up front: no stampede
    release.set()
    [t.join(timeout=30) for t in ts]
    assert len(ok) == 2 and llm.tokens_used == 80                   # settled to the real usage (2 x 40)


def test_bad_budget_setting_falls_back_to_the_default(monkeypatch):
    for bad in ("lots", "-5", "0", "  "):
        monkeypatch.setenv("LLM_MAX_TOTAL_TOKENS", bad)
        assert OpenRouterLLM(KEY, "m")._budget == 300_000
    monkeypatch.setenv("LLM_MAX_TOTAL_TOKENS", "1234")
    assert OpenRouterLLM(KEY, "m")._budget == 1234


# ---- redaction covers EVERYTHING that is sent, and its patterns -------------------------------------------------------------
def test_tool_results_and_earlier_tool_call_arguments_are_redacted_too():
    seen = {}

    def handler(req):
        seen["raw"] = req.content.decode()
        return ok_response("fine")

    make(handler).complete([
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "name": "escalate_to_human", "args": {
            "reason_code": "OTHER", "summary": "driver says call 9876543210 or mail ravi@example.com about RJ14 GB 4521"}}]},
        {"role": "tool", "tool_call_id": "c1", "name": "escalate_to_human",
         "content": {"escalated": True, "echo": "he said +91 98765 43210", "eta": "2026-08-04T10:15:00+05:30", "ref": "SLOT-JAI-019"}},
    ], SCHEMAS)
    raw = seen["raw"]
    for secret in ("9876543210", "98765 43210", "ravi@example.com", "RJ14 GB 4521"):
        assert secret not in raw, secret
    assert "[PHONE]" in raw and "[EMAIL]" in raw and "[VEHICLE_REG]" in raw
    assert "2026-08-04T10:15:00+05:30" in raw and "SLOT-JAI-019" in raw           # ids and times survive redaction of tool results


@pytest.mark.parametrize("text,expected", [
    ("Aadhaar 2345 6789 0123", "Aadhaar [AADHAAR]"),
    ("pay ramu@okhdfc now", "pay [UPI] now"),
    ("DL-04-20110149646", "[LICENCE]"),
    ("ph 080 2345 6789", "ph [PHONE]"),
    ("call 1800 123 4567", "call [PHONE]"),
    ("+91 (98765) 43210", "[PHONE]"),
    ("९८७६५४३२१०", "[PHONE]"),                                  # Devanagari digits are normalised, then caught
    ("９８７６５４３２１０", "[PHONE]"),                         # full-width digits too
])
def test_more_pii_forms_are_caught(text, expected):
    assert redact.redact_text(text) == expected


@pytest.mark.parametrize("text", ["2026-08-04 12345", "at 10:15 12345 kg", "rate 12 34567 kg", "load 18500 kg on SLOT-JAI-019",
                                  "ETA-0011223344", "HLD-ab12cd34ef56", "APT1005 SHP1012 DOCK-JAI-D2", "2026-08-04T12:00:00+05:30",
                                  "unload 75 min, 21000 kg", "see you @ 5 pm", "9 AM to 10 AM"])
def test_no_false_positives_on_ids_times_and_quantities(text):
    assert redact.redact_text(text) == text


def test_redaction_is_fast_on_hostile_input():
    import time
    nasty = ("1234 " * 400) + ("9" * 2000) + ("a@" * 500) + (" +91-" * 400)
    t0 = time.perf_counter()
    redact.redact_text(nasty[:2000]); redact.redact_text(nasty)
    assert time.perf_counter() - t0 < 1.0


# ---- provider misbehaviour and retries ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("payload", [
    {"choices": [{"message": None}]},
    {"choices": [{"message": {"content": "x", "tool_calls": [{"id": "a"}]}}]},                      # no "function"
    {"choices": [{"message": {"content": "x", "tool_calls": [{"function": {"arguments": "{}"}}]}}]},   # no name
    {"choices": [{"message": {"content": "x", "tool_calls": "nope"}}]},
    {"choices": "nope"},
])
def test_any_malformed_provider_payload_is_a_clean_llm_error(payload):
    with pytest.raises(LLMError, match="unreadable"):
        make(lambda r: httpx.Response(200, json=payload)).complete([{"role": "user", "content": "hi"}], SCHEMAS)


def test_odd_but_readable_payloads_are_coerced():
    t = make(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": ["a", "b"], "tool_calls": [
        {"function": {"name": "get_my_shipments", "arguments": ""}}]}}]})).complete([{"role": "user", "content": "hi"}], SCHEMAS)
    assert t.text == "" and t.tool_calls[0].args == {} and t.tool_calls[0].id.startswith("call_")
    t2 = make(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "x", "tool_calls": [
        {"function": {"name": "a", "arguments": "{}"}}, {"function": {"name": "b", "arguments": "{}"}}]}}]})).complete([{"role": "user", "content": "hi"}], SCHEMAS)
    assert len({c.id for c in t2.tool_calls}) == 2                  # fallback ids never collide


def test_429_honours_a_small_retry_after_and_never_waits_long():
    slept, n = [], {"c": 0}

    def handler(req):
        n["c"] += 1
        return httpx.Response(429, headers={"retry-after": "120"}, text="slow") if n["c"] == 1 else ok_response("ok")

    assert make(handler, sleep=slept.append).complete([{"role": "user", "content": "hi"}], SCHEMAS).text == "ok"
    assert slept == [2.0]                                           # capped at 2 s, not 120


def test_constructor_requires_a_key_and_model():
    with pytest.raises(ValueError):
        OpenRouterLLM("", "m")
    with pytest.raises(ValueError):
        OpenRouterLLM("k", "")


# ---- end to end through the real service with the real adapter on a mocked wire ---------------------------------------------
def test_full_turn_through_service_with_the_openrouter_adapter(conn):
    script = iter([
        ok_response('{"next_best_action": "ASK_CLARIFY"}'),                                   # the decision step comes first, before any tool call
        ok_response("", [{"id": "t1", "type": "function", "function": {"name": "get_my_shipments", "arguments": "{}"}}]),
        ok_response("You have one active shipment, SHP1012."),
    ])
    wire = []

    def handler(req):
        wire.append(json.loads(req.content))
        return next(script)

    out = service.handle_chat(conn, make(handler), "DRV012", "hi, call me 9876543210", NOW, "wa-or-1")
    assert out["status"] == "ok" and out["tools"] == ["get_my_shipments"] and "SHP1012" in out["reply"]
    assert len(wire) == 3 and wire[2]["messages"][-1]["role"] == "tool"
    assert wire[0]["max_tokens"] == 40 and "tools" not in wire[0]                           # the decision step: tiny output cap, no tools
    assert "list_options" not in json.dumps(wire[1].get("tools"))                           # a scheduling tool is not even offered outside OFFER_SLOTS
    assert "9876543210" not in json.dumps(wire)                                              # the phone number never reached the provider
    stored = conn.execute("SELECT message_text FROM chat_messages WHERE external_message_id='wa-or-1'").fetchone()[0]
    assert "9876543210" in stored                                                            # our own database keeps the original


def test_a_provider_outage_becomes_a_safe_reply_and_a_handoff(conn):
    out = service.handle_chat(conn, make(lambda r: httpx.Response(500, text="down")), "DRV012", "late", NOW, "wa-or-2")
    assert out["status"] == "error" and "operations team" in out["reply"]
    assert conn.execute("SELECT exception_status FROM driver_exceptions WHERE driver_id='DRV012' ORDER BY rowid DESC LIMIT 1").fetchone()[0] == "ESCALATED"


# ---- provider selection ---------------------------------------------------------------------------------------------------
def test_get_llm_uses_openrouter_only_when_configured_and_shares_one_client(monkeypatch):
    import api
    from llm import ModelUnavailable, UnavailableLLM
    api._openrouter.cache_clear()
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_MODEL", raising=False)
    none = api.get_llm()
    assert isinstance(none, UnavailableLLM)                                                  # no model: a stand-in whose every call raises, so the code-only paths answer
    with pytest.raises(ModelUnavailable):
        none.complete([], [])
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    assert isinstance(api.get_llm(), UnavailableLLM)                                         # a key without a model is not enough
    monkeypatch.setenv("OPENROUTER_MODEL", "test/model")
    a, b = api.get_llm(), api.get_llm()
    assert isinstance(a, OpenRouterLLM) and a is b                                           # one client: the token budget is process-wide
    api._openrouter.cache_clear()


def test_the_test_environment_has_no_credentials_and_no_network():
    import os
    import socket
    for var in ("OPENROUTER_API_KEY", "OPENROUTER_MODEL", "LANGSMITH_API_KEY", "AUTH_SECRET"):
        assert not os.environ.get(var), var
    s = socket.socket()
    with pytest.raises(RuntimeError, match="network access is disabled"):
        s.connect(("127.0.0.1", 9))
    s.close()
    with pytest.raises(Exception):                                                           # a real provider client cannot reach out either
        OpenRouterLLM(KEY, "m").complete([{"role": "user", "content": "hi"}], SCHEMAS)
