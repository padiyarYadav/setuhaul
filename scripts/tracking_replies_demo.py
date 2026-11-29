"""Shows the driver-facing replies for the three tracking cases on a COPY of the database (scripted model, zero paid calls, demo clock 10:15, SIMULATED position 130 km out):
 1 'I am arriving on time' (the model records it and forgets to mention the tracking), 2 a delay with no slot available, 3 the status question.
Run: python scripts/tracking_replies_demo.py [--write]   (--write saves evidence/fleet-map/02-tracking-replies.md)"""
from __future__ import annotations

import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import db  # noqa: E402
import fleet  # noqa: E402
import service  # noqa: E402
import status  # noqa: E402
from llm import AssistantTurn, FakeLLM, ToolCall  # noqa: E402

NOW = datetime.fromisoformat("2026-08-04T10:15:00+05:30")


def tc(name, **a):
    return ToolCall(id="c1", name=name, args=a)


def main() -> int:
    tmp = Path(tempfile.mkdtemp()) / "demo.db"
    db.ensure_db(tmp)
    conn = db.connect(tmp)
    fleet.store(conn, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW, "SIMULATED")
    out = []
    r1 = service.handle_chat(conn, FakeLLM([AssistantTurn(tool_calls=(tc("declare_eta", shipment_id="SHP1012", stated_eta="11:10"),)), AssistantTurn(text="You are currently expected to arrive at 11:10.")]),
                             "DRV012", "I am arriving on time, no changes needed", NOW, "demo-1")
    out.append(("1. 'I am arriving on time' (model ON: it answers from the ETA on file and drops the tracking)", r1["reply"]))
    r2 = service.handle_chat(conn, FakeLLM([AssistantTurn(tool_calls=(tc("declare_eta", shipment_id="SHP1012", delay_minutes=0, latest_finish="11:00"),)),
                                            AssistantTurn(tool_calls=(tc("list_options", shipment_id="SHP1012"),)), AssistantTurn(text="Let me check.")]),
                             "DRV012", "Can I get a slot, I must finish by 11?", NOW + timedelta(minutes=1), "demo-2")
    out.append(("2. A delay when no slot can be offered", r2["reply"]))
    out.append(("3. 'What is my status?'", "\n".join(status.shipment_status(conn, "DRV012", "SHP1012", NOW + timedelta(minutes=2), "T"))))
    from llm import UnavailableLLM
    tmp2 = Path(tempfile.mkdtemp()) / "demo2.db"          # a fresh copy: case 2 already moved the ETA on file of the first one
    db.ensure_db(tmp2)
    conn2 = db.connect(tmp2)
    fleet.store(conn2, "DRV012", 26.9124 + 130 / 111.0, 75.7873, NOW, "SIMULATED")
    r4 = service.handle_chat(conn2, UnavailableLLM(), "DRV012", "I am arriving on time, no changes needed", NOW + timedelta(minutes=3), "demo-4")
    out.append(("4. 'I am arriving on time' with the model OFF (code path: degraded.handle -> tools.focus_tracking_note)", r4["reply"]))
    text = "\n\n".join(f"### {t}\n\n```\n{r}\n```" for t, r in out)
    print(text)
    if "--write" in sys.argv:
        (ROOT / "evidence/fleet-map/02-tracking-replies.md").write_text(
            "# 02 What the driver is told when tracking disagrees\n\n**Date**: " + date.today().isoformat() + " | scripted model, copy of the DB, SIMULATED position 130 km from Jaipur, demo clock 10:15 (`python scripts/tracking_replies_demo.py --write`)\n\n"
            + text + "\n\n## Why it matters\nDecision 3: a claim is cross-checked; the driver is told why the ETA differs and is asked for the real time. Code adds the sentence when the model omits it; with no slot, no 'options start from' is claimed.\n\n"
            "## Evidence format\nThe replies above are the output of `python scripts/tracking_replies_demo.py` (text only for the script output).\n\n**Live site, driver chat:** the driver says \"I am arriving on time, no changes needed\"; the assistant relays the tracking sentence built in code (about 111 km out, 12:59 not 11:10) and asks for the real arrival time.\n\n![Driver chat with the tracking sentence on the live site](../screenshots/driver-tracking.jpg)\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
