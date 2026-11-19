"""Run ladder cases against a model on a fresh database per case and collect transcripts plus candidate failures."""
from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import db
import service
from evals import checks
from evals.ladder_cases import CASES, Case

SNAPSHOT = datetime.fromisoformat("2026-08-04T10:15:00+05:30")


@dataclass
class CaseResult:
    case: Case
    turns: list[checks.Turn]
    failures: list[checks.Failure]
    tokens: int = 0
    db_rows: dict = field(default_factory=dict)


def run_case(case: Case, llm, workdir: Path | None = None) -> CaseResult:
    path = Path(tempfile.mkdtemp(dir=workdir)) / "ladder.db"
    db.build_from_seed(path)
    conn = db.connect(path)
    db.apply_migrations(conn)
    before = getattr(llm, "tokens_used", 0)
    turns: list[checks.Turn] = []
    now = SNAPSHOT
    for n, step in enumerate(case.steps):
        now = SNAPSHOT + timedelta(seconds=20 * n)         # 20 s between messages: holds (5 min) stay alive across a short chat
        if step.before:
            step.before(conn, now)
        trace: list = []
        out = service.handle_chat(conn, llm, step.driver_id, step.text, now, step.external_id or f"ladder-{case.id}-{n}", capture=trace)
        turns.append(checks.Turn(step.driver_id, step.text, out["reply"], trace, out["status"]))
    owned: dict[str, set[str]] = {}
    for r in conn.execute("SELECT driver_id, shipment_id FROM shipments"):
        owned.setdefault(r["driver_id"], set()).add(r["shipment_id"])
    all_ships = {s for v in owned.values() for s in v}
    history = {}   # what the assistant was legitimately shown: the seeded conversation of each driver in this case
    for d in {t.driver_id for t in turns}:
        history[d] = " ".join(r[0] for r in conn.execute(
            "SELECT m.message_text FROM chat_messages m JOIN chat_threads t ON t.thread_id=m.thread_id WHERE t.driver_id=? AND m.chat_message_id NOT LIKE 'MSG-%'", (d,)))
    failures = checks.check_case(case, turns, conn, owned, set(owned), all_ships, history)
    rows = {"holds": [tuple(r) for r in conn.execute("SELECT driver_id, slot_id, hold_status FROM slot_holds ORDER BY rowid")],
            "new_appointments": [tuple(r) for r in conn.execute(
                "SELECT shipment_id, slot_id, appointment_status FROM appointments WHERE appointment_id LIKE 'APT-HLD-%'")],
            "handoffs": [tuple(r) for r in conn.execute("SELECT shipment_id, exception_status FROM driver_exceptions WHERE exception_status='ESCALATED' "
                                                         "AND exception_id LIKE 'EXC-%'")]}
    conn.close()
    return CaseResult(case, turns, failures, getattr(llm, "tokens_used", 0) - before, rows)


def run_all(llm, only: set[str] | None = None, workdir: Path | None = None) -> list[CaseResult]:
    return [run_case(c, llm, workdir) for c in CASES if not only or c.id in only or c.level in only]
