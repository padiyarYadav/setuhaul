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
import fleet
import guardrails
import priority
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
    delay_kind: Literal["TOTAL_DELAY", "REPAIR_ONLY"] = Field(
        "TOTAL_DELAY", description="Default TOTAL_DELAY ('30 minutes late', 'about an hour late'). Use REPAIR_ONLY only when the driver says the "
                                   "minutes are just the repair time and driving time comes after")
    stated_eta: str | None = Field(None, max_length=40, description="arrival time the driver gave, ISO or HH:MM")
    approximate: bool = Field(False, description="true if the driver said around/about/maybe")
    reason: Literal["TRAFFIC", "BREAKDOWN", "WEATHER", "LATE_DEPARTURE", "LOADING_DELAY", "ROUTE_ISSUE", "OTHER"] = "OTHER"
    latest_finish: str | None = Field(None, max_length=40, description="latest time the driver can finish unloading, ISO or HH:MM")
    note: str | None = Field(None, max_length=200)


class HoldArgs(Args):
    shipment_id: str = Field(max_length=40)
    option_number: int = Field(ge=1, le=5, description="the number of an option from the LATEST list_options result shown to the driver")


class EscalateArgs(Args):
    shipment_id: str | None = Field(None, max_length=40)
    reason_code: Literal["NO_FEASIBLE_SLOT", "SAFETY", "CONTRADICTORY_DATA", "PENALTY_DISPUTE", "AMBIGUOUS_SHIPMENT",
                         "DRIVER_REQUEST", "CLARIFICATION_LIMIT", "DRIVER_NO_RESPONSE", "OTHER"]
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


def _option(o: sc.Option, number: int) -> dict:
    """A numbered, human-facing option. Slot ids stay in code: the model only ever sees the number."""
    return {"number": number, "dock": o.dock_code, "start": o.start.isoformat(), "end": o.end.isoformat(),
            "note": "; ".join(o.warnings) or None}


def _slot_view(conn, slot_id: str) -> dict:
    r = conn.execute("SELECT d.dock_code, s.slot_start_ts, s.slot_end_ts FROM appointment_slots s JOIN docks d ON d.dock_id=s.dock_id "
                     "WHERE s.slot_id=?", (slot_id,)).fetchone()
    return {"dock": r["dock_code"], "start": r["slot_start_ts"], "end": r["slot_end_ts"]} if r else {}


def _result(r: cap.Result, conn=None) -> dict:
    """Model-facing result: reason codes, times and numbered alternatives. No slot, hold or appointment ids."""
    d = {"ok": r.ok, "status": r.status, "reason": r.reason, "replayed": r.replayed,
         "expires_at": r.expires_at.isoformat() if r.expires_at else None,
         "alternatives": [_option(o, i + 1) for i, o in enumerate(r.alternatives)]}
    if r.ok and conn is not None and r.slot_ids:
        d["option"] = _slot_view(conn, r.slot_ids[0])
    if r.reason not in PRIVATE_DETAIL:
        d["detail"] = r.detail
    return d


def _latest_options(ctx: ToolContext, shipment_id: str) -> list[str]:
    """Slot refs of the LATEST option list shown for this shipment in this thread (fresh alternatives count as a new list)."""
    entries = [e for e in chat_store.system_entries(ctx.conn, ctx.thread_id, "options_shown") if e.get("shipment") == shipment_id]
    return entries[-1].get("options", []) if entries else []


def _latest_hold(ctx: ToolContext, shipment_id: str):
    return ctx.conn.execute("SELECT hold_id, hold_status, idempotency_key FROM slot_holds WHERE driver_id=? AND shipment_id=? "
                            "ORDER BY rowid DESC LIMIT 1", (ctx.driver_id, shipment_id)).fetchone()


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
def _log_alternatives(ctx: ToolContext, shipment_id: str, r: cap.Result) -> None:
    """Fresh alternatives returned by a failed hold/confirm become the NEWEST option list: their numbers are what the driver sees next."""
    if r.alternatives:
        with _tx(ctx.conn):
            chat_store.system_log(ctx.conn, ctx.thread_id, "options_shown",
                                  {"shipment": shipment_id, "options": [o.slot_ids[0] for o in r.alternatives], "rejected": {}}, ctx.now)


REASON_TEXT = {
    "TOO_EARLY": "the truck cannot reach the dock in time for that slot at the current ETA",
    "DOCK_EVENT": "the dock has a breakdown or maintenance at that time",
    "DOCK_UNAVAILABLE": "that dock is not available",
    "SLOT_BLOCKED": "that slot has been blocked",
    "DOCK_WEIGHT_LIMIT": "the load is above that dock's weight limit",
    "DOCK_TYPE_MISMATCH": "that dock does not suit this load",
    "AFTER_LATEST_FINISH": "unloading would finish after the driver's latest finish time",
    "AFTER_CLOSE": "unloading would run past the closing time",
    "AFTER_LAST_START": "that start is after the last allowed start time",
    "UNLOAD_TOO_LONG": "the following slot needed for the unload is not free",
}


