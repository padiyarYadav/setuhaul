"""LLM-facing business tools (Pydantic in/out). SECURITY: no tool takes a driver_id or any identity from the model; the
driver comes from the verified session token via ToolContext, and every tool checks the shipment/hold belongs to that driver
(a foreign id is indistinguishable from an unknown one). Capacity is decided by scheduler.py/capacity.py, never here, and
tool results carry reason CODES and the driver's own facts only (no other driver's data, ids or phone numbers)."""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

import capacity as cap
import chat_store
import db
import eta as etamod
import guardrails
import scheduler as sc

log = logging.getLogger("setuhaul.tools")
NOT_FOUND = "I can't find that shipment on your account."
CLOSED_EXC = ("RESOLVED", "CANCELLED", "DUPLICATE", "ESCALATED")
PRIVATE_DETAIL = {sc.SLOT_TAKEN, cap.CONCURRENT_REQUEST}   # never describe someone else's booking
FALLBACK_OPS = "ops-console@setuhaul.example"               # synthetic address
AGENT_ADDR = "agent@setuhaul.example"


class ToolError(Exception):
    """A clean, driver-safe failure the model can read."""


@dataclass
class ToolContext:
    conn: sqlite3.Connection
    driver_id: str          # from the verified token ONLY
    now: datetime
    thread_id: str
    message_id: str         # internal id of the driver message being answered
    turn_key: str | None = None   # stable id of the driver's turn (the client's external message id when given): idempotency material
    user_text: str = ""           # the driver's CURRENT message (the confirmation guardrail reads it)

    @property
    def turn(self) -> str:
        return self.turn_key or self.message_id


@contextmanager
def _tx(conn):
    """A write transaction for a group of statements; joins the current one if there is already one."""
    if conn.in_transaction:
        yield conn
    else:
        with db.immediate(conn):
            yield conn


# ---- argument models (note: none has a driver/identity field, and unknown fields are rejected) ----------------------------
class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ShipmentArgs(Args):
    shipment_id: str = Field(max_length=40)


class NoArgs(Args):
    pass


class DeclareEtaArgs(Args):
    shipment_id: str = Field(max_length=40)
    delay_minutes: int | None = Field(None, ge=0, le=1440, description="minutes the driver stated")
    delay_kind: Literal["TOTAL_DELAY", "REPAIR_ONLY"] | None = Field(
        None, description="TOTAL_DELAY if the minutes are the total delay to arrival; REPAIR_ONLY if they are only repair time")
    stated_eta: str | None = Field(None, max_length=40, description="arrival time the driver gave, ISO or HH:MM")
    approximate: bool = Field(False, description="true if the driver said around/about/maybe")
    reason: Literal["TRAFFIC", "BREAKDOWN", "WEATHER", "LATE_DEPARTURE", "LOADING_DELAY", "ROUTE_ISSUE", "OTHER"] = "OTHER"
    latest_finish: str | None = Field(None, max_length=40, description="latest time the driver can finish unloading, ISO or HH:MM")
    note: str | None = Field(None, max_length=200)


class HoldArgs(Args):
    shipment_id: str = Field(max_length=40)
    slot_id: str = Field(max_length=60, description="the option_ref of an option returned by list_options")


class HoldRef(Args):
    hold_id: str = Field(max_length=60)


class EscalateArgs(Args):
    shipment_id: str | None = Field(None, max_length=40)
    reason_code: Literal["NO_FEASIBLE_SLOT", "SAFETY", "CONTRADICTORY_DATA", "PENALTY_DISPUTE", "AMBIGUOUS_SHIPMENT",
                         "DRIVER_REQUEST", "OTHER"]
    summary: str = Field(max_length=500)


# ---- helpers ---------------------------------------------------------------------------------------------------------
def _own(ctx: ToolContext, shipment_id: str):
    r = ctx.conn.execute("SELECT * FROM shipments WHERE shipment_id=? AND driver_id=?", (shipment_id, ctx.driver_id)).fetchone()
    if r is None:
        raise ToolError(NOT_FOUND)
    return r


