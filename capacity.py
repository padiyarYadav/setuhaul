"""Atomic hold / confirm / expire for dock slots. NO LLM here; identity is passed in by the API layer from the session token.

Flow (decision 6):  show option (NOT reserved) -> hold_slot (HELD, ~5 min, one driver) -> confirm_hold (appointment
PENDING_CONFIRMATION, waits for the warehouse, ~30 min) -> warehouse_confirm (CONFIRMED) | expire_pending / reject (CANCELLED).
Every write runs inside one BEGIN IMMEDIATE transaction, which serialises writers, and re-runs scheduler.check_feasibility
inside that transaction (check then insert is race-free); the partial unique indexes are the last line of defence.
`now` is always passed in. Ownership is checked on every call and a foreign or unknown id looks identical (NOT_FOUND).

Rescheduling never loses the driver's current appointment early: while the new appointment is pending it is stored with
is_current=0 and `replaced_appointment_id` pointing at the old one; the swap happens in warehouse_confirm, in one transaction.
ASSUMPTIONS: hold TTL 5 min, pending-confirmation TTL 30 min (the supplied DB has no expiry column).
"""
from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

import config
import db
import scheduler as sc

def hold_ttl() -> timedelta:
    """How long an offered slot is held: 10 minutes, 5 in a spike (config)."""
    return timedelta(minutes=config.hold_ttl_minutes())
PENDING_TTL = timedelta(minutes=30)   # the DEFAULT only; the live value is pending_ttl() (SETUHAUL_PENDING_TTL_MIN)


def pending_ttl() -> timedelta:
    return timedelta(minutes=config.pending_ttl_minutes())

# result reasons from this module (feasibility reasons from scheduler.py are passed through unchanged)
NOT_FOUND = "NOT_FOUND"
HOLD_EXPIRED = "HOLD_EXPIRED"
IDEMPOTENCY_KEY_REUSED = "IDEMPOTENCY_KEY_REUSED"
PENDING_EXPIRED = "PENDING_EXPIRED"
NOT_PENDING = "NOT_PENDING"
IN_PROGRESS_BLOCK = "ALREADY_IN_DOCK"
SLOT_PASSED = "SLOT_PASSED"
CONCURRENT_REQUEST = "CONCURRENT_REQUEST"
NO_ALTERNATIVES_REASONS = (NOT_FOUND, IDEMPOTENCY_KEY_REUSED, NOT_PENDING, IN_PROGRESS_BLOCK)


@dataclass(frozen=True)
class Result:
    ok: bool
    status: str = ""                  # HELD | CONFIRMED_PENDING | CONFIRMED | RELEASED | REJECTED
    reason: str | None = None
    detail: str = ""
    replayed: bool = False            # True when an idempotent replay returned the original outcome
    hold_id: str | None = None
    appointment_id: str | None = None
    slot_ids: tuple[str, ...] = ()
    expires_at: datetime | None = None
    alternatives: tuple[sc.Option, ...] = ()   # fresh, re-checked options when a request fails


class _Rollback(Exception):
    """Abort the transaction and return `result`."""
    def __init__(self, result: Result):
        self.result = result


def _iso(dt: datetime) -> str:
    return dt.astimezone(sc.IST).isoformat(timespec="seconds")


def _fail(reason: str, detail: str = "", **kw) -> Result:
    return Result(False, "REJECTED", reason, detail, **kw)


def _with_alternatives(conn, driver_id, shipment_id, now, res: Result, latest_finish=None, eta=None) -> Result:
    """Fresh options for the driver after a failure (read-only, after the transaction), under the driver's own ETA."""
    if res.ok or res.reason in NO_ALTERNATIVES_REASONS or not shipment_id:
        return res
    try:
        opts = sc.list_options(conn, shipment_id, now, eta=eta, latest_finish=latest_finish, limit=3).options
    except ValueError:
        return res
    return replace(res, alternatives=tuple(opts))