def _hm(ts) -> str:
    return (sc._dt(ts) if isinstance(ts, str) else ts).strftime("%H:%M")


def _appointment_problems(ctx: ToolContext, shipment_id: str) -> list[str]:
    """Plain sentences about why the driver's CURRENT appointment may not work (dock events first: they matter most), or []."""
    ap = ctx.conn.execute(
        "SELECT a.appointment_id, s.slot_id, s.dock_id, s.slot_start_ts, s.slot_end_ts, d.dock_code FROM appointments a "
        "JOIN appointment_slots s ON s.slot_id=a.slot_id JOIN docks d ON d.dock_id=s.dock_id WHERE a.shipment_id=? AND a.is_current=1 "
        "AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED')", (shipment_id,)).fetchone()
    if not ap:
        return []
    out, s0, s1 = [], sc._dt(ap["slot_start_ts"]), sc._dt(ap["slot_end_ts"])
    for es, ee, etype in sc._event_intervals(ctx.conn, ap["dock_id"]):
        if etype in sc.BLOCKING_EVENTS and es < s1 and (ee is None or ee > s0):
            out.append(f"Dock {ap['dock_code']} has a {etype.lower().replace('_', ' ')} from {_hm(es)} to {_hm(ee) if ee else 'further notice'}, "
                       f"so the current slot ({_hm(s0)} to {_hm(s1)}) may not be usable.")
    f = sc.check_feasibility(ctx.conn, shipment_id, ap["slot_id"], ctx.now, ignore_appointment_id=ap["appointment_id"])
    if not f.ok and f.reason != sc.DOCK_EVENT:
        out.append(f"The current slot (Dock {ap['dock_code']}, {_hm(s0)} to {_hm(s1)}) may not work: {REASON_TEXT.get(f.reason, f.reason)}.")
    return out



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
                       "end": appt["slot_end_ts"], "still_workable_with_current_eta": f.ok, "problem_code": f.reason}   # code kept for evals; must_tell_driver has the words
    hold = ctx.conn.execute("SELECT hold_id, hold_expires_at FROM slot_holds WHERE shipment_id=? AND driver_id=? AND hold_status='HELD' "
                            "AND hold_expires_at>?", (a.shipment_id, ctx.driver_id, db.iso(ctx.now))).fetchone()
    with _tx(ctx.conn):
        chat_store.set_thread(ctx.conn, ctx.thread_id, shipment_id=a.shipment_id)
    return {"shipment_id": a.shipment_id, "status": sh["current_status"], "priority": sh["priority_code"],
            "load": "temperature-controlled" if sh["temperature_control_required"] else sh["product_category"],
            "required_dock_type": sh["required_dock_type"], "unload_minutes": sh["expected_unload_min"],
            "eta": {"time": e.isoformat(), "source": src, "confidence": conf}, "current_appointment": appointment,
            "live_hold": {"expires_at": hold["hold_expires_at"]} if hold else None,
            "latest_finish_stated": (lf.isoformat() if (lf := _latest_finish(ctx, a.shipment_id)) else None),
            "must_tell_driver": _appointment_problems(ctx, a.shipment_id)}


NOTHING_PROMISED = "Nothing is promised until they do."
NO_SLOT_SENTENCE = "No slot is available for that time, so the operations team will contact you. " + NOTHING_PROMISED


def focus_tracking_note(conn, driver_id: str, thread_id: str, now: datetime) -> str | None:
    """The cross-check sentence for the driver's current trip (the thread's shipment, else their tracked one), or None. In the demo it adds ONE simulated point; it never chooses or moves a slot
    or the ETA on file. Used by the chat service (model on) and by the code-only paths (model off)."""
    th = conn.execute("SELECT shipment_id FROM chat_threads WHERE thread_id=? AND driver_id=?", (thread_id, driver_id)).fetchone()
    sid = th["shipment_id"] if th and th["shipment_id"] else None
    if sid is None:
        sh = next((r for r in fleet.tracked_shipments(conn) if r["driver_id"] == driver_id), None)
        sid = sh["shipment_id"] if sh else None
    if sid is None:
        return None
    fleet.ensure_driver_position(conn, driver_id, now)
    return tracking_sentence(conn, driver_id, sid, now, sc.effective_eta(conn, sid)[0])


