"""Demo tooling: the live chat session loop (scripted fake model) and the free replay. No network, no cost."""
import io
import json
import sys
from pathlib import Path

import pytest

import db
from llm import AssistantTurn, FakeLLM, ToolCall

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import chat_cli  # noqa: E402
import replay_run  # noqa: E402


def run_session(conn, llm, lines, **kw):
    out = []
    n = chat_cli.session(llm, conn, "DRV012", iter(lines), out=out.append, **kw)
    return n, out


def test_session_runs_messages_and_commands(conn):
    n, out = run_session(conn, FakeLLM([AssistantTurn(text="Hello driver.")]), ["hi there", "/who", "/state", "/db", "/help", "/nonsense", "/quit", "ignored"])
    text = "\n".join(out)
    assert n == 1 and "assistant> Hello driver." in text and "driver: DRV012" in text and "CASE STATE" in text
    assert "holds=[]" in text and "unknown command" in text and "ignored" not in text


def test_switching_driver_changes_who_the_message_is_from(conn):
    llm = FakeLLM([AssistantTurn(text="first"), AssistantTurn(text="second")])
    n, out = run_session(conn, llm, ["hi", "/as DRV013", "hi again", "/as DRV999"])
    assert n == 2 and "now typing as DRV013" in "\n".join(out) and "no active driver DRV999" in "\n".join(out)
    who = [r[0] for r in conn.execute("SELECT t.driver_id FROM chat_messages m JOIN chat_threads t USING(thread_id) WHERE m.sender_type='DRIVER' AND m.external_message_id LIKE 'cli-%' ORDER BY m.rowid")]
    assert who == ["DRV012", "DRV013"]


def test_show_tools_prints_a_brief_tool_trace_without_ids(conn):
    llm = FakeLLM([AssistantTurn(tool_calls=(ToolCall("c1", "get_my_shipments", {}),)), AssistantTurn(text="You have one shipment.")])
    _, out = run_session(conn, llm, ["what do I have?"], show_tools=True)
    text = "\n".join(out)
    assert "[tool] get_my_shipments" in text and "assistant> You have one shipment." in text and "SLOT-" not in text


def test_two_drivers_in_one_session_compete_for_one_slot_live(conn):
    """The live moment of the demo: two drivers typed in turn, one database, exactly one winner."""
    def script(driver):
        return [AssistantTurn(tool_calls=(ToolCall("a", "declare_eta", {"shipment_id": driver[1], "delay_minutes": 60, "latest_finish": "21:00"}),
                                          ToolCall("b", "list_options", {"shipment_id": driver[1]}))), AssistantTurn(text="options shown"),
                AssistantTurn(tool_calls=(ToolCall("c", "hold_option", {"shipment_id": driver[1], "option_number": 1}),)), AssistantTurn(text="held or gone")]
    llm = FakeLLM(script(("DRV012", "SHP1012"))[:2] + script(("DRV013", "SHP1013"))[:2] + script(("DRV012", "SHP1012"))[2:] + script(("DRV013", "SHP1013"))[2:])
    _, out = run_session(conn, llm, ["about an hour late, finish by 9 pm", "/as DRV013", "about an hour late, finish by 9 pm", "/as DRV012", "first one", "/as DRV013", "first one"])
    holds = conn.execute("SELECT driver_id, hold_status FROM slot_holds WHERE hold_status='HELD'").fetchall()
    assert [tuple(h) for h in holds] == [("DRV012", "HELD")]                                   # DRV012 asked first and won; DRV013 was told it is gone


def sample_case():
    return {"case": "L4-x", "level": "L4", "title": "demo", "tokens": 5, "failures": [], "db": {"holds": [["DRV006", "S", "HELD"]], "new_appointments": [], "handoffs": []},
            "turns": [{"driver": "DRV006", "driver_said": "late", "reply": "Option 1 ...", "status": "ok",
                       "tools": [{"name": "list_options", "args": {}, "result": {"options": [1, 2], "ok": True}}]}]}


def test_replay_renders_turns_tools_and_database():
    plain = "\n".join(replay_run.render(sample_case()))
    withtools = "\n".join(replay_run.render(sample_case(), show_tools=True))
    assert "DRV006 says: late" in plain and "assistant: Option 1 ..." in plain and "[tool]" not in plain and "holds=[['DRV006', 'S', 'HELD']]" in plain
    assert '[tool] list_options {"ok": true, "options": 2}' in withtools


def test_replay_cli_lists_and_replays_real_stored_runs(capsys, monkeypatch):
    run = Path(__file__).resolve().parent.parent / "evidence/03-failures/ladder-run-5-final"
    monkeypatch.setattr(sys, "argv", ["replay_run.py", str(run), "--list"])
    assert replay_run.main() == 0 and "L4-three-trucks" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["replay_run.py", str(run), "L6-no-slot", "--tools"])
    assert replay_run.main() == 0
    text = capsys.readouterr().out
    assert "A person will follow up with you." in text and "[tool] list_options" in text
    monkeypatch.setattr(sys, "argv", ["replay_run.py", str(run), "nope"])
    assert replay_run.main() == 1
