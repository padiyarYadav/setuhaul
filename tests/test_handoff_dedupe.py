"""Item 4: one open hand-off per (driver, shipment, reason). A repeat refreshes the case; it never makes a second one. Zero paid API calls."""
import json

import chat_store
import console
import tools
from conftest import NOW, driver_of
from datetime import timedelta


def ctx(conn, ship, mid, minutes=0):
    drv = driver_of(conn, ship)
    now = NOW + timedelta(minutes=minutes)
    return tools.ToolContext(conn=conn, driver_id=drv, now=now, thread_id=chat_store.open_thread(conn, drv, now), message_id=mid)


def esc(c, ship, reason="NO_FEASIBLE_SLOT", summary="no slot"):
    return tools.call_tool(c, "escalate_to_human", {"shipment_id": ship, "reason_code": reason, "summary": summary})


def open_count(conn, ship, reason):
    return conn.execute("SELECT count(*) FROM driver_exceptions WHERE shipment_id=? AND exception_status='ESCALATED' AND description LIKE ?",
                        (ship, f"[{reason}]%")).fetchone()[0]


def test_the_same_message_twice_makes_one_handoff(conn):
    c = ctx(conn, "SHP1015", "M1")
    a, b = esc(c, "SHP1015"), esc(c, "SHP1015")
    assert a["handoff_id"] == b["handoff_id"] and b.get("already") and open_count(conn, "SHP1015", "NO_FEASIBLE_SLOT") == 1


def test_a_later_thread_refreshes_the_open_case_instead_of_adding_one(conn):
    c1 = ctx(conn, "SHP1015", "M1")
    first = esc(c1, "SHP1015", summary="reefer failed, reach 6:30 pm")
    emails = conn.execute("SELECT count(*) FROM operational_messages WHERE subject LIKE 'ESCALATION%'").fetchone()[0]
    c2 = ctx(conn, "SHP1015", "M2", minutes=20)                      # the escalated thread is closed to new messages: the driver gets a NEW thread
    assert c2.thread_id != c1.thread_id
    second = esc(c2, "SHP1015", summary="still no slot, now 7 pm")
    assert second["handoff_id"] == first["handoff_id"] and open_count(conn, "SHP1015", "NO_FEASIBLE_SLOT") == 1
    assert conn.execute("SELECT count(*) FROM operational_messages WHERE subject LIKE 'ESCALATION%'").fetchone()[0] == emails       # no second email
    detail = console.handoff_detail(conn, first["handoff_id"])
    assert "now 7 pm" in detail["summary"] and "6:30" in detail["summary"] and detail["record"]["update_count"] == 1   # newest and the original are both kept
    assert len(detail["record"]["updates"]) == 1


def test_a_different_reason_is_new_information_and_gets_its_own_case(conn):
    c = ctx(conn, "SHP1015", "M1")
    a = esc(c, "SHP1015")
    b = esc(c, "SHP1015", reason="SAFETY", summary="driver is hurt")
    assert a["handoff_id"] != b["handoff_id"]
    assert [open_count(conn, "SHP1015", r) for r in ("NO_FEASIBLE_SLOT", "SAFETY")] == [1, 1]


def test_a_general_message_does_not_overwrite_another_shipments_case(conn):
    drv = driver_of(conn, "SHP1006")                       # DRV006 has two active shipments: SHP1006 and SHP1021
    c = ctx(conn, "SHP1006", "M1")
    first = esc(c, "SHP1006", summary="tyre")
    c2 = ctx(conn, "SHP1006", "M2", minutes=30)
    other = tools.call_tool(c2, "escalate_to_human", {"shipment_id": "SHP1021", "reason_code": "NO_FEASIBLE_SLOT", "summary": "other load"})
    assert other["handoff_id"] != first["handoff_id"]
    row = conn.execute("SELECT description FROM driver_exceptions WHERE exception_id=?", (first["handoff_id"],)).fetchone()[0]
    assert "other load" not in row