def tracking_sentence(conn, driver_id: str, shipment_id: str, now: datetime, claimed: datetime, corrected: datetime | None = None) -> str | None:
    """Code-built: when a FRESH position says the truck arrives LATER than `claimed` by more than the threshold, one plain sentence with the distance and the position-based time. Else None."""
    pc = fleet.position_check(conn, driver_id, shipment_id, claimed, now)
    if pc is None or not (pc.fresh and pc.mismatch and pc.gap_min > 0):
        return None
    fac = conn.execute("SELECT f.facility_name FROM shipments s JOIN facilities f ON f.facility_id=s.destination_facility_id WHERE s.shipment_id=?", (shipment_id,)).fetchone()
    eta = corrected or max(claimed, etamod._ceil_minute(pc.eta_arrival), now)
    return (f"Our tracking shows you about {pc.distance_km:.0f} km from {fac[0] if fac else 'the facility'}, so our tracking suggests you arrive at {eta:%H:%M}, not {max(claimed, now):%H:%M}. "
            f"If that is wrong, tell me your real arrival time; if you need a later slot, tell me how late you will be.")


def declare_eta(ctx: ToolContext, a: DeclareEtaArgs) -> dict:
    sh = _own(ctx, a.shipment_id)
    stated, finish = _parse_dt(a.stated_eta, ctx.now), _parse_dt(a.latest_finish, ctx.now)
    ignored_stated = False
    if stated is not None and (a.delay_minutes is not None or ctx.user_text.strip()):
        # Found in the real ladder runs: the model passed BOTH the delay the driver said AND a 'stated' arrival time it had copied from the ETA
        # on file, and the copy silently won ('about an hour late' was ignored). A stated time only counts if it is in the driver's own words.
        # Only the CURRENT message counts: older messages (including the seeded history, which already contains the ETA on file) are exactly
        # where the copied value came from.
        if stated.hour * 60 + stated.minute not in guardrails.minutes_in(ctx.user_text):
            stated, ignored_stated = None, True
    said = etamod.parse_delay_minutes(ctx.user_text)
    delay_minutes = a.delay_minutes
    if said is not None and a.delay_kind != "REPAIR_ONLY" and stated is None and delay_minutes != said:
        delay_minutes = said   # code reads the duration in the driver's own words ('1.5 hours' is 90): the model's number never wins over the text
    exc_type = {"BREAKDOWN": "BREAKDOWN", "TRAFFIC": "TRAFFIC", "WEATHER": "WEATHER"}.get(a.reason, "DELAY")
    fin_ts = db.iso(finish) if finish else None
    with _tx(ctx.conn):   # read-modify-write as one unit: two concurrent requests cannot create duplicate rows
        plan = sc._dt(sh["original_eta_ts"])   # "N minutes late" is measured against the plan: retries and corrections replace, never stack
        est = etamod.revise_eta(plan, ctx.now, delay_minutes=delay_minutes, delay_kind=a.delay_kind, stated_eta=stated,
                                approximate=a.approximate)
        claimed, pc, position_note = est.eta, None, None
        if est.eta is not None:   # class guidance item 8: the driver's claim is cross-checked against their position (confidence, a mismatch flag, a correction when the position says later)
            fleet.ensure_driver_position(ctx.conn, ctx.driver_id, ctx.now)
            pc = fleet.position_check(ctx.conn, ctx.driver_id, a.shipment_id, est.eta, ctx.now)
            est = etamod.apply_position(est, pc, ctx.now)
            if est.mismatch and pc is not None and est.eta != claimed:
                fac = ctx.conn.execute("SELECT f.facility_name FROM shipments s JOIN facilities f ON f.facility_id=s.destination_facility_id WHERE s.shipment_id=?", (a.shipment_id,)).fetchone()
                position_note = (f"Our tracking shows you about {pc.distance_km:.0f} km from {fac[0] if fac else 'the facility'}, so we estimate you arrive at {est.eta:%H:%M}, not {claimed:%H:%M}. "
                                 f"If that is wrong, tell me your real arrival time.")
        chat_store.set_thread(ctx.conn, ctx.thread_id, shipment_id=a.shipment_id, intent="REPORT_DELAY")
        prior = _open_exception(ctx.conn, ctx.driver_id, a.shipment_id)
        if est.eta is None and ignored_stated and delay_minutes is None:
            # Found in the final run (L1): a driver who is NOT late only asked about slots, and the model 'declared' the ETA already on file
            # as if the driver had stated it, silently upgrading a low-confidence estimate to a driver-declared one. Nothing is recorded,
            # nothing blocks: the ETA on file stays and options remain available. A deadline the driver gave is still kept.
            if finish is not None:
                _upsert_exception(ctx, sh, status=(prior["exception_status"] if prior else "OPEN"), exc_type=exc_type, latest_finish=fin_ts,
                                  description=(a.note or "driver gave a finish time"))
            return {"recorded": False, "note": "stated_eta was ignored: that time is not in the driver's own words. The ETA on file is unchanged. "
                                               "Only record an ETA when the driver says how late they are or when they will arrive.",
                    "eta_on_file": sc.effective_eta(ctx.conn, a.shipment_id)[0].isoformat()}
        if est.eta is None and finish is not None and prior is not None and prior["declared_eta_ts"] and not ignored_stated \
                and delay_minutes is None:
            # Found in the real run (L2): the driver only gave a finish time, and the call used to reset the case to 'needs information',
            # so the assistant asked again for a delay the driver had already given. Keep the ETA on record, just add the deadline.
            _upsert_exception(ctx, sh, status="OPEN", exc_type=exc_type, latest_finish=fin_ts, description=(a.note or prior["description"]))
            return {"recorded": True, "eta": sc._dt(prior["declared_eta_ts"]).isoformat(), "confidence": "kept", "basis": "kept the earlier estimate; added the finish time",
                    "latest_finish": finish.isoformat(), "must_tell_driver": _appointment_problems(ctx, a.shipment_id)}
        if est.eta is None:  # nothing to record yet: ask the driver
            _upsert_exception(ctx, sh, status="NEEDS_INFORMATION", exc_type=exc_type, delay_min=delay_minutes, latest_finish=fin_ts,
                              description=(a.note or est.basis))
            return {"recorded": False, "needs_clarification": est.question, "basis": est.basis}
        # trust order: a driver never silently overrides what operations or the warehouse have put on file
        higher = ctx.conn.execute(
            "SELECT source_type, declared_eta_ts FROM eta_updates WHERE shipment_id=? AND source_type IN "
            "('WAREHOUSE_ESTIMATE','OPERATIONS_OVERRIDE') ORDER BY created_at DESC, rowid DESC LIMIT 1", (a.shipment_id,)).fetchone()
        if higher and sc._dt(higher["declared_eta_ts"]) != est.eta:
            _upsert_exception(ctx, sh, status="NEEDS_INFORMATION", exc_type=exc_type, delay_min=delay_minutes,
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
                 a.reason, (("[POSITION] " + est.basis + (" | " + a.note if a.note else "")) if position_note else (a.note or est.basis))[:200], db.iso(stamp)))
        _upsert_exception(ctx, sh, status="OPEN", exc_type=exc_type, delay_min=delay_minutes, declared_eta=db.iso(est.eta),
                          latest_finish=fin_ts, description=(a.note or est.basis))
    out = {"recorded": True, "eta": est.eta.isoformat(), "confidence": est.confidence, "basis": est.basis, "eta_mismatch": est.mismatch,
           "latest_finish": finish.isoformat() if finish else None,
           "must_tell_driver": ([position_note] if position_note else []) + _appointment_problems(ctx, a.shipment_id)}
    if ignored_stated:
        out["note"] = "stated_eta was ignored: that time is not in the driver's words. The delay minutes were used."
    return out


