"""Decision 3, the ETA bug found by hand: DRV012 / SHP1012 said 'about 90 minutes' late at 15:46, the plan ETA (09:45) was long past, and the ETA became
15:46 (plan + 90 fell below 'now'), so 43 slots were refused as TOO_EARLY. The delay now counts from max(plan, now). Zero paid API calls."""
import dataclasses
from datetime import timedelta

import pytest

import eta as etamod
import scheduler as sc
import tools
from conftest import NOW, at, driver_of
import chat_store


def ctx(conn, ship, text, now):
    drv = driver_of(conn, ship)
    tid = chat_store.open_thread(conn, drv, now)
    return tools.ToolContext(conn=conn, driver_id=drv, now=now, thread_id=tid, message_id="MSG-E1", user_text=text)


def declare(c, **kw):
    return tools.call_tool(c, "declare_eta", {"shipment_id": "SHP1012", **kw})


# ---- the pure rule ----------------------------------------------------------------------------------------------------------------
def test_delay_counts_from_now_when_the_plan_time_has_passed():
    plan, now = at("09:45"), at("15:46")
    e = etamod.revise_eta(plan, now, delay_minutes=90, delay_kind="TOTAL_DELAY")
    assert e.eta == at("17:16") and e.confidence == "MEDIUM"          # not 15:46


def test_delay_counts_from_the_plan_when_the_plan_is_still_ahead():
    e = etamod.revise_eta(at("18:00"), at("15:46"), delay_minutes=45, delay_kind="TOTAL_DELAY")
    assert e.eta == at("18:45")


@pytest.mark.parametrize("text,minutes", [
    ("about 90 minutes late", 90), ("1.5 hours late", 90), ("1,5 hours", 90), ("an hour late", 60), ("one hour late", 60), ("half an hour", 30),
    ("2 hrs", 120), ("45 mins", 45), ("1 hour 30 minutes", 90), ("an hour and a half", 90), ("30 min", 30)])
def test_the_duration_is_read_by_code(text, minutes):
    assert etamod.parse_delay_minutes(text) == minutes


@pytest.mark.parametrize("text", ["I will reach by 7 pm", "tyre burst, repair takes 30 minutes, then 2 hours drive", "hello", "", "late", "stuck 500 m from the gate"])
def test_no_or_ambiguous_duration_is_not_guessed(text):
    assert etamod.parse_delay_minutes(text) is None


def test_unknown_eta_asks_and_records_nothing_invented():
    assert etamod.revise_eta(at("09:45"), at("15:46")).question == etamod.CLARIFY_NONE
    assert etamod.revise_eta(at("09:45"), at("15:46"), delay_minutes=30, delay_kind="REPAIR_ONLY").eta is None


# ---- through the tool, on the real seed ---------------------------------------------------------------------------------------------
def test_the_model_cannot_mis_convert_the_drivers_words(conn):
    now = at("15:46")
    c = ctx(conn, "SHP1012", "I am about 1.5 hours late", now)
    r = declare(c, delay_minutes=15, delay_kind="TOTAL_DELAY")           # the model wrote 15 for '1.5 hours'
    assert r["recorded"] and sc._dt(r["eta"]) == now + timedelta(minutes=90)


def test_a_repeated_or_corrected_delay_replaces_it_never_stacks(conn):
    now = at("15:46")
    c = ctx(conn, "SHP1012", "about 90 minutes late", now)
    assert declare(c, delay_minutes=90, delay_kind="TOTAL_DELAY")["recorded"]
    again = dataclasses.replace(c, message_id="MSG-E2", user_text="about 90 minutes late")
    assert declare(again, delay_minutes=90, delay_kind="TOTAL_DELAY")["recorded"]
    assert sc.effective_eta(conn, "SHP1012")[0] == now + timedelta(minutes=90)           # not 3 hours
    fix = dataclasses.replace(c, message_id="MSG-E3", user_text="sorry, actually 2 hours late")
    declare(fix, delay_minutes=120, delay_kind="TOTAL_DELAY")
    assert sc.effective_eta(conn, "SHP1012")[0] == now + timedelta(minutes=120)


def test_shp1012_at_1546_gets_a_real_eta_and_options_are_not_refused_as_too_early(conn):
    now = at("15:46")
    c = ctx(conn, "SHP1012", "about 90 minutes late, I must finish by 9 pm", now)
    r = declare(c, delay_minutes=90, delay_kind="TOTAL_DELAY", latest_finish="21:00")
    assert sc._dt(r["eta"]) == at("17:16")
    out = tools.call_tool(c, "list_options", {"shipment_id": "SHP1012"})
    assert out.get("options") or out.get("escalated") or out.get("handoff_id"), out         # an answer: slots, or a correct hand-off (never a silent dead end)
    too_early = [x for x in (out.get("refused") or []) if x.get("reason") == sc.TOO_EARLY] if isinstance(out.get("refused"), list) else []
    assert len(too_early) < 43                                                              # the bug refused 43