def _owned_shipment(conn, driver_id: str, shipment_id: str):
    sh = conn.execute("SELECT shipment_id, driver_id FROM shipments WHERE shipment_id=?", (shipment_id,)).fetchone()
    return sh if sh is not None and sh["driver_id"] == driver_id else None


def _expire_holds(conn, now: datetime) -> int:
    cur = conn.execute("UPDATE slot_holds SET hold_status='EXPIRED', updated_at=? WHERE hold_status='HELD' AND hold_expires_at<=?",
                       (_iso(now), _iso(now)))
    return cur.rowcount


def expire_holds(conn: sqlite3.Connection, now: datetime) -> int:
    """Flip expired HELD rows to EXPIRED (frees their slots). Safe to run any time; hold_slot also runs it first."""
    now = sc._aware(now, "now")
    with db.immediate(conn):
        return _expire_holds(conn, now)


ACTIVE = sc.ACTIVE_APPOINTMENT
DONE_STATUSES = ("CONFIRMED", "IN_PROGRESS", "COMPLETED")


def _run(conn: sqlite3.Connection, fn) -> Result:
    """One BEGIN IMMEDIATE transaction: commits when `fn` returns, rolls back on _Rollback or any error."""
    try:
        with db.immediate(conn):
            return fn()
    except _Rollback as r:
        return r.result


def _unique_violation(e: sqlite3.IntegrityError, **kw) -> _Rollback:
    """Map the partial unique indexes to a lost race; re-raise anything else (foreign key, CHECK, NOT NULL, the
    idempotency key, a primary key): those are bugs, not contention. Called from inside an `except` block."""
    msg = str(e)
    if "UNIQUE constraint failed" in msg:
        if "slot_holds.slot_id" in msg or "appointments.slot_id" in msg:
            return _Rollback(_fail(sc.SLOT_TAKEN, f"slot is no longer available ({msg})", **kw))
        if "slot_holds.shipment_id" in msg or "appointments.shipment_id" in msg:
            return _Rollback(_fail(CONCURRENT_REQUEST, f"another request for this shipment won the race ({msg})", **kw))
    raise


def _current_appointment(conn, shipment_id: str):
    return conn.execute(
        f"SELECT appointment_id, appointment_status FROM appointments WHERE shipment_id=? AND is_current=1 "
        f"AND appointment_status IN ({sc.ACTIVE_IN})", (shipment_id, *ACTIVE)).fetchone()


def _confirmed_hold_result(conn, h) -> Result:
    """Replay of a hold that became an appointment: report that appointment's REAL status, never a stale 'pending'."""
    a = conn.execute("SELECT appointment_status, cancellation_reason FROM appointments WHERE appointment_id=?",
                     (h["appointment_id"],)).fetchone()
    st = a["appointment_status"] if a else None
    common = dict(replayed=True, hold_id=h["hold_id"], appointment_id=h["appointment_id"], slot_ids=(h["slot_id"],))
    if st == "PENDING_CONFIRMATION":
        return Result(True, "CONFIRMED_PENDING", **common)
    if st in DONE_STATUSES:
        return Result(True, "CONFIRMED", **common)
    reason = (a["cancellation_reason"] if a else None) or (f"APPOINTMENT_{st}" if st else "APPOINTMENT_MISSING")
    return _fail(reason, f"appointment is {st}", **common)


