"""Live demo: type as a driver in the terminal and the REAL model answers, through the real code path (service.handle_chat).

  python scripts/chat_cli.py DRV012 [--show-tools] [--budget 60000]

Each session uses a FRESH database built from the committed seed (never your work copy) at the snapshot time 2026-08-04 10:15 IST, so the demo is
repeatable. Commands: /as DRV013 (switch driver: several drivers share one database, so you can show two of them competing for the same slot),
/state (what the assistant is told about this driver), /db (holds, requests and hand-offs now), /who, /quit. Costs real tokens (capped by --budget);
prints only whether settings are PRESENT, never their values."""
import argparse
import json
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
import service  # noqa: E402
from evals.runner import SNAPSHOT  # noqa: E402

HELP = "commands: /as DRVxxx  /state  /db  /who  /quit"


def db_summary(conn) -> str:
    holds = [tuple(r) for r in conn.execute("SELECT driver_id, hold_status, hold_expires_at FROM slot_holds ORDER BY rowid")]
    reqs = [tuple(r) for r in conn.execute("SELECT shipment_id, appointment_status FROM appointments WHERE appointment_id LIKE 'APT-HLD-%'")]
    hand = [tuple(r) for r in conn.execute("SELECT driver_id, shipment_id, exception_status FROM driver_exceptions WHERE exception_status='ESCALATED' AND exception_id LIKE 'EXC-%'")]
    return f"holds={holds}\nrequests={reqs}\nhand-offs={hand}"


def session(llm, conn, driver_id: str, lines, out=print, show_tools: bool = False, start=SNAPSHOT, clock_step_s: int = 20) -> int:
    """Run an interactive session over any iterable of input lines. Returns the number of driver messages processed."""
    import case_state
    n = 0
    out(f"You are {driver_id}. {HELP}")
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line in ("/quit", "/exit"):
            break
        now = start + timedelta(seconds=clock_step_s * n)
        if line == "/help":
            out(HELP)
        elif line == "/who":
            out(f"driver: {driver_id}")
        elif line == "/db":
            out(db_summary(conn))
        elif line == "/state":
            import chat_store
            out(case_state.build(conn, driver_id, chat_store.open_thread(conn, driver_id, now), now))
        elif line.startswith("/as "):
            new = line.split(None, 1)[1].strip()
            if not conn.execute("SELECT 1 FROM drivers WHERE driver_id=? AND driver_status='ACTIVE'", (new,)).fetchone():
                out(f"no active driver {new}")
            else:
                driver_id = new
                out(f"now typing as {driver_id}")
        elif line.startswith("/"):
            out(f"unknown command. {HELP}")
        else:
            trace: list = []
            n += 1
            res = service.handle_chat(conn, llm, driver_id, line, now, f"cli-{n}", capture=trace)
            if show_tools:
                for c in trace:
                    r = c.get("result") or {}
                    brief = {k: r[k] for k in ("ok", "reason", "recorded", "escalated", "status") if k in r}
                    if "options" in r:
                        brief["options"] = len(r["options"])
                    out(f"   [tool] {c['name']} {json.dumps(brief)}")
            out(f"assistant> {res['reply']}")
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("driver")
    ap.add_argument("--show-tools", action="store_true")
    ap.add_argument("--budget", type=int, default=60000)
    a = ap.parse_args()
    os.environ["LLM_MAX_TOTAL_TOKENS"] = str(a.budget)
    present = {k: bool(os.environ.get(k)) for k in ("OPENROUTER_API_KEY", "OPENROUTER_MODEL", "LANGSMITH_TRACING")}
    print("settings present:", present)
    import api
    from llm import NotConfigured
    try:
        llm = api.get_llm()
    except NotConfigured:
        print("No model configured (set OPENROUTER_API_KEY and OPENROUTER_MODEL in .env). Use scripts/replay_run.py for a free replay.")
        return 2
    import tracing
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "demo.db"
        db.build_from_seed(path)
        conn = db.connect(path)
        db.apply_migrations(conn)
        print(f"model: {llm.model} | token budget: {a.budget} | fresh database, clock 2026-08-04 10:15 | "
              f"tracing: {'ON (redacted traces go to LangSmith)' if tracing.enabled() else 'off'}")
        try:
            session(llm, conn, a.driver, (input("you> ") for _ in iter(int, 1)), show_tools=a.show_tools)
        except (EOFError, KeyboardInterrupt):
            print()
        conn.close()
    print(f"tokens used: {llm.tokens_used}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