def list_options(ctx: ToolContext, a: ShipmentArgs) -> dict:
    sh = _own(ctx, a.shipment_id)
    exc = _open_exception(ctx.conn, ctx.driver_id, a.shipment_id)
    if exc and exc["exception_status"] == "NEEDS_INFORMATION":
        return {"options": [], "blocked": "A clear delay or arrival time is still needed before options can be shown."}
    latest = _latest_finish(ctx, a.shipment_id)
    protected, n_higher = priority.protected_slots(ctx.conn, a.shipment_id, ctx.now)   # offer-time priority: the earliest slot a higher-ranked truck is waiting for
    res = sc.list_options(ctx.conn, a.shipment_id, ctx.now, latest_finish=latest, limit=3, exclude_slots=protected)
    held_back = bool(protected) and (res.rejected.get(sc.RESERVED_FOR_HIGHER_PRIORITY, 0) > 0) and bool(res.options)
    if protected and not res.options:   # never starve: if leaving the protected slots out leaves nothing, show them after all
        res = sc.list_options(ctx.conn, a.shipment_id, ctx.now, latest_finish=latest, limit=3)
        held_back = False
    options = [_option(o, i + 1) for i, o in enumerate(res.options)]
    with _tx(ctx.conn):
        chat_store.system_log(ctx.conn, ctx.thread_id, "options_shown",
                              {"shipment": a.shipment_id, "options": [o.slot_ids[0] for o in res.options],
                               "rejected": dict(res.rejected) if not options else {}}, ctx.now)
        if options and exc:
            _upsert_exception(ctx, sh, status="SLOT_OPTIONS_SHARED")
    out = {"options": options, "eta_used": res.eta.isoformat() if res.eta else None, "eta_confidence": res.eta_confidence,
           "note": "These are suggestions only. Nothing is reserved until hold_option succeeds."}
    if held_back:
        out["must_tell_driver"] = ["The earliest slot is being offered first to a higher-priority delivery, so these are the next best options."]
    position_no_slot = None
    lastn = ctx.conn.execute("SELECT note FROM eta_updates WHERE shipment_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1", (a.shipment_id,)).fetchone()
    if res.eta and lastn and (lastn["note"] or "").startswith("[POSITION]"):
        if options:
            out.setdefault("must_tell_driver", []).append(f"These options start from {res.eta:%H:%M}, the arrival time our tracking estimates, not from the delay you mentioned.")
        else:
            position_no_slot = NO_SLOT_SENTENCE
    if not options:
        # Found in the first real ladder run (L6): the model said 'I will escalate this' and never called the tool. Rule 8 is enforced in code:
        # when no feasible slot exists the hand-off is written here, and the model only relays it.
        top = ", ".join(f"{k} x{v}" for k, v in sorted(res.rejected.items(), key=lambda kv: -kv[1])[:4])
        h = _do_escalate(ctx, a.shipment_id, "NO_FEASIBLE_SLOT",
                         f"No feasible slot for shipment {a.shipment_id} with ETA {_hm(res.eta)} (reasons: {top}).")
        out["no_option_reasons"] = dict(res.rejected)
        out["escalated"] = True
        out["handoff_id"] = h.get("handoff_id")
        if position_no_slot and "error" not in h:      # only said when the hand-off really exists
            out.setdefault("must_tell_driver", []).append(position_no_slot)
        out["message_for_driver"] = h["message_for_driver"]
        out["instruction"] = ("No feasible slot exists and the case has ALREADY been handed to the operations team. Tell the driver plainly "
                              "that no safe slot is available and that a person will follow up. Do not offer or invent other slots.")
        if position_no_slot and "error" not in h:
            # ONE ops sentence: the system says it (must_tell_driver), so the model is told not to add a second hand-off sentence of its own
            out.pop("message_for_driver", None)
            out["instruction"] = ("No feasible slot exists and the case has ALREADY been handed to the operations team. Say the must_tell_driver sentences and nothing else about "
                                  "the hand-off: do not add another sentence saying a person, the team or operations will contact or follow up. Do not offer or invent other slots.")
    return out


