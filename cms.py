"""Admin data screen (CMS): see every table and view, and make a SHORT list of safe edits. Rules it keeps:
- Pre-written SQL only: every statement is built here from fixed lists at import (never from a request); a table or column that is not on the list is a 404/403.
  The tripwire in tests/test_sql_policy.py reviews the four execute calls below by name.
- Read-only for everything that decides capacity (appointments, slots, holds, check-ins, rules, docks, shipments, ETAs): those change only through the atomic hold/confirm code.
- Edits are only contact-style fields, compare-and-swap (the caller sends the value it saw; a changed row is refused with 409), and every edit is appended to an audit file.
Admin role only (api.py). Zero model calls."""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

CAP = 2000          # rows read per table for browsing and search (the demo tables hold under 150; the cap keeps a huge table from loading whole)
PAGE = 25

# (name, kind, primary key column). Views have no key and are read-only.
TABLES: tuple[tuple[str, str, str | None], ...] = (
    ("appointments", "table", "appointment_id"), ("appointment_slots", "table", "slot_id"), ("slot_holds", "table", "hold_id"),
    ("shipments", "table", "shipment_id"), ("eta_updates", "table", "eta_update_id"), ("facility_checkins", "table", "checkin_id"),
    ("driver_exceptions", "table", "exception_id"), ("chat_threads", "table", "thread_id"), ("chat_messages", "table", "chat_message_id"),
    ("operational_messages", "table", "operational_message_id"), ("driver_positions", "table", "position_id"),
    ("drivers", "table", "driver_id"), ("carriers", "table", "carrier_id"), ("vehicles", "table", "vehicle_id"), ("vehicle_types", "table", "vehicle_type_code"),
    ("facilities", "table", "facility_id"), ("docks", "table", "dock_id"), ("dock_status_events", "table", "dock_event_id"),
    ("facility_rules", "table", "rule_id"), ("facility_contacts", "table", "contact_id"),
    ("v_slot_availability", "view", None), ("v_inbound_operational_state", "view", None), ("v_latest_eta", "view", None), ("v_current_facility_queue", "view", None),
)
BY_NAME = {n: (k, pk) for n, k, pk in TABLES}

_PHONE = re.compile(r"^\+?[0-9][0-9 \-]{6,18}$")
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,120}$")
_TEXT = re.compile(r"^[^\x00-\x1f]{1,80}$")
_FLAG = re.compile(r"^[01]$")
# the ONLY editable columns: table -> {column: validator}
EDITABLE: dict[str, dict[str, re.Pattern]] = {
    "drivers": {"driver_name": _TEXT, "phone": _PHONE, "home_base_city": _TEXT},
    "carriers": {"carrier_name": _TEXT, "contact_email": _EMAIL, "contact_phone": _PHONE},
    "facility_contacts": {"contact_name": _TEXT, "email": _EMAIL, "phone": _PHONE, "active_flag": _FLAG},
}
MASKED = {"phone", "email", "contact_email", "contact_phone"}   # shown in full on screen to the admin, but only masked in the audit file

_COUNT = {n: f"SELECT COUNT(*) FROM {n}" for n, _, _ in TABLES}
_ROWS = {n: f"SELECT * FROM {n} ORDER BY 1 LIMIT {CAP}" for n, _, _ in TABLES}
_GET = {n: f"SELECT * FROM {n} WHERE {pk}=?" for n, _, pk in TABLES if pk}
_UPD = {(n, c): f"UPDATE {n} SET {c}=? WHERE {BY_NAME[n][1]}=? AND {c} IS ?" for n, cols in EDITABLE.items() for c in cols}

BREAKDOWNS = {                      # label -> constant query returning (key, n)
    "Appointments by status": "SELECT appointment_status, COUNT(*) FROM appointments GROUP BY 1 ORDER BY 2 DESC",
    "Shipments by status": "SELECT current_status, COUNT(*) FROM shipments GROUP BY 1 ORDER BY 2 DESC",
    "Slots by status": "SELECT slot_status, COUNT(*) FROM appointment_slots GROUP BY 1 ORDER BY 2 DESC",
    "Holds by status": "SELECT hold_status, COUNT(*) FROM slot_holds GROUP BY 1 ORDER BY 2 DESC",
    "Hand-offs by status": "SELECT exception_status, COUNT(*) FROM driver_exceptions GROUP BY 1 ORDER BY 2 DESC",
}
_B_SQL = {k: v for k, v in BREAKDOWNS.items()}


def overview(conn) -> dict:
    tables = [{"name": n, "kind": k, "rows": conn.execute(_COUNT[n]).fetchone()[0], "editable": sorted(EDITABLE.get(n, {}))} for n, k, _ in TABLES]
    out = {}
    for label in BREAKDOWNS:
        out[label] = [{"key": r[0], "n": r[1]} for r in conn.execute(_B_SQL[label]).fetchall()]
    return {"tables": tables, "breakdowns": out}


