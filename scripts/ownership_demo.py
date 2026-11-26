"""Facility ownership, before and after, free (class guidance item 5): the same driver, the same choice, at a THIRD_PARTY facility and at an OWN facility.
  python scripts/ownership_demo.py [--out evidence/ownership/01-before-after.md]"""
import argparse
import dataclasses
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import chat_store  # noqa: E402
import console  # noqa: E402
import db  # noqa: E402
import tools  # noqa: E402

NOW = datetime.fromisoformat("2026-08-04T10:15:00+05:30")
OUT: list[str] = []


def say(s=""):
    OUT.append(s)
    print(s)


def flow(ownership: str, reply_choice: int | None):
    os.environ["SETUHAUL_FACILITY_OWNERSHIP"] = ownership
    p = Path(tempfile.mkdtemp(prefix="own_")) / "o.db"
    db.build_from_seed(p)
    c = db.connect(p)
    db.apply_migrations(c)
    drv = c.execute("SELECT driver_id FROM shipments WHERE shipment_id='SHP1012'").fetchone()[0]
    ctx = tools.ToolContext(conn=c, driver_id=drv, now=NOW, thread_id=chat_store.open_thread(c, drv, NOW), message_id="M1", user_text="About an hour late, finish by 9 pm")
    tools.call_tool(ctx, "declare_eta", {"shipment_id": "SHP1012", "delay_minutes": 60, "delay_kind": "TOTAL_DELAY", "latest_finish": "21:00"})
    tools.call_tool(ctx, "list_options", {"shipment_id": "SHP1012"})
    tools.call_tool(ctx, "hold_option", {"shipment_id": "SHP1012", "option_number": 1})
    later = dataclasses.replace(ctx, message_id="M2", turn_key=None, user_text="Yes please")
    r = tools.call_tool(later, "confirm_option", {"shipment_id": "SHP1012"})
    rows = []
    st = lambda: c.execute("SELECT appointment_status, warehouse_confirmation_ref FROM appointments WHERE appointment_id LIKE 'APT-HLD-%'").fetchone()
    rows.append(["driver confirms", r["status"], f"{st()[0]} (ref {st()[1]})", c.execute("SELECT count(*) FROM operational_messages WHERE channel='EMAIL' AND appointment_id LIKE 'APT-HLD-%'").fetchone()[0]])
    if reply_choice and r["status"] == "CONFIRMED_PENDING":
        appt = c.execute("SELECT appointment_id FROM appointments WHERE appointment_id LIKE 'APT-HLD-%'").fetchone()[0]
        body = json.loads(c.execute("SELECT message_body FROM operational_messages WHERE appointment_id=? AND channel='EMAIL'", (appt,)).fetchone()[0])
        times = ["%s: Dock %s %s-%s" % (t["n"], t["dock"], t["start"][11:16], t["end"][11:16]) for t in body["tentative_times"]]
        rows.append(["email to the facility lists", f"{len(times)} tentative times", "; ".join(times), ""])
        res = console.email_reply(c, appt, reply_choice, NOW + timedelta(minutes=5))
        rows.append([f"dummy email reply: accept time {reply_choice}", res["status"], f"{st()[0]} (ref {st()[1]})", ""])
    c.close()
    return rows


def table(h, rows):
    say("| " + " | ".join(h) + " |")
    say("|" + "|".join("---" for _ in h) + "|")
    for r in rows:
        say("| " + " | ".join(str(x) for x in r) + " |")
    say()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    say("# Facility ownership, before and after (class guidance item 5)\n")
    say(f"Same driver (SHP1012, 60 minutes late), same first option, fresh database each time, {NOW.isoformat()}. Code only, no model.\n")
    say("## BEFORE / default: THIRD_PARTY (confirmation request with tentative times, 30-minute timeout, dummy email reply)\n")
    table(["step", "result", "appointment", "request emails"], flow("", 2))
    say("## AFTER: the same facility flagged OWN (`SETUHAUL_FACILITY_OWNERSHIP=FAC-JAI-01=OWN`): booked directly\n")
    table(["step", "result", "appointment", "request emails"], flow("FAC-JAI-01=OWN", None))
    say("Timeout: `SETUHAUL_PENDING_TTL_MIN` (default 30). A request nobody answers lapses by that rule and the driver is told; tests/test_ownership.py covers 10 vs 30 minutes.\n")
    say("Limits: the facility's reply is a dummy (POST /warehouse/requests/{id}/reply or scripts/email_reply.py), not an inbound email; times offered are proposals, never holds.")
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text("\n".join(OUT) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