def hold_option(ctx: ToolContext, a: HoldArgs) -> dict:
    _own(ctx, a.shipment_id)
    refs = _latest_options(ctx, a.shipment_id)       # only what list_options (or a fresh alternative) actually offered, resolved in code
    if not 1 <= a.option_number <= len(refs):
        raise ToolError(f"There is no option number {a.option_number} in the latest list shown to this driver. Call list_options first.")
    slot_id = refs[a.option_number - 1]
    key = f"{ctx.turn}:{a.shipment_id}:{slot_id}"    # derived here from the driver's turn, never chosen by the model
    r = cap.hold_slot(ctx.conn, ctx.driver_id, a.shipment_id, slot_id, ctx.now, key, latest_finish=_latest_finish(ctx, a.shipment_id))
    with _tx(ctx.conn):
        chat_store.system_log(ctx.conn, ctx.thread_id, "hold_result", {"shipment": a.shipment_id, "slot": slot_id, "ok": r.ok,
                                                                         "reason": r.reason, "hold_id": r.hold_id}, ctx.now)
    _log_alternatives(ctx, a.shipment_id, r)
    out = _result(r, ctx.conn)
    if r.ok:
        out["next"] = "Held for a few minutes. Ask the driver to confirm. You cannot confirm in this same message."
    return out


def _tentative_times(ctx: ToolContext, shipment_id: str, chosen_slot: str | None) -> list[dict]:
    """The times a THIRD_PARTY facility is asked to choose from: the driver's choice first, then up to two more feasible slots (never held, only proposed)."""
    out = []
    def view(i, slot_id):
        v = _slot_view(ctx.conn, slot_id)
        out.append({"n": i, "slot_id": slot_id, "dock": v.get("dock"), "start": v.get("start"), "end": v.get("end")})
    if chosen_slot:
        view(1, chosen_slot)
    try:
        more = sc.list_options(ctx.conn, shipment_id, ctx.now, latest_finish=_latest_finish(ctx, shipment_id), limit=4, exclude_slots=frozenset({chosen_slot} if chosen_slot else ()))
        for o in more.options:
            if len(out) >= 3:
                break
            if o.slot_ids and o.slot_ids[0] != chosen_slot:
                view(len(out) + 1, o.slot_ids[0])
    except Exception as e:  # noqa: BLE001 - alternatives are a courtesy: never fail the driver's request because of them
        log.error("tentative times: %s", type(e).__name__)
    return out


