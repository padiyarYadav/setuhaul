"""The escalation ladder, free and scripted (class guidance item 4): clarification limit, option timeout (normal 10 minutes and spike 5), nudge, message again, ticket and email.
  python scripts/ladder_demo.py [--out evidence/ladder/01-ladder-run.md]"""
import argparse
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
import ladder  # noqa: E402
import service  # noqa: E402
from llm import AssistantTurn, FakeLLM, ToolCall  # noqa: E402

os.environ["SETUHAUL_RECONCILE"] = "off"      # the bad-data sweep would also offer DRV014 a slot; this run is about the ladder alone
NOW = datetime.fromisoformat("2026-08-04T10:15:00+05:30")
OUT: list[str] = []


def say(s=""):
    OUT.append(s)
    print(s)


def table(h, rows):
    say("| " + " | ".join(h) + " |")
    say("|" + "|".join("---" for _ in h) + "|")
    for r in rows:
        say("| " + " | ".join(str(x) for x in r) + " |")
    say()


def fresh():
    p = Path(tempfile.mkdtemp(prefix="lad_")) / "l.db"
    db.build_from_seed(p)
    c = db.connect(p)
    db.apply_migrations(c)
    return c


def chat(c, drv, text, mid, minutes, script, nba):
    return service.handle_chat(c, FakeLLM(list(script), nba=list(nba)), drv, text, NOW + timedelta(minutes=minutes), mid)


def notices(c, drv):
    return [r[0] for r in c.execute("SELECT m.message_text FROM chat_messages m JOIN chat_threads t ON t.thread_id=m.thread_id WHERE t.driver_id=? AND m.parsed_intent='NOTICE' ORDER BY m.rowid", (drv,))]


def timeline(spike: bool):
    os.environ["SETUHAUL_SPIKE"] = "on" if spike else ""
    c = fresh()
    chat(c, "DRV012", "About an hour late, finish by 9 pm", "t1", 0, [AssistantTurn(tool_calls=(
        ToolCall("c1", "declare_eta", {"shipment_id": "SHP1012", "delay_minutes": 60, "delay_kind": "TOTAL_DELAY", "latest_finish": "21:00"}),
        ToolCall("c2", "list_options", {"shipment_id": "SHP1012"}))), AssistantTurn(text="Here are options.")], ["OFFER_SLOTS"])
    rows = [["10:15", "options offered to DRV012, then silence", "", ""]]
    seen = 0
    for m in ((5, "sweep"), (6, "sweep"), (11, "sweep"), (16, "sweep"), (21, "sweep"), (31, "sweep"), (45, "sweep")):
        acts = ladder.run(c, NOW + timedelta(minutes=m[0]))
        n = notices(c, "DRV012")
        rows.append([(NOW + timedelta(minutes=m[0])).strftime("%H:%M"), "ops sweep", ", ".join(f"{a['driver_id']} {a['action']}" for a in acts) or "nothing", (n[-1][:70] + "...") if acts and n and len(n) > seen else ""])
        seen = len(n)
    em = c.execute("SELECT count(*) FROM operational_messages WHERE subject LIKE 'ESCALATION DRIVER_NO_RESPONSE%' AND delivery_status='QUEUED'").fetchone()[0]
    ho = c.execute("SELECT exception_id, description FROM driver_exceptions WHERE driver_id='DRV012' AND exception_status='ESCALATED' ORDER BY rowid DESC LIMIT 1").fetchone()
    c.close()
    os.environ["SETUHAUL_SPIKE"] = ""
    return rows, em, ho


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    say("# Escalation ladder (class guidance item 4), scripted run, free\n")
    say(f"Fresh database copy, demo time {NOW.isoformat()}. Code decides every step; the wording of the model is scripted.\n")
    say("## 1. At most 2 clarifying follow-ups, then a person\n")
    c = fresh()
    r1 = chat(c, "DRV011", "I might be late", "q1", 0, [AssistantTurn(text="How late will you be in total?")], ["ASK_CLARIFY"])
    r2 = chat(c, "DRV011", "not sure", "q2", 1, [AssistantTurn(text="What time can you reach the gate?")], ["ASK_CLARIFY"])
    r3 = chat(c, "DRV011", "dunno", "q3", 2, [AssistantTurn(text="(would ask a third time)")], ["ASK_CLARIFY"])
    ho = c.execute("SELECT description FROM driver_exceptions WHERE driver_id='DRV011' AND exception_status='ESCALATED' ORDER BY rowid DESC").fetchone()
    table(["driver says", "assistant", "case"], [["I might be late", r1["reply"], "open"], ["not sure", r2["reply"], "open"], ["dunno", r3["reply"][:90] + "...", ho[0][:30] if ho else "none"]])
    c.close()
    for spike in (False, True):
        say(f"## {'2b' if spike else '2a'}. Option timeout ladder, {'SPIKE (5 minutes)' if spike else 'normal (10 minutes)'}: nudge once, message again, then a ticket and a queued email\n")
        rows, em, ho = timeline(spike)
        table(["time", "event", "ladder did", "notice to the driver"], rows)
        say(f"Hand-off after the third step: {ho[0] if ho else 'none'} ({ho[1][:34] if ho else ''}); queued emails to operations: {em}.\n")
    say("## 3. It stops when the driver answers, and never repeats a step (tests/test_ladder_timeouts.py)\n")
    say("Trigger: the ops screen button **Run escalation ladder** (`POST /ops/ladder`), or `python scripts/ladder.py --db ...`. There is no background timer: in production a scheduler would call the same function.")
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text("\n".join(OUT) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