def hold_slot(conn: sqlite3.Connection, driver_id: str, shipment_id: str, slot_id: str, now: datetime,
              idempotency_key: str, *, eta: datetime | None = None, latest_finish: datetime | None = None) -> Result:
    """Reserve a slot for hold_ttl() (10 minutes, 5 in a spike). The same (driver, key) replays the original result; a new hold replaces this
    shipment's previous live hold. Losing a race returns the reason plus fresh alternatives."""
    now, eta, latest_finish = sc._aware(now, "now"), sc._aware(eta, "eta"), sc._aware(latest_finish, "latest_finish")
    sc._need_rows(conn)

    def txn() -> Result:
        _expire_holds(conn, now)
        if _owned_shipment(conn, driver_id, shipment_id) is None:
            return _fail(NOT_FOUND, "unknown shipment")
        prior = conn.execute("SELECT * FROM slot_holds WHERE driver_id=? AND idempotency_key=?",
                             (driver_id, idempotency_key)).fetchone()
        if prior is not None:
            if prior["shipment_id"] != shipment_id or prior["slot_id"] != slot_id:
                return _fail(IDEMPOTENCY_KEY_REUSED, "this key was used for a different request")
            if prior["hold_status"] == "HELD":
                return Result(True, "HELD", replayed=True, hold_id=prior["hold_id"], slot_ids=(prior["slot_id"],),
                              expires_at=sc._dt(prior["hold_expires_at"]))
            if prior["hold_status"] == "CONFIRMED":
                return _confirmed_hold_result(conn, prior)
            return _fail(HOLD_EXPIRED, f"hold {prior['hold_id']} is {prior['hold_status']}; ask for options again",
                         replayed=True, hold_id=prior["hold_id"])
        cur = _current_appointment(conn, shipment_id)
        if cur is not None and cur["appointment_status"] == "IN_PROGRESS":
            return _fail(IN_PROGRESS_BLOCK, "the truck is already unloading; ask the warehouse")
        f = sc.check_feasibility(conn, shipment_id, slot_id, now, eta=eta, latest_finish=latest_finish)
        if not f.ok:
            return _fail(f.reason, f.detail)
        conn.execute("UPDATE slot_holds SET hold_status='RELEASED', updated_at=? WHERE shipment_id=? AND hold_status='HELD'",
                     (_iso(now), shipment_id))
        hold_id, expires = f"HLD-{uuid.uuid4().hex[:12]}", now + hold_ttl()
        try:
            conn.execute(
                "INSERT INTO slot_holds(hold_id,slot_id,shipment_id,driver_id,hold_status,idempotency_key,created_at,"
                "hold_expires_at,updated_at) VALUES (?,?,?,?,'HELD',?,?,?,?)",
                (hold_id, slot_id, shipment_id, driver_id, idempotency_key, _iso(now), _iso(expires), _iso(now)))
        except sqlite3.IntegrityError as e:  # roll the release back too
            raise _unique_violation(e)
        return Result(True, "HELD", hold_id=hold_id, slot_ids=f.slot_ids, expires_at=expires, detail=f.detail)

    res = _run(conn, txn)
    return _with_alternatives(conn, driver_id, shipment_id, now, res, latest_finish, eta)