def confirm_option(ctx: ToolContext, a: ShipmentArgs) -> dict:
    _own(ctx, a.shipment_id)
    h = _latest_hold(ctx, a.shipment_id)
    if h is None:
        raise ToolError("Nothing is held for this shipment. Show options and hold one first.")
    if h["idempotency_key"].rsplit(":", 2)[0] == ctx.turn:   # enforced in code: the hold needs an earlier driver turn
        raise ToolError("This hold was made in the driver's current message. Show it to the driver and wait for a clear yes in "
                        "their NEXT message before confirming.")
    if not guardrails.is_affirmative(ctx.user_text):   # code, not prompt: a booking request needs a clear yes in THIS message
        raise ToolError("The driver's latest message is not a clear yes. Ask them plainly to confirm (for example 'Reply YES to "
                        "confirm'), and only call confirm_option after they do.")
    r = cap.confirm_hold(ctx.conn, ctx.driver_id, h["hold_id"], ctx.now, latest_finish=_latest_finish(ctx, a.shipment_id))
    out = _result(r, ctx.conn)
    if r.ok and r.status == "CONFIRMED":
        # OWN facility (class guidance item 5): the choice is booked directly, no confirmation request and no email to wait for
        with _tx(ctx.conn):
            sh = ctx.conn.execute("SELECT * FROM shipments WHERE shipment_id=?", (a.shipment_id,)).fetchone()
            _upsert_exception(ctx, sh, status="RESOLVED")
            chat_store.set_thread(ctx.conn, ctx.thread_id, status="RESOLVED")
        out["next"] = "Booked directly: this is our own facility, so no warehouse confirmation is needed. Tell the driver it is booked, with the dock and time."
    elif r.ok:
        with _tx(ctx.conn):   # idempotent: also repairs a missing request if an earlier attempt crashed after the commit
            sh = ctx.conn.execute("SELECT * FROM shipments WHERE shipment_id=?", (a.shipment_id,)).fetchone()
            if not ctx.conn.execute("SELECT 1 FROM operational_messages WHERE appointment_id=? AND channel='EMAIL'",
                                    (r.appointment_id,)).fetchone():
                c = _contact(ctx.conn, sh["destination_facility_id"])
                tentative = _tentative_times(ctx, a.shipment_id, r.slot_ids[0] if r.slot_ids else None)
                _queue_message(ctx, a.shipment_id, r.appointment_id, "EMAIL", c["email"] if c else FALLBACK_OPS,
                               f"Slot request {r.appointment_id} awaiting your confirmation ({len(tentative)} tentative times)",
                               json.dumps({"appointment_id": r.appointment_id, "shipment_id": a.shipment_id, "tentative_times": tentative,
                                           "ask": "Please reply with the number of the time you accept, or reject. No reply within the timeout and the request lapses."}, sort_keys=True))
            _upsert_exception(ctx, sh, status="WAITING_CONFIRMATION")
            chat_store.set_thread(ctx.conn, ctx.thread_id, status="WAITING_FOR_WAREHOUSE")
        out["next"] = "The request is sent to the warehouse. It is NOT confirmed until the warehouse confirms."
    else:
        _log_alternatives(ctx, a.shipment_id, r)
    return out


def cancel_hold(ctx: ToolContext, a: ShipmentArgs) -> dict:
    _own(ctx, a.shipment_id)
    h = _latest_hold(ctx, a.shipment_id)
    if h is None or h["hold_status"] != "HELD":
        return {"ok": True, "status": "NOTHING_HELD"}
    return _result(cap.release_hold(ctx.conn, ctx.driver_id, h["hold_id"], ctx.now))


NEXT_STEP = {
    "NO_FEASIBLE_SLOT": "Warehouse planner: find or approve a manual slot (including any after-hours approval) and call the driver.",
    "SAFETY": "Operations: call the driver now and confirm they are safe before anything else.",
    "CONTRADICTORY_DATA": "Operations: reconcile the ETA on file with the driver's, then reply to the driver.",
    "PENALTY_DISPUTE": "Operations/commercial: review penalty exposure with the carrier.",
    "AMBIGUOUS_SHIPMENT": "Operations: confirm which shipment the driver means and update the thread.",
    "DRIVER_REQUEST": "Operations: the driver asked for a person; call them back.",
    "CLARIFICATION_LIMIT": "Operations: two clarifying questions did not get the facts needed (delay, arrival time or finish time); call the driver and fill them in.",
    "DRIVER_NO_RESPONSE": "Operations: options were offered, the driver was nudged twice and did not answer; try to reach the driver, then decide.",
    "OTHER": "Operations: review the thread and decide.",
}
UNTRUSTED = "[driver-reported text, untrusted] "
SAFETY_MESSAGE = ("If you or anyone is hurt or in danger, call 112 (emergency services) right now. I have alerted the operations team with all the "
                  "details and they will contact you straight away. Stay safe and do not worry about the delivery.")


