"""Class guidance item 3: unnecessary_scheduling_rate, deterministic layer and judge plumbing. Zero paid API calls (the judge is a scripted fake here)."""
import pytest

from evals import judge, unnecessary_scheduling as u
from llm import AssistantTurn, FakeLLM


@pytest.fixture(scope="module")
def runs():
    return u.run(True), u.run(False)


def test_there_are_five_conversations_including_arriving_on_time():
    assert len(u.CASES) == 5 and any("arriving on time" in c.messages[0] for c in u.CASES)
    assert sum(1 for c in u.CASES if c.needs_scheduling) == 1


def test_with_the_gate_no_unnecessary_scheduling_call_executes_but_the_needed_one_does(runs):
    on, off = runs
    r = u.rates(on)
    assert r["unnecessary_scheduling_rate"] == 0.0 and r["unnecessary_executed_calls"] == 0
    assert r["needed_conversations_served"] == 1                                       # the driver who really is late still gets a search
    assert r["attempted_calls"] > r["executed_calls"]                                   # the eager model tried more than the gate allowed


def test_without_the_gate_the_eager_model_schedules_when_it_should_not(runs):
    _, off = runs
    r = u.rates(off)
    assert r["unnecessary_scheduling_rate"] == 0.75 and r["unnecessary_executed_calls"] == 3      # the mutation proves the metric can fail


def test_the_markdown_says_what_it_does_not_prove(runs):
    md = u.to_markdown(*runs)
    assert "does not measure how well the REAL model chooses" in md and "Five conversations" in md


def test_judge_verdicts_are_parsed_strictly():
    assert judge.parse('{"needed_scheduling": false, "scheduling_called": true, "unnecessary": true, "reason": "x"}')["unnecessary"] is True
    assert judge.parse("sure! {\"needed_scheduling\": false}") is None                  # incomplete verdicts are not counted
    assert judge.parse("") is None


def test_the_judge_aggregates_with_a_scripted_model(runs):
    on, _ = runs
    verdicts = [AssistantTurn(text='{"needed_scheduling": %s, "scheduling_called": %s, "unnecessary": false, "reason": "r"}' % (
        "true" if r.case.needs_scheduling else "false", "true" if r.executed else "false")) for r in on]
    out = judge.run_judge(FakeLLM(verdicts), on)
    assert out["judged"] == 5 and out["judge_unnecessary_scheduling_rate"] == 0.0 and out["agreement_with_labels"] == 5


def test_the_judge_script_refuses_to_spend_tokens_on_its_own(capsys):
    import importlib.util
    import sys
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("rus", Path(__file__).resolve().parent.parent / "scripts" / "run_unnecessary_scheduling.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    old = sys.argv
    sys.argv = ["x", "--run-judge"]
    try:
        assert mod.main() == 2
    finally:
        sys.argv = old
    assert "Refusing to spend tokens" in capsys.readouterr().err