def confirm_hold(conn: sqlite3.Connection, driver_id: str, hold_id: str, now: datetime, *,
                 eta: datetime | None = None, latest_finish: datetime | None = None) -> Result:
    """Driver says yes: re-check capacity NOW, then create the appointment as PENDING_CONFIRMATION (waiting for the
    warehouse). Fails if the hold expired or the option changed (the hold is then released and alternatives returned).
    Pass the same `eta` / `latest_finish` the driver gave to hold_slot (the agent layer keeps them in the conversation).
    The truck's arrival is judged as of the moment the hold was granted, so the clock moving does not make a valid hold
    TOO_EARLY. Confirming the same hold twice returns the appointment's real current status (replay)."""
    now, eta, latest_finish = sc._aware(now, "now"), sc._aware(eta, "eta"), sc._aware(latest_finish, "latest_finish")
    sc._need_rows(conn)
    ctx: dict = {}

    def txn() -> Result:
        _expire_holds(conn, now)
        h = conn.execute("SELECT * FROM slot_holds WHERE hold_id=?", (hold_id,)).fetchone()
        if h is None or h["driver_id"] != driver_id:
            return _fail(NOT_FOUND, "unknown hold")
        ctx["shipment"] = h["shipment_id"]
        if h["hold_status"] == "CONFIRMED":
            return _confirmed_hold_result(conn, h)
        if h["hold_status"] != "HELD":
            return _fail(HOLD_EXPIRED, f"hold is {h['hold_status']}", hold_id=hold_id)
        f = sc.check_feasibility(conn, h["shipment_id"], h["slot_id"], now, eta=eta, latest_finish=latest_finish,
                                 timing_now=sc._dt(h["created_at"]))
        if not f.ok:  # the option changed between showing it and confirming it: release and tell the driver
            conn.execute("UPDATE slot_holds SET hold_status='RELEASED', updated_at=? WHERE hold_id=?", (_iso(now), hold_id))
            return _fail(f.reason, f"option changed: {f.detail}", hold_id=hold_id)
        cur = _current_appointment(conn, h["shipment_id"])
        if cur is not None and cur["appointment_status"] == "IN_PROGRESS":
            return _fail(IN_PROGRESS_BLOCK, "the truck is already unloading; ask the warehouse", hold_id=hold_id)
        # one pending replacement per shipment: a newer confirmed choice supersedes an older one still waiting
        conn.execute("UPDATE appointments SET appointment_status='CANCELLED', cancelled_at=?, cancellation_reason='SUPERSEDED', "
                     "updated_at=? WHERE shipment_id=? AND appointment_status='PENDING_CONFIRMATION' AND is_current=0 "
                     "AND appointment_id IN (SELECT appointment_id FROM slot_holds WHERE appointment_id IS NOT NULL)",
                     (_iso(now), _iso(now), h["shipment_id"]))
        appt_id = f"APT-{hold_id}"
        fac = conn.execute("SELECT facility_id FROM appointment_slots WHERE slot_id=?", (h["slot_id"],)).fetchone()[0]
        if config.facility_ownership(fac) == "OWN":
            # our own facility: the driver's confirmed choice books DIRECTLY (no warehouse confirmation). Same one-swap as warehouse_confirm: the old appointment gives way
            # in the same transaction, so the shipment always has exactly one current appointment.
            try:
                if cur:
                    conn.execute(f"UPDATE appointments SET is_current=0, updated_at=? WHERE appointment_id=? AND appointment_status NOT IN ({sc.ACTIVE_IN})", (_iso(now), cur["appointment_id"], *ACTIVE))   # a finished row that is still 'current' must not block
                    conn.execute("UPDATE appointments SET appointment_status='CANCELLED', is_current=0, cancelled_at=?, cancellation_reason='RESCHEDULED', updated_at=? "
                                 "WHERE appointment_id=? AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED')", (_iso(now), _iso(now), cur["appointment_id"]))
                conn.execute(
                    "INSERT INTO appointments(appointment_id,shipment_id,slot_id,appointment_status,booking_source,is_current,booked_at,confirmed_at,"
                    "warehouse_confirmation_ref,replaced_appointment_id,updated_at) VALUES (?,?,?,'CONFIRMED','DRIVER_CHAT',1,?,?,'OWN-DIRECT',?,?)",
                    (appt_id, h["shipment_id"], h["slot_id"], _iso(now), _iso(now), cur["appointment_id"] if cur else None, _iso(now)))
                conn.execute("UPDATE slot_holds SET hold_status='CONFIRMED', appointment_id=?, updated_at=? WHERE hold_id=?", (appt_id, _iso(now), hold_id))
            except sqlite3.IntegrityError as e:
                raise _unique_violation(e, hold_id=hold_id)
            return Result(True, "CONFIRMED", hold_id=hold_id, appointment_id=appt_id, slot_ids=f.slot_ids, detail="booked directly: our own facility")
        try:
            conn.execute(
                "INSERT INTO appointments(appointment_id,shipment_id,slot_id,appointment_status,booking_source,is_current,"
                "booked_at,replaced_appointment_id,updated_at) VALUES (?,?,?,'PENDING_CONFIRMATION','DRIVER_CHAT',?,?,?,?)",
                (appt_id, h["shipment_id"], h["slot_id"], 0 if cur else 1, _iso(now),
                 cur["appointment_id"] if cur else None, _iso(now)))
            conn.execute("UPDATE slot_holds SET hold_status='CONFIRMED', appointment_id=?, updated_at=? WHERE hold_id=?",
                         (appt_id, _iso(now), hold_id))
        except sqlite3.IntegrityError as e:
            raise _unique_violation(e, hold_id=hold_id)
        return Result(True, "CONFIRMED_PENDING", hold_id=hold_id, appointment_id=appt_id, slot_ids=f.slot_ids,
                      expires_at=now + pending_ttl(), detail="waiting for the warehouse to confirm")

    res = _run(conn, txn)  # run first: ctx["shipment"] is filled inside the transaction
    return _with_alternatives(conn, driver_id, ctx.get("shipment"), now, res, latest_finish, eta)