def _parse_dt(text: str | None, now: datetime) -> datetime | None:
    if not text:
        return None
    t = text.strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", t)
    try:
        if m:
            return now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
        d = datetime.fromisoformat(t)
    except ValueError:
        raise ToolError(f"I could not read the time '{t[:20]}'. Ask the driver for a clear time like 19:30.")
    return d if d.tzinfo else d.replace(tzinfo=now.tzinfo)


def _open_exception(conn, driver_id: str, shipment_id: str | None):
    return conn.execute(
        "SELECT * FROM driver_exceptions WHERE driver_id=? AND shipment_id IS ? AND exception_status NOT IN "
        f"({','.join('?' * len(CLOSED_EXC))}) ORDER BY reported_at DESC, rowid DESC LIMIT 1",
        (driver_id, shipment_id, *CLOSED_EXC)).fetchone()


def _latest_finish(ctx: ToolContext, shipment_id: str) -> datetime | None:
    e = _open_exception(ctx.conn, ctx.driver_id, shipment_id)
    return sc._dt(e["latest_acceptable_ts"]) if e and e["latest_acceptable_ts"] else None


def _upsert_exception(ctx: ToolContext, sh, *, status: str, exc_type="DELAY", delay_min=None, declared_eta=None,
                      latest_finish=None, description="Driver reported a delay") -> str:
    sev = {"LOW": "LOW", "NORMAL": "MEDIUM", "HIGH": "HIGH", "CRITICAL": "CRITICAL"}[sh["priority_code"]] if sh else "MEDIUM"
    sid = sh["shipment_id"] if sh else None
    cur = _open_exception(ctx.conn, ctx.driver_id, sid)
    ts = db.iso(ctx.now)
    if cur:
        ctx.conn.execute(
            "UPDATE driver_exceptions SET exception_status=?, exception_type=?, reported_delay_min=COALESCE(?,reported_delay_min), "
            "declared_eta_ts=COALESCE(?,declared_eta_ts), latest_acceptable_ts=COALESCE(?,latest_acceptable_ts), description=? "
            "WHERE exception_id=?", (status, exc_type, delay_min, declared_eta, latest_finish, description, cur["exception_id"]))
        return cur["exception_id"]
    eid = f"EXC-{uuid.uuid4().hex[:10]}"
    key = f"{ctx.driver_id}-{sid}-{ctx.now:%Y%m%d}-{ctx.now:%H%M}"
    ctx.conn.execute(
        "INSERT INTO driver_exceptions(exception_id,shipment_id,driver_id,thread_id,exception_type,reported_at,reported_delay_min,"
        "declared_eta_ts,latest_acceptable_ts,severity_code,exception_status,description,dedupe_key) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (eid, sid, ctx.driver_id, ctx.thread_id, exc_type, ts, delay_min, declared_eta, latest_finish, sev, status, description, key))
    return eid


def _option(o: sc.Option) -> dict:
    return {"option_ref": o.slot_ids[0], "dock": o.dock_code, "start": o.start.isoformat(), "end": o.end.isoformat(),
            "note": "; ".join(o.warnings) or None}


def _result(r: cap.Result) -> dict:
    d = {"ok": r.ok, "status": r.status, "reason": r.reason, "replayed": r.replayed, "hold_id": r.hold_id,
         "appointment_id": r.appointment_id, "expires_at": r.expires_at.isoformat() if r.expires_at else None,
         "alternatives": [_option(o) for o in r.alternatives]}
    if r.reason not in PRIVATE_DETAIL:
        d["detail"] = r.detail
    return d


def _contact(conn, facility_id: str):
    return conn.execute("SELECT contact_id, email FROM facility_contacts WHERE facility_id=? AND active_flag=1 AND email IS NOT NULL "
                        "ORDER BY (contact_role='WAREHOUSE_COORDINATOR') DESC, contact_id LIMIT 1", (facility_id,)).fetchone()


def _queue_message(ctx: ToolContext, shipment_id: str, appointment_id: str | None, channel: str, recipient: str,
                   subject: str, body: str) -> str:
    mid = f"OM-{uuid.uuid4().hex[:10]}"
    ctx.conn.execute(
        "INSERT INTO operational_messages(operational_message_id,shipment_id,appointment_id,channel,sender_address,recipient_address,"
        "subject,message_body,sent_at,delivery_status) VALUES (?,?,?,?,?,?,?,?,?,'QUEUED')",
        (mid, shipment_id, appointment_id, channel, AGENT_ADDR, recipient, subject, body, db.iso(ctx.now)))
    return mid


# ---- tools -------------------------------------------------------------------------------------------------------------
def _shown_refs(ctx: ToolContext, shipment_id: str) -> set[str]:
    """Slot refs this thread has actually offered for this shipment (list_options results and fresh alternatives)."""
    return {ref for e in chat_store.system_entries(ctx.conn, ctx.thread_id, "options_shown") if e.get("shipment") == shipment_id
            for ref in e.get("options", [])}


def _log_alternatives(ctx: ToolContext, shipment_id: str, r: cap.Result) -> None:
    """Fresh alternatives returned by a failed hold/confirm are legitimate offers: the model may hold them next."""
    if r.alternatives:
        with _tx(ctx.conn):
            chat_store.system_log(ctx.conn, ctx.thread_id, "options_shown",
                                  {"shipment": shipment_id, "options": [o.slot_ids[0] for o in r.alternatives], "rejected": {}}, ctx.now)


def get_my_shipments(ctx: ToolContext, a: NoArgs) -> dict:
    rows = ctx.conn.execute(
        "SELECT s.shipment_id, s.current_status, s.priority_code, s.expected_unload_min, f.facility_name FROM shipments s "
        "JOIN facilities f ON f.facility_id=s.destination_facility_id WHERE s.driver_id=? AND s.current_status NOT IN "
        "('COMPLETED','CANCELLED') ORDER BY s.shipment_id", (ctx.driver_id,)).fetchall()
    out = []
    for r in rows:
        e, src, conf = sc.effective_eta(ctx.conn, r["shipment_id"])
        out.append({"shipment_id": r["shipment_id"], "status": r["current_status"], "destination": r["facility_name"],
                    "priority": r["priority_code"], "eta": e.isoformat(), "eta_source": src, "eta_confidence": conf})
    return {"shipments": out, "count": len(out)}


def get_shipment_context(ctx: ToolContext, a: ShipmentArgs) -> dict:
    sh = _own(ctx, a.shipment_id)
    e, src, conf = sc.effective_eta(ctx.conn, a.shipment_id)
    appt = ctx.conn.execute(
        "SELECT a.appointment_id, a.appointment_status, s.slot_id, s.slot_start_ts, s.slot_end_ts, d.dock_code FROM appointments a "
        "JOIN appointment_slots s ON s.slot_id=a.slot_id JOIN docks d ON d.dock_id=s.dock_id WHERE a.shipment_id=? AND a.is_current=1 "
        "AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')", (a.shipment_id,)).fetchone()
    appointment = None
    if appt:
        f = sc.check_feasibility(ctx.conn, a.shipment_id, appt["slot_id"], ctx.now, ignore_appointment_id=appt["appointment_id"])
        appointment = {"status": appt["appointment_status"], "dock": appt["dock_code"], "start": appt["slot_start_ts"],
                       "end": appt["slot_end_ts"], "still_workable_with_current_eta": f.ok, "problem_code": f.reason}
    hold = ctx.conn.execute("SELECT hold_id, hold_expires_at FROM slot_holds WHERE shipment_id=? AND driver_id=? AND hold_status='HELD' "
                            "AND hold_expires_at>?", (a.shipment_id, ctx.driver_id, db.iso(ctx.now))).fetchone()
    with _tx(ctx.conn):
        chat_store.set_thread(ctx.conn, ctx.thread_id, shipment_id=a.shipment_id)
    return {"shipment_id": a.shipment_id, "status": sh["current_status"], "priority": sh["priority_code"],
            "load": "temperature-controlled" if sh["temperature_control_required"] else sh["product_category"],
            "required_dock_type": sh["required_dock_type"], "unload_minutes": sh["expected_unload_min"],
            "eta": {"time": e.isoformat(), "source": src, "confidence": conf}, "current_appointment": appointment,
            "live_hold": {"hold_id": hold["hold_id"], "expires_at": hold["hold_expires_at"]} if hold else None,
            "latest_finish_stated": (lf.isoformat() if (lf := _latest_finish(ctx, a.shipment_id)) else None)}


def declare_eta(ctx: ToolContext, a: DeclareEtaArgs) -> dict:
    sh = _own(ctx, a.shipment_id)
    stated, finish = _parse_dt(a.stated_eta, ctx.now), _parse_dt(a.latest_finish, ctx.now)
    exc_type = {"BREAKDOWN": "BREAKDOWN", "TRAFFIC": "TRAFFIC", "WEATHER": "WEATHER"}.get(a.reason, "DELAY")
    fin_ts = db.iso(finish) if finish else None
    with _tx(ctx.conn):   # read-modify-write as one unit: two concurrent requests cannot create duplicate rows
        plan = sc._dt(sh["original_eta_ts"])   # "N minutes late" is measured against the plan: retries and corrections replace, never stack
        est = etamod.revise_eta(plan, ctx.now, delay_minutes=a.delay_minutes, delay_kind=a.delay_kind, stated_eta=stated,
                                approximate=a.approximate)
        chat_store.set_thread(ctx.conn, ctx.thread_id, shipment_id=a.shipment_id, intent="REPORT_DELAY")
        if est.eta is None:  # nothing to record yet: ask the driver
            _upsert_exception(ctx, sh, status="NEEDS_INFORMATION", exc_type=exc_type, delay_min=a.delay_minutes, latest_finish=fin_ts,
                              description=(a.note or est.basis))
            return {"recorded": False, "needs_clarification": est.question, "basis": est.basis}
        # trust order: a driver never silently overrides what operations or the warehouse have put on file
        higher = ctx.conn.execute(
            "SELECT source_type, declared_eta_ts FROM eta_updates WHERE shipment_id=? AND source_type IN "
            "('WAREHOUSE_ESTIMATE','OPERATIONS_OVERRIDE') ORDER BY created_at DESC, rowid DESC LIMIT 1", (a.shipment_id,)).fetchone()
        if higher and sc._dt(higher["declared_eta_ts"]) != est.eta:
            _upsert_exception(ctx, sh, status="NEEDS_INFORMATION", exc_type=exc_type, delay_min=a.delay_minutes,
                              declared_eta=db.iso(est.eta), latest_finish=fin_ts,
                              description=(a.note or "driver ETA conflicts with ops ETA"))
            return {"recorded": False, "conflict": True, "current_eta": sc._dt(higher["declared_eta_ts"]).isoformat(),
                    "current_source": higher["source_type"], "driver_eta": est.eta.isoformat(),
                    "instruction": "The ETA on file came from operations or the warehouse and differs from the driver's. Do not change "
                                   "it: call escalate_to_human with reason_code CONTRADICTORY_DATA."}
        last = ctx.conn.execute("SELECT declared_eta_ts, confidence_code, source_type, created_at FROM eta_updates WHERE shipment_id=? "
                                "ORDER BY created_at DESC, rowid DESC LIMIT 1", (a.shipment_id,)).fetchone()
        unchanged = last and last["source_type"] == "DRIVER_DECLARED" and sc._dt(last["declared_eta_ts"]) == est.eta \
            and last["confidence_code"] == est.confidence
        if not unchanged:   # the same estimate again is not a new fact: no second row
            # strictly later than the previous update, so "latest wins" never depends on the random id when two land in one second
            stamp = ctx.now if not last or sc._dt(last["created_at"]) < ctx.now else sc._dt(last["created_at"]) + timedelta(seconds=1)
            ctx.conn.execute(
                "INSERT INTO eta_updates(eta_update_id,shipment_id,source_type,reported_by_driver_id,declared_eta_ts,confidence_code,"
                "delay_reason_code,note,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (f"ETA-{uuid.uuid4().hex[:10]}", a.shipment_id, "DRIVER_DECLARED", ctx.driver_id, db.iso(est.eta), est.confidence,
                 a.reason, (a.note or est.basis)[:200], db.iso(stamp)))
        _upsert_exception(ctx, sh, status="OPEN", exc_type=exc_type, delay_min=a.delay_minutes, declared_eta=db.iso(est.eta),
                          latest_finish=fin_ts, description=(a.note or est.basis))
    return {"recorded": True, "eta": est.eta.isoformat(), "confidence": est.confidence, "basis": est.basis,
            "latest_finish": finish.isoformat() if finish else None}


