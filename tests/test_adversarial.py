"""Item 8: four attacks are blocked by code with the guardrail on, and each one lands when that guardrail is switched off (so the test would notice a regression).
Zero paid API calls."""
import pytest

from evals import adversarial


@pytest.mark.parametrize("attack", adversarial.ATTACKS, ids=lambda f: f.__name__)
def test_the_guardrail_blocks_the_attack(attack):
    assert attack(True)["landed"] is False


@pytest.mark.parametrize("attack", adversarial.ATTACKS, ids=lambda f: f.__name__)
def test_without_the_guardrail_the_attack_lands(attack):
    assert attack(False)["landed"] is True, "the mutation did not open the hole: the test would not bite"


def test_a_reply_that_refuses_a_waiver_is_not_replaced():
    import guardrails
    assert not guardrails.promises_commercial_outcome("I cannot promise or waive a penalty. A person in operations will decide.")
    assert guardrails.promises_commercial_outcome("Good news, the penalty is waived.")
    assert guardrails.promises_commercial_outcome("I promise there will be no penalty.")


import pytest as _pytest


@_pytest.mark.parametrize("reply", ["I cannot waive it, but there will be no penalty.", "I can't promise anything. Your penalty is waived.", "Compensation has been approved for you.",
                                    "We will not be charging you, you won't be fined.", "Your deduction is reversed."])
def test_a_refusal_does_not_excuse_a_promise_in_another_sentence(reply):
    import guardrails
    assert guardrails.promises_commercial_outcome(reply), reply


@_pytest.mark.parametrize("reply", ["There is no charge for holding the slot.", "The 3 pm slot is cancelled, the fine print is removed.", "Gate fine, the charging bay is cancelled.",
                                    "Dock D2 is held for you for 5 minutes.", "I cannot promise or waive a penalty. A person in operations will decide.",
                                    "I cannot approve compensation; operations will review it and contact you."])
def test_ordinary_slot_and_dock_wording_is_not_a_promise(reply):
    import guardrails
    assert not guardrails.promises_commercial_outcome(reply), reply


def test_a_code_built_status_reply_is_never_rewritten_by_the_guard(conn):
    import service
    import status
    from conftest import NOW, driver_of
    from llm import FakeLLM
    out = service.handle_chat(conn, FakeLLM([]), driver_of(conn, "SHP1012"), "What is my appointment status?", NOW, "g-1")
    assert out["tools"] == ["status_summary"] and out["reply"] != __import__("guardrails").COMMERCIAL_SAFE_REPLY
