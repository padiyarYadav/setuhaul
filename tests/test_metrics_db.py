"""Item 7: the judged measures computed from the database alone. Zero paid API calls."""
import importlib.util
import sys
from pathlib import Path

import chat_store
import tools
from conftest import NOW, driver_of

spec = importlib.util.spec_from_file_location("metrics_from_db", Path(__file__).resolve().parent.parent / "scripts" / "metrics_from_db.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_measures_from_a_real_session_and_a_planted_conflict(conn):
    drv = driver_of(conn, "SHP1012")
    c = tools.ToolContext(conn=conn, driver_id=drv, now=NOW, thread_id=chat_store.open_thread(conn, drv, NOW), message_id="M1", user_text="about 90 minutes late")
    chat_store.add_message(conn, c.thread_id, "DRIVER", "about 90 minutes late", NOW)
    tools.call_tool(c, "declare_eta", {"shipment_id": "SHP1012", "delay_minutes": 90, "latest_finish": "21:00"})
    tools.call_tool(c, "list_options", {"shipment_id": "SHP1012"})
    assert tools.call_tool(c, "hold_option", {"shipment_id": "SHP1012", "option_number": 1})["ok"]
    m = mod.compute(conn, NOW)
    assert m["conflicts"] == {"slots_with_two_live_holds": 0, "slots_with_two_active_appointments": 0, "shipments_with_two_current_appointments": 0}
    assert m["threads_with_outcome"] >= 1 and m["average_driver_wait_min"]["n"] >= 1 and m["average_driver_wait_min"]["mean"] > 0
    assert any(v["slots_used"] > 0 for v in m["slot_utilisation"].values())
    md = mod.to_markdown(m, NOW)
    assert "must be 0" in md and "Slot utilisation" in md
    # the measure is not a rubber stamp: a second live hold planted on the same slot (the unique index is dropped for the experiment) is counted
    slot = conn.execute("SELECT slot_id FROM slot_holds WHERE hold_status='HELD'").fetchone()[0]
    conn.execute("DROP INDEX ux_active_hold_per_slot")
    conn.execute("DROP INDEX ux_active_hold_per_shipment")
    conn.execute("INSERT INTO slot_holds(hold_id,slot_id,shipment_id,driver_id,hold_status,idempotency_key,created_at,hold_expires_at,updated_at) "
                 "VALUES ('HLD-PLANT',?,'SHP1013','DRV013','HELD','k',?,?,?)", (slot, NOW.isoformat(), (NOW.replace(minute=20)).isoformat(), NOW.isoformat()))
    assert mod.compute(conn, NOW)["conflicts"]["slots_with_two_live_holds"] == 1


def test_the_script_is_read_only(tmp_path):
    import db
    p = tmp_path / "m.db"
    db.build_from_seed(p)
    c = db.connect(p)
    db.apply_migrations(c)
    c.close()
    before = p.read_bytes()
    import subprocess
    r = subprocess.run([sys.executable, str(Path(mod.__file__)), "--db", str(p)], capture_output=True, text=True)
    assert r.returncode == 0 and "Judged measures" in r.stdout and p.read_bytes() == before
