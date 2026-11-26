"""One real-model pass through the HTTP routes, in-process (FastAPI TestClient), on a FRESH database with throwaway secrets (nothing from .env is printed):
driver login with a one-time code -> /chat x3 with the real model -> warehouse login -> list and confirm the request -> the driver is told on their next message.
  python scripts/http_smoke.py [--budget 40000]
Costs real tokens (printed, capped). Prints only HTTP statuses and replies."""
import argparse
import os
import secrets
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import auth  # noqa: E402
import db  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget", type=int, default=40000)
    a = ap.parse_args()
    os.environ["LLM_MAX_TOTAL_TOKENS"] = str(a.budget)
    tmp = tempfile.TemporaryDirectory()
    os.environ["DB_PATH"] = str(Path(tmp.name) / "smoke.db")
    os.environ["AUTH_SECRET"] = secrets.token_urlsafe(32)          # throwaway: never your real one
    os.environ["WAREHOUSE_SECRET"] = secrets.token_urlsafe(24)
    os.environ["OPS_SECRET"] = secrets.token_urlsafe(24)
    os.environ["SETUHAUL_DEMO_START"] = "2026-08-04T10:15:00+05:30"
    import api
    from fastapi.testclient import TestClient
    from llm import NotConfigured
    try:
        api.get_llm()
    except NotConfigured:
        print("No model configured: nothing run, nothing spent.")
        return 2
    ok = True

    def show(step, r, extra=""):
        nonlocal ok
        good = r.status_code == 200
        ok &= good
        print(f"[{'ok' if good else 'FAIL'}] {step}: HTTP {r.status_code} {extra}")
        return r

    with TestClient(api.app) as c:
        con = db.connect()
        phone = con.execute("SELECT phone FROM drivers WHERE driver_id='DRV012'").fetchone()[0]
        con.close()
        r = show("driver login (phone + one-time code)", c.post("/auth/login", json={"phone": phone, "code": auth.otp_code("DRV012", os.environ["AUTH_SECRET"], int(time.time()))}))
        drv = {"Authorization": f"Bearer {r.json()['token']}"}
        for i, text in enumerate(["About an hour late, the truck is fine. I need to finish unloading by 9 pm.", "Yes, the first option please.", "Yes, confirm it."]):
            r = show(f"/chat {i + 1}", c.post("/chat", json={"message": text, "external_message_id": f"smoke-{i}"}, headers=drv))
            print(f"      driver: {text}\n      assistant: {r.json().get('reply', '')[:260]}".replace("\n", "\n      ") if r.status_code == 200 else "")
        r = show("warehouse login", c.post("/auth/operator-login", json={"role": "warehouse", "secret": os.environ["WAREHOUSE_SECRET"]}))
        wh = {"Authorization": f"Bearer {r.json()['token']}"}
        reqs = show("warehouse lists requests", c.get("/warehouse/requests", headers=wh)).json()["requests"]
        mine = [x for x in reqs if x["shipment_id"] == "SHP1012" and not x["lapsed"]]
        print(f"      pending for SHP1012: {mine[0]['slot'] if mine else 'NONE (the assistant did not complete the request)'}")
        if mine:
            show("warehouse confirms", c.post(f"/warehouse/requests/{mine[0]['appointment_id']}/confirm", json={"ref": "SMOKE-1"}, headers=wh), str(c.post(f"/warehouse/requests/{mine[0]['appointment_id']}/confirm", json={}, headers=wh).json()))
            r = show("/chat 4 (driver asks for news)", c.post("/chat", json={"message": "any news?", "external_message_id": "smoke-3"}, headers=drv))
            print(f"      assistant: {r.json().get('reply', '')[:260]}")
        print("role check: driver token on the warehouse endpoint ->", c.get("/warehouse/requests", headers=drv).status_code, "(expect 403)")
        # the structured next-best-action decisions of each turn (action and where it came from: model, rule:..., guarded:..., fallback)
        dbc = db.connect()
        print("next best action per turn:")
        for (txt,) in dbc.execute("SELECT message_text FROM chat_messages WHERE message_text LIKE 'next_best_action:%' ORDER BY rowid"):
            print("      ", txt[len("next_best_action:"):].strip()[:120])
        dbc.close()
        llm = api.get_llm()
        print(f"tokens used: {llm.tokens_used}")
    tmp.cleanup()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