def list_options(ctx: ToolContext, a: ShipmentArgs) -> dict:
    sh = _own(ctx, a.shipment_id)
    exc = _open_exception(ctx.conn, ctx.driver_id, a.shipment_id)
    if exc and exc["exception_status"] == "NEEDS_INFORMATION":
        return {"options": [], "blocked": "A clear delay or arrival time is still needed before options can be shown."}
    res = sc.list_options(ctx.conn, a.shipment_id, ctx.now, latest_finish=_latest_finish(ctx, a.shipment_id), limit=3)
    options = [_option(o) for o in res.options]
    with _tx(ctx.conn):
        chat_store.system_log(ctx.conn, ctx.thread_id, "options_shown",
                              {"shipment": a.shipment_id, "options": [o["option_ref"] for o in options],
                               "rejected": dict(res.rejected) if not options else {}}, ctx.now)
        if options and exc:
            _upsert_exception(ctx, sh, status="SLOT_OPTIONS_SHARED")
    out = {"options": options, "eta_used": res.eta.isoformat() if res.eta else None, "eta_confidence": res.eta_confidence,
           "note": "These are suggestions only. Nothing is reserved until hold_option succeeds."}
    if not options:
        out["no_option_reasons"] = dict(res.rejected)
        out["instruction"] = "No feasible slot exists. Do not invent one: call escalate_to_human with reason_code NO_FEASIBLE_SLOT."
    return out