def release_hold(conn: sqlite3.Connection, driver_id: str, hold_id: str, now: datetime) -> Result:
    """Driver walks away from an option. Idempotent; a confirmed hold cannot be released here."""
    now = sc._aware(now, "now")
    sc._need_rows(conn)

    def txn() -> Result:
        h = conn.execute("SELECT * FROM slot_holds WHERE hold_id=?", (hold_id,)).fetchone()
        if h is None or h["driver_id"] != driver_id:
            return _fail(NOT_FOUND, "unknown hold")
        if h["hold_status"] == "CONFIRMED":
            return _fail(NOT_PENDING, "this hold is already an appointment", hold_id=hold_id)
        if h["hold_status"] == "HELD":
            conn.execute("UPDATE slot_holds SET hold_status='RELEASED', updated_at=? WHERE hold_id=?", (_iso(now), hold_id))
        return Result(True, "RELEASED", hold_id=hold_id)

    return _run(conn, txn)


def warehouse_confirm(conn: sqlite3.Connection, appointment_id: str, now: datetime, ref: str | None = None, *, alt_slot_id: str | None = None) -> Result:
    """Warehouse confirms a pending appointment: re-check capacity (excluding itself) but NOT the truck's arrival clock
    (the warehouse is making the call), then swap the old appointment for the new one in the same transaction, leaving
    exactly one current appointment. Fails if the pending window expired.
    SECURITY: this takes no identity. The API layer MUST expose it only to warehouse/ops roles, never to a driver token."""
    now = sc._aware(now, "now")
    sc._need_rows(conn)

    def txn() -> Result:
        a = conn.execute("SELECT * FROM appointments WHERE appointment_id=?", (appointment_id,)).fetchone()
        if a is None:
            return _fail(NOT_FOUND, "unknown appointment")
        if a["appointment_status"] == "CONFIRMED":
            return Result(True, "CONFIRMED", replayed=True, appointment_id=appointment_id, slot_ids=(a["slot_id"],))
        if a["appointment_status"] != "PENDING_CONFIRMATION":
            return _fail(NOT_PENDING, f"appointment is {a['appointment_status']}", appointment_id=appointment_id)
        if sc._dt(a["booked_at"]) + pending_ttl() <= now:
            conn.execute("UPDATE appointments SET appointment_status='CANCELLED', is_current=0, cancelled_at=?, "
                         "cancellation_reason='PENDING_EXPIRED', updated_at=? WHERE appointment_id=?",
                         (_iso(now), _iso(now), appointment_id))
            return _fail(PENDING_EXPIRED, "the warehouse did not confirm in time", appointment_id=appointment_id)
        # the time being confirmed: the original, or (a third-party facility's reply) one of the OTHER tentative times. Every check below is about THAT slot.
        alt = bool(alt_slot_id) and alt_slot_id != a["slot_id"]
        target = alt_slot_id if alt else a["slot_id"]
        slot_end = sc._dt(conn.execute("SELECT slot_end_ts FROM appointment_slots WHERE slot_id=?", (target,)).fetchone()[0])
        if slot_end <= now:  # the arrival clock is skipped for the warehouse, but a slot that is already over cannot be confirmed
            if alt:   # a stale alternative changes nothing: the request stays as it is (the original time can still be accepted)
                return _fail(SLOT_PASSED, "that tentative time is already over", appointment_id=appointment_id)
            conn.execute("UPDATE appointments SET appointment_status='REJECTED', is_current=0, cancelled_at=?, "
                         "cancellation_reason=?, updated_at=? WHERE appointment_id=?", (_iso(now), SLOT_PASSED, _iso(now), appointment_id))
            return _fail(SLOT_PASSED, "the slot is already over", appointment_id=appointment_id)
        old = a["replaced_appointment_id"]
        o = conn.execute("SELECT appointment_status FROM appointments WHERE appointment_id=?", (old,)).fetchone() if old else None
        if o is not None and o["appointment_status"] == "IN_PROGRESS":
            conn.execute("UPDATE appointments SET appointment_status='REJECTED', is_current=0, cancelled_at=?, "
                         "cancellation_reason=?, updated_at=? WHERE appointment_id=?",
                         (_iso(now), IN_PROGRESS_BLOCK, _iso(now), appointment_id))
            return _fail(IN_PROGRESS_BLOCK, "the truck is already unloading", appointment_id=appointment_id)
        f = sc.check_feasibility(conn, a["shipment_id"], target, now, ignore_appointment_id=appointment_id, check_arrival=False)
        if not f.ok:
            if alt:   # a tentative time that stopped working: refuse, change nothing
                return _fail(f.reason, f"that tentative time no longer works: {f.detail}", appointment_id=appointment_id)
            conn.execute("UPDATE appointments SET appointment_status='REJECTED', is_current=0, cancelled_at=?, "
                         "cancellation_reason=?, updated_at=? WHERE appointment_id=?",
                         (_iso(now), f.reason, _iso(now), appointment_id))
            return _fail(f.reason, f.detail, appointment_id=appointment_id)
        try:
            if old:  # an old row that already finished (COMPLETED, NO_SHOW...) but is still current must not block the promotion
                conn.execute(f"UPDATE appointments SET is_current=0, updated_at=? WHERE appointment_id=? "
                             f"AND appointment_status NOT IN ({sc.ACTIVE_IN})", (_iso(now), old, *ACTIVE))
            if old:  # free the shipment's current-appointment index first, then promote the new one
                conn.execute("UPDATE appointments SET appointment_status='CANCELLED', is_current=0, cancelled_at=?, "
                             "cancellation_reason='RESCHEDULED', updated_at=? WHERE appointment_id=? "
                             "AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED')", (_iso(now), _iso(now), old))
            conn.execute("UPDATE appointments SET slot_id=?, appointment_status='CONFIRMED', is_current=1, confirmed_at=?, "
                         "warehouse_confirmation_ref=?, updated_at=? WHERE appointment_id=?",
                         (target, _iso(now), ref, _iso(now), appointment_id))   # the slot moves in the SAME statement that confirms: nothing is ever half changed
        except sqlite3.IntegrityError as e:
            raise _unique_violation(e, appointment_id=appointment_id)
        return Result(True, "CONFIRMED", appointment_id=appointment_id, slot_ids=f.slot_ids)

    return _run(conn, txn)


