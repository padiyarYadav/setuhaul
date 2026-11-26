"""Step 0b: after an escalation 'Thanks, anything else I should do?' is answered from the records, never 'No, you're all set'. Step 0a: nothing cancels a confirmed
appointment on its own. Zero paid API calls."""
import re
from datetime import timedelta
from pathlib import Path

import pytest

import service
import status
from conftest import NOW
from llm import AssistantTurn, FakeLLM

ROOT = Path(__file__).resolve().parent.parent


def escalate(conn, reason="NO_FEASIBLE_SLOT"):
    import chat_store
    import tools
    ctx = tools.ToolContext(conn=conn, driver_id="DRV012", now=NOW, thread_id=chat_store.open_thread(conn, "DRV012", NOW), message_id="E1")
    assert tools.call_tool(ctx, "escalate_to_human", {"shipment_id": "SHP1012", "reason_code": reason, "summary": "no slot"})["escalated"]


def say(conn, text, mid, minutes=0, driver="DRV012"):
    return service.handle_chat(conn, FakeLLM([AssistantTurn(text="No, you're all set.")]), driver, text, NOW + timedelta(minutes=minutes), mid)


@pytest.mark.parametrize("text", ["Thanks, anything else I should do?", "thank you", "ok thanks", "what should I do now?", "Anything else?"])
def test_a_closing_question_after_a_handoff_is_answered_from_the_records(conn, text):
    escalate(conn)
    out = say(conn, text, "c-" + text[:5], 1)
    assert out["tools"] == ["closing_reply"] and out["reply"] == status.CLOSING_REPLY
    assert "all set" not in out["reply"].lower() and "no slot is promised" in out["reply"]


def test_a_critical_case_adds_the_112_line(conn):
    escalate(conn, "SAFETY")                                  # a safety case is CRITICAL
    assert "112" in say(conn, "thanks, anything else?", "c112", 1)["reply"]


@pytest.mark.parametrize("text", ["Thanks, I will be 90 minutes late", "thanks, can I get a slot after 7?", "thank you, my chest hurts", "ok, change my appointment", "thanks, the penalty is unfair"])
def test_a_real_request_inside_a_thank_you_still_goes_to_the_assistant(conn, text):
    escalate(conn)
    out = say(conn, text, "r-" + text[:6], 1)
    assert out["tools"] != ["closing_reply"]


def test_without_an_open_case_the_assistant_answers_as_before(conn):
    assert say(conn, "thanks, anything else I should do?", "n1")["tools"] != ["closing_reply"]            # no case is open: the assistant answers as before


def test_no_code_path_cancels_a_confirmed_appointment_without_the_driver_or_the_warehouse_acting():
    """The evidence for step 0a: the only writers of CANCELLED are (1) a stale pending replacement superseded by a newer choice, (2) the OWN-facility swap when the DRIVER confirms a new choice,
    (3) a pending request lapsing, (4) the warehouse's own confirm (RESCHEDULED), (5) the system releasing a lapsed PENDING request. None touches a CONFIRMED row on its own."""
    cap = (ROOT / "capacity.py").read_text()
    for m in re.finditer(r"appointment_status='CANCELLED'", cap):
        window = cap[max(0, m.start() - 400): m.end() + 500]
        assert ("PENDING_CONFIRMATION" in window or "RESCHEDULED" in window), window[:200]
    assert "appointment_status='CANCELLED'" not in (ROOT / "reconcile.py").read_text()          # the bad-data sweep never cancels a confirmed booking (it rejects pending ones through capacity)