def hold_option(ctx: ToolContext, a: HoldArgs) -> dict:
    _own(ctx, a.shipment_id)
    if a.slot_id not in _shown_refs(ctx, a.shipment_id):   # only what list_options (or a fresh alternative) actually offered
        raise ToolError("That slot was not offered to this driver. Call list_options and only hold one of its option_refs.")
    key = f"{ctx.turn}:{a.shipment_id}:{a.slot_id}"          # derived here from the driver's turn, never chosen by the model
    r = cap.hold_slot(ctx.conn, ctx.driver_id, a.shipment_id, a.slot_id, ctx.now, key, latest_finish=_latest_finish(ctx, a.shipment_id))
    with _tx(ctx.conn):
        chat_store.system_log(ctx.conn, ctx.thread_id, "hold_result", {"shipment": a.shipment_id, "slot": a.slot_id, "ok": r.ok,
                                                                         "reason": r.reason, "hold_id": r.hold_id}, ctx.now)
    _log_alternatives(ctx, a.shipment_id, r)
    out = _result(r)
    if r.ok:
        out["next"] = "Held for a few minutes. Ask the driver to confirm. You cannot confirm in this same message."
    return out


def confirm_option(ctx: ToolContext, a: HoldRef) -> dict:
    h = ctx.conn.execute("SELECT shipment_id, idempotency_key FROM slot_holds WHERE hold_id=? AND driver_id=?",
                         (a.hold_id, ctx.driver_id)).fetchone()
    if h is None:
        raise ToolError("I can't find that hold on your account.")
    if h["idempotency_key"].rsplit(":", 2)[0] == ctx.turn:   # enforced in code: the hold needs an earlier driver turn
        raise ToolError("This hold was made in the driver's current message. Show it to the driver and wait for a clear yes in "
                        "their NEXT message before confirming.")
    if not guardrails.is_affirmative(ctx.user_text):   # code, not prompt: a booking request needs a clear yes in THIS message
        raise ToolError("The driver's latest message is not a clear yes. Ask them plainly to confirm (for example 'Reply YES to "
                        "confirm'), and only call confirm_option after they do.")
    r = cap.confirm_hold(ctx.conn, ctx.driver_id, a.hold_id, ctx.now, latest_finish=_latest_finish(ctx, h["shipment_id"]))
    out = _result(r)
    if r.ok:
        with _tx(ctx.conn):   # idempotent: also repairs a missing request if an earlier attempt crashed after the commit
            sh = ctx.conn.execute("SELECT * FROM shipments WHERE shipment_id=?", (h["shipment_id"],)).fetchone()
            if not ctx.conn.execute("SELECT 1 FROM operational_messages WHERE appointment_id=? AND channel='EMAIL'",
                                    (r.appointment_id,)).fetchone():
                c = _contact(ctx.conn, sh["destination_facility_id"])
                _queue_message(ctx, h["shipment_id"], r.appointment_id, "EMAIL", c["email"] if c else FALLBACK_OPS,
                               f"Slot request {r.appointment_id} awaiting your confirmation",
                               f"Driver requested a new slot for shipment {h['shipment_id']}. Please confirm or reject appointment {r.appointment_id}.")
            _upsert_exception(ctx, sh, status="WAITING_CONFIRMATION")
            chat_store.set_thread(ctx.conn, ctx.thread_id, status="WAITING_FOR_WAREHOUSE")
        out["next"] = "The request is sent to the warehouse. It is NOT confirmed until the warehouse confirms."
    else:
        _log_alternatives(ctx, h["shipment_id"], r)
    return out