def browse(conn, table: str, q: str = "", page: int = 1) -> dict | None:
    if table not in BY_NAME:
        return None
    cur = conn.execute(_ROWS[table])
    cols = [d[0] for d in cur.description]
    rows = [list(r) for r in cur.fetchall()]
    needle = q.strip().lower()[:60]
    if needle:
        rows = [r for r in rows if any(needle in str(v).lower() for v in r)]
    total = len(rows)
    page = max(1, page)
    kind, pk = BY_NAME[table]
    return {"table": table, "kind": kind, "key": pk, "columns": cols, "editable": sorted(EDITABLE.get(table, {})), "total": total, "capped": total >= CAP and not needle,
            "page": page, "pages": max(1, -(-total // PAGE)), "rows": rows[(page - 1) * PAGE: page * PAGE]}


class EditRefused(Exception):
    def __init__(self, status: int, detail: str, current=None):
        super().__init__(detail)
        self.status, self.detail, self.current = status, detail, current


def edit(conn, table: str, key: str, column: str, old, new, who: str) -> dict:
    if table not in BY_NAME or BY_NAME[table][1] is None:
        raise EditRefused(404, "no such table")
    if column not in EDITABLE.get(table, {}):
        raise EditRefused(403, "this column is read-only here")
    new = "" if new is None else str(new)
    if not EDITABLE[table][column].fullmatch(new):
        raise EditRefused(422, "that value is not valid for this field")
    row = conn.execute(_GET[table], (key,)).fetchone()
    if row is None:
        raise EditRefused(404, "no such row")
    current = row[column]
    if (None if current is None else str(current)) != (None if old is None else str(old)):
        raise EditRefused(409, "this row changed since you opened it: reload and try again", current)
    stored = int(new) if column == "active_flag" else new
    cur = conn.execute(_UPD[(table, column)], (stored, key, current))
    conn.commit()
    if cur.rowcount != 1:
        raise EditRefused(409, "this row changed since you opened it: reload and try again")
    _audit({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "who": who, "table": table, "key": key, "column": column,
            "old": _mask(column, current), "new": _mask(column, new)})
    return {"ok": True, "value": stored}


def _mask(column: str, v):
    s = "" if v is None else str(v)
    return ("***" + s[-4:]) if column in MASKED and len(s) > 4 else s


def audit_path() -> Path:
    return Path(os.environ.get("DB_PATH", "setuhaul_work.db")).parent / "admin_audit.jsonl"


def _audit(entry: dict) -> None:
    with open(audit_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def recent_audit(n: int = 30) -> list[dict]:
    p = audit_path()
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines()[-n:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out[::-1]


# ---- staff users (created on the Data screen; replaces editing STAFF_ACCOUNTS by hand) ---------------------------------------------------------------
# The password hash never leaves the database: the generic table browser does not list staff_users, and these functions never select the hash except at login.
_USER = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
MIN_PASSWORD = 12


def staff_list(conn) -> list[dict]:
    rows = conn.execute("SELECT username, role, active, created_by, created_at, last_login_at FROM staff_users ORDER BY username").fetchall()
    return [dict(r) for r in rows]


def staff_create(conn, username: str, role: str, password: str, who: str, reserved: str) -> None:
    import auth
    if not _USER.fullmatch(username) or role not in auth.ROLES:
        raise EditRefused(422, "username: letters, digits, - and _ (up to 40); role: warehouse, ops or admin")
    if len(password) < MIN_PASSWORD:
        raise EditRefused(422, f"password must be at least {MIN_PASSWORD} characters")
    if username == reserved:
        raise EditRefused(409, "that username is the default admin; choose another")
    salt, digest = auth.hash_password(password)
    try:
        conn.execute("INSERT INTO staff_users (username, role, password_salt, password_hash, active, created_by, created_at) VALUES (?,?,?,?,1,?,?)",
                     (username, role, salt, digest, who, datetime.now(timezone.utc).isoformat(timespec="seconds")))
        conn.commit()
    except Exception as e:                      # sqlite3.IntegrityError: the username exists
        if "UNIQUE" in str(e) or "PRIMARY" in str(e):
            raise EditRefused(409, "that username already exists") from None
        raise
    _audit({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "who": who, "table": "staff_users", "key": username, "column": "created", "old": "", "new": role})


def staff_update(conn, username: str, who: str, active: bool | None, password: str | None) -> None:
    import auth
    if not _USER.fullmatch(username):
        raise EditRefused(404, "no such user")
    if active is None and password is None:
        raise EditRefused(422, "nothing to change")
    if active is False and username == who:
        raise EditRefused(409, "you cannot disable your own account")
    if password is not None and len(password) < MIN_PASSWORD:
        raise EditRefused(422, f"password must be at least {MIN_PASSWORD} characters")
    if conn.execute("SELECT 1 FROM staff_users WHERE username=?", (username,)).fetchone() is None:
        raise EditRefused(404, "no such user")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if active is not None:
        conn.execute("UPDATE staff_users SET active=? WHERE username=?", (1 if active else 0, username))
        _audit({"at": now, "who": who, "table": "staff_users", "key": username, "column": "active", "old": "", "new": "1" if active else "0"})
    if password is not None:
        salt, digest = auth.hash_password(password)
        conn.execute("UPDATE staff_users SET password_salt=?, password_hash=? WHERE username=?", (salt, digest, username))
        _audit({"at": now, "who": who, "table": "staff_users", "key": username, "column": "password", "old": "", "new": "reset"})
    conn.commit()


def staff_accounts(conn) -> dict:
    """{username: (role, salt, hash)} for ACTIVE users, in the shape auth.check_staff takes."""
    rows = conn.execute("SELECT username, role, password_salt, password_hash FROM staff_users WHERE active=1").fetchall()
    return {r["username"]: (r["role"], r["password_salt"], r["password_hash"]) for r in rows}


def staff_disabled(conn) -> set:
    """Usernames of DISABLED table users: they must not fall through to a same-named STAFF_ACCOUNTS entry."""
    return {r[0] for r in conn.execute("SELECT username FROM staff_users WHERE active=0").fetchall()}


def staff_seen(conn, username: str) -> None:
    conn.execute("UPDATE staff_users SET last_login_at=? WHERE username=?", (datetime.now(timezone.utc).isoformat(timespec="seconds"), username))
    conn.commit()