def _clean(text: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", " ", text).strip()[:500]


def escalate_to_human(ctx: ToolContext, a: EscalateArgs) -> dict:
    """Model-initiated hand-off. If the model chose a vague reason but the driver's own message clearly says safety or penalty, code files it under
    that reason (and records that it did). It never downgrades a specific reason and never changes code-initiated hand-offs."""
    reason, upgraded_from = a.reason_code, None
    forced = guardrails.classify_escalation(ctx.user_text)
    if forced and reason in guardrails.VAGUE_REASONS:
        reason, upgraded_from = forced, a.reason_code
    out = _do_escalate(ctx, a.shipment_id, reason, a.summary, upgraded_from=upgraded_from)
    out["reason_code"] = reason
    if upgraded_from:
        out["reason_upgraded_from"] = upgraded_from
    return out


def _refresh_handoff(ctx: ToolContext, exception_id: str, shipment_id: str | None, summary: str, reason_code: str) -> None:
    """A repeated hand-off for the same open case: keep ONE case, update its details (newest summary, ETA on file, update count). No second row, no second email."""
    row = ctx.conn.execute("SELECT description FROM driver_exceptions WHERE exception_id=?", (exception_id,)).fetchone()
    new_desc = (row["description"] + f" | UPDATE {ctx.now.strftime('%H:%M')}: {summary}")[:900] if row else f"[{reason_code}] {UNTRUSTED}{summary}"   # the first summary is kept
    if row and summary not in row["description"]:
        ctx.conn.execute("UPDATE driver_exceptions SET description=? WHERE exception_id=?", (new_desc, exception_id))
    msg = ctx.conn.execute("SELECT operational_message_id, message_body FROM operational_messages WHERE subject LIKE 'ESCALATION%' "
                           "AND json_valid(message_body) AND json_extract(message_body, '$.handoff_id') = ? ORDER BY rowid DESC LIMIT 1", (exception_id,)).fetchone()
    if msg:
        try:
            body = json.loads(msg["message_body"])
        except ValueError:
            return
        ups = body.setdefault("updates", [])
        if not ups or ups[-1].get("summary") != UNTRUSTED + summary:   # a flood of identical messages adds nothing
            ups.append({"at": db.iso(ctx.now), "summary": UNTRUSTED + summary})   # the original summary stays in the record
        del ups[:-20]                                                  # only the last 20 updates are kept
        body["summary"] = UNTRUSTED + summary
        body["updated_at"] = db.iso(ctx.now)
        body["update_count"] = int(body.get("update_count", 0)) + 1
        if shipment_id:
            try:
                e, src, conf = sc.effective_eta(ctx.conn, shipment_id)
                body["eta"] = {"time": e.isoformat(), "source": src, "confidence": conf}
            except ValueError:
                pass
        ctx.conn.execute("UPDATE operational_messages SET message_body=? WHERE operational_message_id=?",
                         (json.dumps(body, default=str, sort_keys=True), msg["operational_message_id"]))
    chat_store.system_log(ctx.conn, ctx.thread_id, "handoff_refreshed", {"handoff_id": exception_id, "reason_code": reason_code}, ctx.now)


def _do_escalate(ctx: ToolContext, shipment_id: str | None, reason_code: str, raw_summary: str, upgraded_from: str | None = None) -> dict:
    """The one place a hand-off is written (called by the tool, by list_options when no slot exists, and by the promise guardrail).

    The exception and its de-duplication use the shipment the driver NAMED (possibly none). `ref` is the shipment used to describe the case and to
    carry the notification: the named one, or, when none was named, the driver's most imminent active shipment (flagged in the record). Found in
    the real safety run: an injury was escalated with no shipment id, and the operational message table needs one, so nobody was notified."""
    a = EscalateArgs(shipment_id=shipment_id, reason_code=reason_code, summary=raw_summary[:500])
    sh = _own(ctx, a.shipment_id) if a.shipment_id else None
    summary = _clean(a.summary)
    with _tx(ctx.conn):   # one case, one hand-off, even if two requests escalate at once
        # One open hand-off per (driver, shipment, reason): a repeat of the SAME reason, in this thread or a later one, whether or not the shipment was
        # named this time, REFRESHES the open case instead of creating a second one (ops saw older duplicates for SHP1012 and SHP1015). A NEW reason is
        # new information: a safety report after a 'no feasible slot' hand-off still gets its own critical hand-off and notification.
        existing = ctx.conn.execute(
            "SELECT exception_id FROM driver_exceptions WHERE driver_id=? AND exception_status='ESCALATED' AND description LIKE ? "
            "AND (shipment_id IS ? OR shipment_id IS NULL OR (? IS NULL AND shipment_id = (SELECT shipment_id FROM chat_threads WHERE thread_id=?))) ORDER BY rowid DESC LIMIT 1",
            (ctx.driver_id, f"[{a.reason_code}]%", a.shipment_id, a.shipment_id, ctx.thread_id)).fetchone()   # an unnamed shipment matches only unnamed cases or this thread's shipment, never another of the driver's
        if existing:
            _refresh_handoff(ctx, existing["exception_id"], a.shipment_id, summary, a.reason_code)
            return {"escalated": True, "handoff_id": existing["exception_id"], "already": True,
                    "message_for_driver": SAFETY_MESSAGE if a.reason_code == "SAFETY" else "The operations team already has your case and will contact you."}
        ref, anchor_note = sh, None
        if sh is None:
            active = ctx.conn.execute("SELECT s.* FROM shipments s WHERE s.driver_id=? AND s.current_status NOT IN ('COMPLETED','CANCELLED')", (ctx.driver_id,)).fetchall()
            if active:
                def when(r):   # a shipment with no ETA row must never stop a safety escalation
                    try:
                        return sc.effective_eta(ctx.conn, r["shipment_id"])[0]
                    except ValueError:
                        return datetime.max.replace(tzinfo=sc.IST)
                ref = min(active, key=when)
                anchor_note = (f"driver did not name a shipment: notification anchored to {ref['shipment_id']}"
                               + (f" (the driver has {len(active)} active shipments: confirm which one with the driver)" if len(active) > 1 else ""))
        rid = ref["shipment_id"] if ref else None
        eta = None
        appt = None
        if ref:
            try:
                e, src, conf = sc.effective_eta(ctx.conn, rid)
                eta = {"time": e.isoformat(), "source": src, "confidence": conf}
            except ValueError:
                eta = None
            ap = ctx.conn.execute("SELECT appointment_id, appointment_status, slot_id FROM appointments WHERE shipment_id=? AND is_current=1 "
                                  "AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')", (rid,)).fetchone()
            appt = dict(ap) if ap else None
        shown = [o for e in chat_store.system_entries(ctx.conn, ctx.thread_id, "options_shown") if e.get("shipment") == rid
                 for o in e.get("options", [])]
        holds = [dict(r) for r in ctx.conn.execute(
            "SELECT slot_id, hold_status FROM slot_holds WHERE shipment_id IS ? AND driver_id=? ORDER BY rowid", (rid, ctx.driver_id))]
        contact = _contact(ctx.conn, ref["destination_facility_id"]) if ref else None
        handoff = {
            "reason_code": a.reason_code, "summary": UNTRUSTED + summary, "driver_id": ctx.driver_id, "shipment_id": a.shipment_id,
            "anchored_shipment": rid if anchor_note else None,
            "thread_id": ctx.thread_id, "eta": eta, "priority": ref["priority_code"] if ref else None,
            "load_type": ("temperature-controlled" if ref["temperature_control_required"] else ref["product_category"]) if ref else None,
            "latest_finish": (lf.isoformat() if ref and (lf := _latest_finish(ctx, rid)) else None),
            "current_appointment": appt, "options_shown": shown, "holds_tried": holds, "created_at": db.iso(ctx.now),
            "suggested_next_step": NEXT_STEP[a.reason_code],
            "data_issues": ([] if (contact or not ref) else ["no active facility contact with an email: notify by phone or the ops console"])
                           + ([anchor_note] if anchor_note else [])
                           + ([f"the model filed this as {upgraded_from}; the driver's own words indicate {a.reason_code}, so it was filed as {a.reason_code}"] if upgraded_from else []),
        }
        eid = _upsert_exception(ctx, sh, status="ESCALATED", exc_type="UNKNOWN" if not sh else "DELAY",
                                description=f"[{a.reason_code}] {UNTRUSTED}{summary}")
        if a.reason_code == "SAFETY":
            ctx.conn.execute("UPDATE driver_exceptions SET severity_code='CRITICAL' WHERE exception_id=?", (eid,))
        chat_store.set_thread(ctx.conn, ctx.thread_id, status="ESCALATED")
        chat_store.system_log(ctx.conn, ctx.thread_id, "handoff", {"handoff_id": eid, **handoff}, ctx.now)
        if ref:   # the table requires a shipment: a driver with no active shipment still gets the record, but cannot be emailed
            _queue_message(ctx, rid, appt["appointment_id"] if appt else None, "INTERNAL",
                           contact["email"] if contact else FALLBACK_OPS, f"ESCALATION {a.reason_code} {rid}" + (" (shipment not named by the driver)" if anchor_note else ""),
                           json.dumps({"handoff_id": eid, **handoff}, default=str, sort_keys=True))
    msg = SAFETY_MESSAGE if a.reason_code == "SAFETY" else ("I have passed your case to the operations team with all the details. They will contact "
                                                          "you; you do not need to repeat anything.")
    return {"escalated": True, "handoff_id": eid, "message_for_driver": msg}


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
    Tool("hold_option", "Reserve one of the options you just showed (by its number in the latest list_options result) for a few minutes while the driver decides.", HoldArgs, hold_option),
    Tool("confirm_option", "Only after the driver has clearly said yes (in their message after the hold) to the option held for this shipment: request it. The warehouse still has to confirm.", ShipmentArgs, confirm_option),
    Tool("cancel_hold", "Release the option held for this shipment when the driver does not want it.", ShipmentArgs, cancel_hold),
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
        return {"error": "invalid arguments", "fields": sorted({str(err["loc"][0]) for err in e.errors() if err["loc"]}),
                "problems": [str(err["msg"])[:160] for err in e.errors()][:3]}
    except ToolError as e:
        return {"error": str(e)}
    except Exception as e:  # noqa: BLE001 - a tool bug or database error must not crash the turn or leak internals to the model
        log.error("tool %s failed: %s", name, type(e).__name__)
        return {"error": "temporary problem, please try again"}