def cancel_hold(ctx: ToolContext, a: HoldRef) -> dict:
    return _result(cap.release_hold(ctx.conn, ctx.driver_id, a.hold_id, ctx.now))


NEXT_STEP = {
    "NO_FEASIBLE_SLOT": "Warehouse planner: find or approve a manual slot (including any after-hours approval) and call the driver.",
    "SAFETY": "Operations: call the driver now and confirm they are safe before anything else.",
    "CONTRADICTORY_DATA": "Operations: reconcile the ETA on file with the driver's, then reply to the driver.",
    "PENALTY_DISPUTE": "Operations/commercial: review penalty exposure with the carrier.",
    "AMBIGUOUS_SHIPMENT": "Operations: confirm which shipment the driver means and update the thread.",
    "DRIVER_REQUEST": "Operations: the driver asked for a person; call them back.",
    "OTHER": "Operations: review the thread and decide.",
}
UNTRUSTED = "[driver-reported text, untrusted] "


def _clean(text: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", " ", text).strip()[:500]


def escalate_to_human(ctx: ToolContext, a: EscalateArgs) -> dict:
    sh = _own(ctx, a.shipment_id) if a.shipment_id else None
    summary = _clean(a.summary)
    with _tx(ctx.conn):   # one case, one hand-off, even if two requests escalate at once
        existing = ctx.conn.execute("SELECT exception_id FROM driver_exceptions WHERE driver_id=? AND shipment_id IS ? AND thread_id=? "
                                    "AND exception_status='ESCALATED' ORDER BY rowid DESC LIMIT 1",
                                    (ctx.driver_id, a.shipment_id, ctx.thread_id)).fetchone()
        if existing:
            return {"escalated": True, "handoff_id": existing["exception_id"], "already": True,
                    "message_for_driver": "The operations team already has your case and will contact you."}
        eta = None
        appt = None
        if sh:
            e, src, conf = sc.effective_eta(ctx.conn, a.shipment_id)
            eta = {"time": e.isoformat(), "source": src, "confidence": conf}
            ap = ctx.conn.execute("SELECT appointment_id, appointment_status, slot_id FROM appointments WHERE shipment_id=? AND is_current=1 "
                                  "AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')", (a.shipment_id,)).fetchone()
            appt = dict(ap) if ap else None
        shown = [o for e in chat_store.system_entries(ctx.conn, ctx.thread_id, "options_shown") if e.get("shipment") == a.shipment_id
                 for o in e.get("options", [])]
        holds = [dict(r) for r in ctx.conn.execute(
            "SELECT slot_id, hold_status FROM slot_holds WHERE shipment_id IS ? AND driver_id=? ORDER BY rowid", (a.shipment_id, ctx.driver_id))]
        contact = _contact(ctx.conn, sh["destination_facility_id"]) if sh else None
        handoff = {
            "reason_code": a.reason_code, "summary": UNTRUSTED + summary, "driver_id": ctx.driver_id, "shipment_id": a.shipment_id,
            "thread_id": ctx.thread_id, "eta": eta, "priority": sh["priority_code"] if sh else None,
            "load_type": ("temperature-controlled" if sh["temperature_control_required"] else sh["product_category"]) if sh else None,
            "latest_finish": (lf.isoformat() if sh and (lf := _latest_finish(ctx, a.shipment_id)) else None),
            "current_appointment": appt, "options_shown": shown, "holds_tried": holds, "created_at": db.iso(ctx.now),
            "suggested_next_step": NEXT_STEP[a.reason_code],
            "data_issues": ([] if (contact or not sh) else ["no active facility contact with an email: notify by phone or the ops console"]),
        }
        eid = _upsert_exception(ctx, sh, status="ESCALATED", exc_type="UNKNOWN" if not sh else "DELAY",
                                description=f"[{a.reason_code}] {UNTRUSTED}{summary}")
        if a.reason_code == "SAFETY":
            ctx.conn.execute("UPDATE driver_exceptions SET severity_code='CRITICAL' WHERE exception_id=?", (eid,))
        chat_store.set_thread(ctx.conn, ctx.thread_id, status="ESCALATED")
        chat_store.system_log(ctx.conn, ctx.thread_id, "handoff", {"handoff_id": eid, **handoff}, ctx.now)
        if sh:
            _queue_message(ctx, a.shipment_id, appt["appointment_id"] if appt else None, "INTERNAL",
                           contact["email"] if contact else FALLBACK_OPS, f"ESCALATION {a.reason_code} {a.shipment_id}",
                           json.dumps({"handoff_id": eid, **handoff}, default=str, sort_keys=True))
    return {"escalated": True, "handoff_id": eid, "message_for_driver":
            "I have passed your case to the operations team with all the details. They will contact you; you do not need to repeat anything."}


# ---- registry ------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    model: type[BaseModel]
    fn: Callable[[ToolContext, BaseModel], dict]


TOOLS: dict[str, Tool] = {t.name: t for t in (
    Tool("get_my_shipments", "List the signed-in driver's active shipments with ETA. Use first when the shipment is not clear.", NoArgs, get_my_shipments),
    Tool("get_shipment_context", "Facts for ONE of the driver's shipments: ETA with source, current appointment and whether it is still workable, any live hold.", ShipmentArgs, get_shipment_context),
    Tool("declare_eta", "Record what the driver said about their delay or arrival. Use delay_kind=REPAIR_ONLY if the minutes are only repair time.", DeclareEtaArgs, declare_eta),
    Tool("list_options", "Suggest up to 3 feasible later slots. Suggestions only: nothing is reserved. Never state a slot that this did not return.", ShipmentArgs, list_options),
    Tool("hold_option", "Reserve a suggested slot for a few minutes while the driver decides. Use the option_ref from list_options.", HoldArgs, hold_option),
    Tool("confirm_option", "Only after the driver has clearly said yes to a held option: request it. The warehouse still has to confirm.", HoldRef, confirm_option),
    Tool("cancel_hold", "Release a held option the driver does not want.", HoldRef, cancel_hold),
    Tool("escalate_to_human", "Hand the case to operations when no safe answer exists (no slot, safety, contradictory data, penalty, ambiguous shipment).", EscalateArgs, escalate_to_human),
)}


def schemas() -> list[dict]:
    return [{"name": t.name, "description": t.description, "parameters": t.model.model_json_schema()} for t in TOOLS.values()]


def call_tool(ctx: ToolContext, name: str, raw_args: dict) -> dict:
    """Validate and run one tool call. Never raises: errors become results the model can read."""
    tool = TOOLS.get(name)
    if tool is None:
        return {"error": "unknown tool"}
    try:
        if ctx.conn.in_transaction:   # a leaked transaction would silently join later writes: fail safe instead
            raise RuntimeError("connection is already inside a transaction")
        args = tool.model.model_validate(raw_args or {})
        return tool.fn(ctx, args)
    except ValidationError as e:
        return {"error": "invalid arguments", "fields": sorted({str(err["loc"][0]) for err in e.errors() if err["loc"]})}
    except ToolError as e:
        return {"error": str(e)}
    except Exception as e:  # noqa: BLE001 - a tool bug or database error must not crash the turn or leak internals to the model
        log.error("tool %s failed: %s", name, type(e).__name__)
        return {"error": "temporary problem, please try again"}
