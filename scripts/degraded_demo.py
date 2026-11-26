"""The assistant with NO model (class: robustness): which messages still get an answer from code alone, and what happens to the rest. Free, deterministic.
  python scripts/degraded_demo.py [--out evidence/degraded/01-no-model.md]"""
import argparse
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
import service  # noqa: E402
from llm import AssistantTurn, FakeLLM, ToolCall, UnavailableLLM  # noqa: E402

NOW = datetime.fromisoformat("2026-08-04T10:15:00+05:30")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    p = Path(tempfile.mkdtemp(prefix="deg_")) / "d.db"
    db.build_from_seed(p)
    c = db.connect(p)
    db.apply_migrations(c)
    ok = FakeLLM([AssistantTurn(tool_calls=(ToolCall("c1", "declare_eta", {"shipment_id": "SHP1012", "delay_minutes": 60, "delay_kind": "TOTAL_DELAY", "latest_finish": "21:00"}),
                                            ToolCall("c2", "list_options", {"shipment_id": "SHP1012"}))), AssistantTurn(text="Options.")], nba=["OFFER_SLOTS"])
    service.handle_chat(c, ok, "DRV012", "About an hour late, finish by 9 pm", NOW, "s0")     # set-up with a working model: options are on the table; the outage starts now
    rows = []
    for i, (who, text) in enumerate([("DRV012", "What is my appointment status?"), ("DRV012", "Option 1"), ("DRV012", "Yes"), ("DRV015", "I hit a divider and my chest hurts"),
                                     ("DRV013", "My carrier fined me Rs 5000, please waive it"), ("DRV011", "I'm running about 90 minutes late near Neemrana")], 1):
        r = service.handle_chat(c, UnavailableLLM(), who, text, NOW + timedelta(minutes=i), f"s{i}")
        rows.append((who, text, r["status"], ", ".join(r["tools"]) or "-", r["reply"].replace("\n", " ")[:110]))
    out = ["# The assistant with no model: what still works (free, scripted)", "",
           "The model is switched off (not configured). Before this, every message got 'the assistant is not available' (HTTP 503) and the app looked dead. Now code answers what it can, "
           "and the rest becomes a hand-off with the driver's own words.", "", "| driver | says | status | what ran | the driver reads |", "|---|---|---|---|---|"]
    out += [f"| {w} | {t} | {s} | {n} | {r} |" for w, t, s, n, r in rows]
    out += ["", "Handled by code alone: a status question, a safety report (112 and a CRITICAL hand-off), a penalty message (a dispute hand-off, nothing promised), an option pick, a yes and a no to a held slot. "
            "Everything else (a new delay report, a question) cannot be answered without the model: a hand-off for operations is written (status 'error' above) and the driver is told so.",
            "Limit: the delay flow itself needs the model. Configure OPENROUTER_API_KEY and OPENROUTER_MODEL for it."]
    text = "\n".join(out) + "\n"
    print(text)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
