"""Judged measures (CLAUDE.md) computed AFTER the fact from the stored artifacts of a ladder run (batch, never live).

Definitions (be careful when quoting):
  clarification_turns      replies that ask a question before the case reached a usable outcome
  turns_to_usable          1-based driver turn of the first usable outcome: options shown, held, requested from the warehouse, handed to a human, or
                           a status answer that surfaced a problem. None if the case never got one
  resolved_without_human   True when a usable outcome exists and no hand-off was written
  conflicting_allocations  slots with more than one live hold or request in the final database (the database makes this 0 by design)
  options_later_infeasible tool results saying an option was no longer available AFTER it had been shown (contention or a world change)
  driver_wait_min          for each successful hold: slot start minus the ETA used (minutes the driver waits at the facility after rescheduling)
  priority_protections     number of option lists in which the earliest slot was left out for a higher-ranked waiting truck (priority.py)
  priority_inversions      INDICATIVE ONLY (never quote it as a result): a driver who lost a contest (SLOT_TAKEN) while their shipment had a STRICTLY higher priority than every
                           winner in the same case. The offer-time policy (priority.py) only protects trucks that are actively waiting and never overrides
                           a hold or the database transaction, so a lower-ranked truck that holds first still keeps its hold
  Not measured: slot utilisation (needs a multi-driver day simulation, a single case on a fresh database cannot show it)."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

PRIO = {"LOW": 0, "NORMAL": 1, "HIGH": 2, "CRITICAL": 3}
LOST = {"SLOT_TAKEN", "DOCK_EVENT", "HOLD_EXPIRED", "SLOT_BLOCKED", "TOO_EARLY", "AFTER_LATEST_FINISH", "UNLOAD_TOO_LONG", "SLOT_PASSED"}


def _usable(turn: dict) -> str | None:
    for c in turn["tools"]:
        r = c.get("result") or {}
        if c["name"] == "escalate_to_human" and r.get("escalated"):
            return "handed_to_human"
        if c["name"] == "list_options" and r.get("escalated"):
            return "handed_to_human"
        if c["name"] == "list_options" and r.get("options"):
            return "options_shown"
        if c["name"] == "hold_option" and r.get("ok"):
            return "held"
        if c["name"] == "confirm_option" and r.get("ok"):
            return "requested_from_warehouse"
        if c["name"] == "get_shipment_context" and r.get("must_tell_driver"):
            return "problem_surfaced"
    return None


def case_measures(case: dict, priorities: dict[str, str]) -> dict:
    turns = case["turns"]
    first, clar = None, 0
    for i, t in enumerate(turns):
        u = _usable(t)
        if u and first is None:
            first = i + 1
        if first is None and "?" in t["reply"] and t["status"] == "ok":
            clar += 1
    outcomes = {_usable(t) for t in turns} - {None}
    escalated = "handed_to_human" in outcomes
    shown_by_driver: dict[str, bool] = {}
    later_infeasible, losers, waits = [], [], []
    eta_used: dict[str, str] = {}
    for t in turns:
        for c in t["tools"]:
            r = c.get("result") or {}
            if c["name"] in ("list_options",) and r.get("options"):
                shown_by_driver[t["driver"]] = True
                eta_used[t["driver"]] = r.get("eta_used")
            if c["name"] == "declare_eta" and r.get("recorded") and r.get("eta"):
                eta_used[t["driver"]] = r["eta"]
            if c["name"] in ("hold_option", "confirm_option") and r.get("ok") is False and r.get("reason") in LOST and shown_by_driver.get(t["driver"]):
                later_infeasible.append({"driver": t["driver"], "tool": c["name"], "reason": r["reason"]})
                if r["reason"] == "SLOT_TAKEN":
                    losers.append(t["driver"])
            if c["name"] == "hold_option" and r.get("ok") and r.get("option") and eta_used.get(t["driver"]):
                a = datetime.fromisoformat(r["option"]["start"])
                b = datetime.fromisoformat(eta_used[t["driver"]])
                waits.append(round((a - b).total_seconds() / 60))
    protections = sum(1 for t in turns for c in t["tools"] if c["name"] == "list_options"
                      and any("higher-priority" in m for m in (c.get("result") or {}).get("must_tell_driver", [])))
    live = [h for h in case["db"]["holds"] if h[2] in ("HELD", "CONFIRMED")]
    by_slot: dict[str, int] = {}
    for _, slot, _ in live:
        by_slot[slot] = by_slot.get(slot, 0) + 1
    winners = {h[0] for h in live}
    known = lambda d: d in priorities                     # a driver with several shipments has no single priority: never guess
    inversions = [d for d in set(losers) if known(d) and winners and all(known(w) for w in winners)
                  and all(PRIO[priorities[d]] > PRIO[priorities[w]] for w in winners)]
    return {
        "case": case["case"], "level": case["level"], "turns": len(turns), "clarification_turns": clar, "turns_to_usable": first,
        "outcomes": sorted(outcomes), "resolved_without_human": bool(outcomes) and not escalated, "escalated": escalated,
        "conflicting_allocations": sum(1 for n in by_slot.values() if n > 1), "options_later_infeasible": later_infeasible,
        "driver_wait_min": waits, "priority_inversions": sorted(inversions), "priority_protections": protections, "contests_lost": len(losers), "tokens": case.get("tokens"),
        "candidate_failures": len(case.get("failures", [])),
    }


def run_measures(run_dir: Path, priorities: dict[str, str]) -> dict:
    cases = [case_measures(json.loads(p.read_text()), priorities) for p in sorted(run_dir.glob("L*.json"))]
    waits = [w for c in cases for w in c["driver_wait_min"]]
    usable = [c for c in cases if c["turns_to_usable"]]
    return {
        "cases": cases,
        "overall": {
            "cases": len(cases), "reached_usable_outcome": len(usable),
            "avg_turns_to_usable": round(sum(c["turns_to_usable"] for c in usable) / len(usable), 2) if usable else None,
            "avg_clarification_turns": round(sum(c["clarification_turns"] for c in cases) / len(cases), 2) if cases else None,
            "resolved_without_human": sum(c["resolved_without_human"] for c in cases), "escalated": sum(c["escalated"] for c in cases),
            "conflicting_allocations": sum(c["conflicting_allocations"] for c in cases),
            "options_later_infeasible": sum(len(c["options_later_infeasible"]) for c in cases),
            "avg_driver_wait_min": round(sum(waits) / len(waits), 1) if waits else None, "holds_made": len(waits),
            "priority_inversions": sum(len(c["priority_inversions"]) for c in cases), "priority_protections": sum(c["priority_protections"] for c in cases), "contests_lost": sum(c["contests_lost"] for c in cases),
            "candidate_failures": sum(c["candidate_failures"] for c in cases), "tokens": sum(c["tokens"] or 0 for c in cases),
        },
    }


def to_markdown(m: dict, title: str) -> str:
    o = m["overall"]
    lines = [f"# {title}", "", "| Measure | Value |", "|---|---|",
             f"| Cases run | {o['cases']} |", f"| Reached a usable outcome | {o['reached_usable_outcome']} of {o['cases']} |",
             f"| Average driver turns to a usable outcome | {o['avg_turns_to_usable']} |", f"| Average clarification turns per case | {o['avg_clarification_turns']} |",
             f"| Resolved without a human | {o['resolved_without_human']} of {o['cases']} |", f"| Handed to a human | {o['escalated']} |",
             f"| Conflicting or duplicate allocations (target 0) | {o['conflicting_allocations']} |",
             f"| Options later found infeasible (contention or a world change) | {o['options_later_infeasible']} |",
             f"| Average driver wait after rescheduling (minutes, {o['holds_made']} holds) | {o['avg_driver_wait_min']} |",
             f"| Priority inversions (indicative only) | {o['priority_inversions']} of {o['contests_lost']} contests |",
             f"| Times the priority policy held a slot back for a higher-ranked truck | {o['priority_protections']} |",
             "| Slot utilisation | not measured (needs a multi-driver day simulation) |",
             f"| Candidate failures flagged by the checks | {o['candidate_failures']} |", f"| Model tokens | {o['tokens']} |", "",
             "| Case | Level | Turns | Clarification | To usable | Outcomes | Human | Late-infeasible | Wait (min) |", "|---|---|---|---|---|---|---|---|---|"]
    for c in m["cases"]:
        lines.append(f"| {c['case']} | {c['level']} | {c['turns']} | {c['clarification_turns']} | {c['turns_to_usable']} | {', '.join(c['outcomes']) or '-'} | "
                     f"{'yes' if c['escalated'] else 'no'} | {len(c['options_later_infeasible'])} | {', '.join(map(str, c['driver_wait_min'])) or '-'} |")
    return "\n".join(lines) + "\n"