def warehouse_reject(conn: sqlite3.Connection, appointment_id: str, now: datetime, reason: str = "") -> Result:
    """Warehouse says no to a pending request. The shipment's existing appointment (if any) is untouched and the slot is freed.
    Idempotent. SECURITY: takes no identity; the API layer MUST expose it to the warehouse role only."""
    now = sc._aware(now, "now")
    sc._need_rows(conn)
    note = " ".join(reason.split())[:80]

    def txn() -> Result:
        a = conn.execute("SELECT * FROM appointments WHERE appointment_id=?", (appointment_id,)).fetchone()
        if a is None:
            return _fail(NOT_FOUND, "unknown appointment")
        if a["appointment_status"] == "REJECTED":
            return Result(True, "REJECTED", replayed=True, appointment_id=appointment_id)
        if a["appointment_status"] != "PENDING_CONFIRMATION":
            return _fail(NOT_PENDING, f"appointment is {a['appointment_status']}", appointment_id=appointment_id)
        conn.execute("UPDATE appointments SET appointment_status='REJECTED', is_current=0, cancelled_at=?, cancellation_reason=?, updated_at=? "
                     "WHERE appointment_id=?", (_iso(now), f"WAREHOUSE_REJECTED: {note}".strip(), _iso(now), appointment_id))
        return Result(True, "REJECTED", appointment_id=appointment_id, slot_ids=(a["slot_id"],))

    return _run(conn, txn)


