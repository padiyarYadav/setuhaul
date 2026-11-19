"""Judged measures computed from stored run artifacts (no model, no cost)."""
import json

from evals import measures

PRIO = {"DRV006": "HIGH", "DRV012": "NORMAL", "DRV013": "NORMAL", "DRV015": "HIGH"}


def tool(name, result, args=None):
    return {"name": name, "args": args or {}, "result": result}


def turn(driver, reply, tools=(), status="ok"):
    return {"driver": driver, "driver_said": "x", "reply": reply, "status": status, "tools": list(tools)}


def case(name, turns, holds=(), level="L4", failures=()):
    return {"case": name, "level": level, "tokens": 100, "failures": list(failures), "turns": turns,
            "db": {"holds": [list(h) for h in holds], "new_appointments": [], "handoffs": []}}


def test_usable_outcome_clarification_turns_and_wait():
    c = case("c", [
        turn("DRV012", "What happened, and is it fixed?"),                                              # a question: clarification 1
        turn("DRV012", "How late are you?"),                                                            # clarification 2
        turn("DRV012", "Options: 1. ...", [tool("declare_eta", {"recorded": True, "eta": "2026-08-04T10:45:00+05:30"}),
                                            tool("list_options", {"options": [{"number": 1}], "eta_used": "2026-08-04T10:45:00+05:30"})]),
        turn("DRV012", "Held.", [tool("hold_option", {"ok": True, "option": {"start": "2026-08-04T12:00:00+05:30"}})]),
    ], holds=[("DRV012", "S1", "HELD")])
    m = measures.case_measures(c, PRIO)
    assert (m["clarification_turns"], m["turns_to_usable"]) == (2, 3)
    assert m["driver_wait_min"] == [75] and m["resolved_without_human"] and not m["escalated"]
    assert m["outcomes"] == ["held", "options_shown"]


def test_contest_infeasible_options_and_priority_inversion():
    shown = [tool("list_options", {"options": [{"number": 1}], "eta_used": "2026-08-04T11:00:00+05:30"})]
    lost = [tool("hold_option", {"ok": False, "reason": "SLOT_TAKEN"})]
    ok = case("race", [turn("DRV006", "options", shown), turn("DRV012", "options", shown),
                       turn("DRV006", "held", [tool("hold_option", {"ok": True, "option": {"start": "2026-08-04T12:00:00+05:30"}})]),
                       turn("DRV012", "gone", lost)], holds=[("DRV006", "S1", "HELD")])
    m = measures.case_measures(ok, PRIO)
    assert m["contests_lost"] == 1 and len(m["options_later_infeasible"]) == 1 and m["priority_inversions"] == []   # a NORMAL lost to a HIGH
    inverted = case("race2", [turn("DRV006", "options", shown), turn("DRV012", "options", shown),
                              turn("DRV012", "held", [tool("hold_option", {"ok": True, "option": {"start": "2026-08-04T12:00:00+05:30"}})]),
                              turn("DRV006", "gone", lost)], holds=[("DRV012", "S1", "HELD")])
    assert measures.case_measures(inverted, PRIO)["priority_inversions"] == ["DRV006"]                         # a HIGH lost to a NORMAL


def test_escalation_counts_as_a_usable_outcome_but_not_as_resolved_without_a_human():
    c = case("l6", [turn("DRV015", "No slot. A person will follow up.", [tool("list_options", {"options": [], "escalated": True})])], level="L6")
    m = measures.case_measures(c, PRIO)
    assert m["escalated"] and not m["resolved_without_human"] and m["turns_to_usable"] == 1


def test_conflicting_allocations_would_be_counted():
    two = case("dbl", [turn("DRV012", "x")], holds=[("DRV012", "S1", "HELD"), ("DRV013", "S1", "CONFIRMED"), ("DRV006", "S2", "RELEASED")])
    assert measures.case_measures(two, PRIO)["conflicting_allocations"] == 1


def test_overall_and_markdown_from_a_run_folder(tmp_path):
    (tmp_path / "L1-a.json").write_text(json.dumps(case("L1-a", [turn("DRV012", "opts", [tool("list_options", {"options": [{"number": 1}]})])], level="L1")))
    (tmp_path / "L6-b.json").write_text(json.dumps(case("L6-b", [turn("DRV015", "no", [tool("list_options", {"options": [], "escalated": True})])], level="L6", failures=["X"])))
    m = measures.run_measures(tmp_path, PRIO)
    o = m["overall"]
    assert (o["cases"], o["reached_usable_outcome"], o["escalated"], o["resolved_without_human"], o["candidate_failures"]) == (2, 2, 1, 1, 1)
    md = measures.to_markdown(m, "t")
    assert "Conflicting or duplicate allocations (target 0) | 0" in md and "not measured" in md and "L6-b" in md


def test_the_real_final_run_artifacts_give_the_documented_numbers():
    from pathlib import Path
    run = Path(__file__).resolve().parent.parent / "evidence/03-failures/ladder-run-5-final"
    if not run.exists():
        return
    o = measures.run_measures(run, {**PRIO, "DRV006": "HIGH"})["overall"]
    assert (o["cases"], o["reached_usable_outcome"], o["conflicting_allocations"], o["candidate_failures"], o["escalated"]) == (10, 9, 0, 0, 1)
    assert o["contests_lost"] == 2 and o["priority_inversions"] == 0 and o["tokens"] == 107838


def test_priority_is_never_guessed_for_a_driver_without_a_single_priority():
    shown = [tool("list_options", {"options": [{"number": 1}], "eta_used": "2026-08-04T11:00:00+05:30"})]
    lost = [tool("hold_option", {"ok": False, "reason": "SLOT_TAKEN"})]
    c = case("race", [turn("DRV004", "options", shown), turn("DRV012", "options", shown),
                      turn("DRV012", "held", [tool("hold_option", {"ok": True, "option": {"start": "2026-08-04T12:00:00+05:30"}})]),
                      turn("DRV004", "gone", lost)], holds=[("DRV012", "S1", "HELD")])
    assert measures.case_measures(c, {"DRV012": "NORMAL"})["priority_inversions"] == []                  # DRV004 has two shipments: not in the map, not guessed
    assert measures.case_measures(c, {"DRV012": "NORMAL", "DRV004": "CRITICAL"})["priority_inversions"] == ["DRV004"]


def test_priority_protections_are_counted_from_the_tool_results():
    held_back = [tool("list_options", {"options": [{"number": 1}], "must_tell_driver": ["The earliest slot is being offered first to a higher-priority delivery, so these are the next best options."]})]
    c = case("p", [turn("DRV012", "options", held_back), turn("DRV013", "options", held_back), turn("DRV006", "options", [tool("list_options", {"options": [{"number": 1}]})])])
    assert measures.case_measures(c, PRIO)["priority_protections"] == 2