def expire_pending(conn: sqlite3.Connection, now: datetime, include_seeded: bool = False) -> list[tuple[str, str]]:
    """Cancel pending requests the warehouse never confirmed within PENDING_TTL. The shipment's old appointment
    (if any) is untouched. Returns (appointment_id, shipment_id) pairs so the driver can be told the option disappeared.
    By default only appointments created through a hold (linked from slot_holds) are touched. With include_seeded=True (the runtime sweep, class guidance item 6a)
    the supplied pending rows that lapsed (APT1013A) are released too, by the same 30-minute rule: a lapsed request that still occupies a slot is bad data.
    The work copy changes; the supplied database file never does."""
    now = sc._aware(now, "now")
    sc._need_rows(conn)
    out: list[tuple[str, str]] = []

    def txn() -> Result:
        rows = conn.execute("SELECT appointment_id, shipment_id, booked_at FROM appointments WHERE appointment_status='PENDING_CONFIRMATION' AND booked_at IS NOT NULL "
                            + ("" if include_seeded else "AND appointment_id IN (SELECT appointment_id FROM slot_holds WHERE appointment_id IS NOT NULL)")).fetchall()
        for r in rows:
            if sc._dt(r["booked_at"]) + pending_ttl() <= now:
                conn.execute("UPDATE appointments SET appointment_status='CANCELLED', is_current=0, cancelled_at=?, "
                             "cancellation_reason='PENDING_EXPIRED', updated_at=? WHERE appointment_id=?",
                             (_iso(now), _iso(now), r["appointment_id"]))
                out.append((r["appointment_id"], r["shipment_id"]))
        return Result(True, "EXPIRED")

    _run(conn, txn)
    return out


def system_reject_pending(conn: sqlite3.Connection, appointment_id: str, now: datetime, reason_code: str, detail: str = "") -> Result:
    """The SYSTEM (not the warehouse) rejects a pending request that can never work on its dock (overweight, wrong dock type, blocked or broken): the status is
    REJECTED with a reason code, the slot is freed, the shipment's existing appointment (if any) is untouched. Idempotent. Takes no identity: internal use by reconcile.py."""
    now = sc._aware(now, "now")
    sc._need_rows(conn)
    note = " ".join(detail.split())[:100]

    def txn() -> Result:
        a = conn.execute("SELECT * FROM appointments WHERE appointment_id=?", (appointment_id,)).fetchone()
        if a is None:
            return _fail(NOT_FOUND, "unknown appointment")
        if a["appointment_status"] == "REJECTED":
            return Result(True, "REJECTED", replayed=True, appointment_id=appointment_id)
        if a["appointment_status"] != "PENDING_CONFIRMATION":
            return _fail(NOT_PENDING, f"appointment is {a['appointment_status']}", appointment_id=appointment_id)
        conn.execute("UPDATE appointments SET appointment_status='REJECTED', is_current=0, cancelled_at=?, cancellation_reason=?, updated_at=? WHERE appointment_id=?",
                     (_iso(now), f"SYSTEM_REJECTED_{reason_code}: {note}".strip(), _iso(now), appointment_id))
        return Result(True, "REJECTED", appointment_id=appointment_id, slot_ids=(a["slot_id"],))

    return _run(conn, txn)
