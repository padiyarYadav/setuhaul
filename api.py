"""HTTP surface. Identity comes ONLY from a verified Authorization token; every endpoint states which ROLE it accepts.

  public:     GET /health, POST /auth/login (driver: phone + time-limited code), POST /auth/staff-login (warehouse, ops or admin: username + password; admin passes every role check)
  driver:     POST /chat
  warehouse:  GET /warehouse/requests (also ops), POST /warehouse/requests/{id}/confirm, POST /warehouse/requests/{id}/reject
  ops:        GET /ops/handoffs, GET /ops/handoffs/{id}, POST /ops/handoffs/{id}/resolve

DEMO-GRADE auth (shared secrets, an HMAC-derived one-time code with no delivery channel, in-memory rate limits): on AWS this is replaced by Cognito and
API Gateway; the role checks and the logic behind them stay. A driver token can never reach a warehouse or ops endpoint (403) and vice versa.
The database is created from the committed seed on first start. /health reveals nothing sensitive. The API docs are off. The wall clock is read here only."""
import functools
import hmac
import logging
import os
import re
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import auth
import chat_store
import clock
import cms
import config
import console
import db
import ratelimit
import fleet
import ladder
import reconcile
import redact
import service
import trips
import ui_state
from llm import LLM, NotConfigured, UnavailableLLM

log = logging.getLogger("setuhaul.api")
VERSION = "0.3.0"
ID_RE = r"^[A-Za-z0-9_-]{1,60}$"

position_limiter = ratelimit.Limiter(limit=6, window_s=60)                    # shared positions per driver per minute
chat_limiter = ratelimit.Limiter(limit=10, window_s=60)                       # messages per driver per minute (protects the model budget too)
# Driver login failures are counted on THREE keys so that nobody can lock a victim out: (phone, address) 5 failures, phone alone 20 (a distributed guess),
# address alone 30. Operator login has its own counter, so locking the drivers' side never locks the operators out (and vice versa). Behind a proxy
# or load balancer every caller shares one address (request.client.host): configure the real client address (uvicorn --forwarded-allow-ips) first.
login_failures = ratelimit.FailureLimiter(max_failures=5, window_s=900, lockout_s=900)     # per (phone, address)
phone_failures = ratelimit.FailureLimiter(max_failures=20, window_s=900, lockout_s=900)    # per phone, from anywhere
ip_failures = ratelimit.FailureLimiter(max_failures=30, window_s=900, lockout_s=900)       # per address (many phones)
operator_failures = ratelimit.FailureLimiter(max_failures=5, window_s=900, lockout_s=900)  # operator login, per address
staff_user_failures = ratelimit.FailureLimiter(max_failures=20, window_s=900, lockout_s=900)  # staff login, per username from anywhere (a stranger cannot lock the real user out with 5 guesses)
code_limiter = ratelimit.Limiter(limit=5, window_s=60)                        # simulated-SMS code requests per address per minute
code_phone_limiter = ratelimit.Limiter(limit=5, window_s=60)                  # ... and per phone per minute


def reset_limits() -> None:
    for lim in (position_limiter, chat_limiter, code_limiter, code_phone_limiter, login_failures, phone_failures, ip_failures, operator_failures, staff_user_failures):
        lim.reset()


@asynccontextmanager
async def lifespan(app: FastAPI):
    secrets_in_use = {k: os.environ.get(k, "") for k in ("AUTH_SECRET", "WAREHOUSE_SECRET", "OPS_SECRET", "ADMIN_PASSWORD")}
    set_ones = [v for v in secrets_in_use.values() if v]
    if len(set_ones) != len(set(set_ones)):   # equal secrets would be privilege escalation by configuration
        raise RuntimeError("AUTH_SECRET, WAREHOUSE_SECRET, OPS_SECRET and ADMIN_PASSWORD must all be different")
    config.check_startup()   # SETUHAUL_ENV=prod without SETUHAUL_DEMO_START stops the start with a clear message
    db.ensure_db()
    if os.environ.get("SETUHAUL_DEMO_START"):
        logging.getLogger("setuhaul.api").warning("DEMO CLOCK is on (SETUHAUL_DEMO_START): expected for the snapshot demo; the supplied data is dated 4 Aug 2026")
    yield


app = FastAPI(title="SetuHaul exception service", version=VERSION, lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


# ---- the small web UI (plain files in ui/, no build step) -------------------------------------------------------------------------
UI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")
UI_CSP = ("default-src 'none'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
          "connect-src 'self'; img-src 'self' data: https://tile.openstreetmap.org; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


@app.get("/app", include_in_schema=False)
def ui_page():
    return FileResponse(os.path.join(UI_DIR, "index.html"), headers={"Content-Security-Policy": UI_CSP, "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


class _RevalidatingStatic(StaticFiles):
    """Static UI files are always revalidated (ETag): after a rebuild a browser never keeps serving an old stylesheet or script. Cheap: an unchanged file answers 304."""
    def file_response(self, *args, **kwargs):
        r = super().file_response(*args, **kwargs)
        r.headers["Cache-Control"] = "no-cache"
        return r


if os.path.isdir(os.path.join(UI_DIR, "static")):
    app.mount("/app/static", _RevalidatingStatic(directory=os.path.join(UI_DIR, "static"), html=False), name="ui")   # only ui/static is public


@functools.lru_cache(maxsize=1)
def _openrouter(api_key: str, model: str) -> LLM:
    from llm_openrouter import OpenRouterLLM   # imported lazily: the tests and a model-less start do not need httpx
    return OpenRouterLLM(api_key, model, nba_model=os.environ.get("OPENROUTER_NBA_MODEL") or None)   # the next-best-action step: the cheapest model


def get_llm() -> LLM:
    """OpenRouter for development when OPENROUTER_API_KEY and OPENROUTER_MODEL are set (one shared client, so the token budget
    is process-wide). Amazon Bedrock (final deployment) gets its own adapter behind the same interface. Tests override this."""
    key, model = os.environ.get("OPENROUTER_API_KEY", ""), os.environ.get("OPENROUTER_MODEL", "")
    if not key or not model:
        return UnavailableLLM()   # no model: the code-routed paths (status, safety, penalty, a yes/no to a held slot, an option pick) still answer; the rest becomes a hand-off
    return _openrouter(key, model)


# ---- authentication ------------------------------------------------------------------------------------------------------------
NO_TRIP = "You have no trip in progress. Ask your carrier to start your trip."


def _secret() -> str:
    secret = os.environ.get("AUTH_SECRET", "")
    if len(secret) < 16:   # unset or too short to sign safely: fail closed with 503, never a 500 after a valid credential
        raise HTTPException(status_code=503, detail="authentication is not configured")
    return secret


def _principal(authorization: str | None) -> auth.Principal:
    deny = HTTPException(status_code=401, detail="unauthorized")
    secret = _secret()
    if not authorization or not authorization.startswith("Bearer "):
        raise deny
    p = auth.verify_principal(authorization[7:].strip(), secret, int(time.time()))
    if p is None:
        raise deny
    return p


def current_session(authorization: str | None = Header(default=None)) -> auth.Principal:
    """The verified DRIVER principal (driver id + login session id) for an ACTIVE driver who has a trip in progress; 401 otherwise (a role token is 403,
    and so is a driver whose trips are all ASSIGNED, COMPLETED or CANCELLED: the auth gate)."""
    p = _principal(authorization)
    if p.role != "driver":
        raise HTTPException(status_code=403, detail="forbidden")
    conn = db.connect()
    try:
        row = conn.execute("SELECT driver_status FROM drivers WHERE driver_id=?", (p.subject,)).fetchone()
        if row is None or row["driver_status"] != "ACTIVE":
            raise HTTPException(status_code=401, detail="unauthorized")
        if not trips.has_trip_in_progress(conn, p.subject):
            raise HTTPException(status_code=403, detail=NO_TRIP)
    finally:
        conn.close()
    return p


def current_driver(p: auth.Principal = Depends(current_session)) -> str:
    return p.subject


def require(*roles: str):
    """Dependency: the caller must hold one of `roles` (warehouse, ops). A driver token or a missing/invalid token never gets in."""
    def dep(authorization: str | None = Header(default=None)) -> auth.Principal:
        p = _principal(authorization)
        if p.role not in roles and p.role != "admin":   # admin sits above warehouse and ops; a driver can never be admin
            raise HTTPException(status_code=403, detail="forbidden")
        return p
    return dep


def _client_key(request: Request) -> str:
    return f"ip:{request.client.host if request.client else 'unknown'}"


def _phone_key(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    return digits[-10:]


class LoginIn(BaseModel):
    phone: str = Field(min_length=7, max_length=20)
    code: str = Field(min_length=6, max_length=6)


class OperatorLoginIn(BaseModel):
    role: str = Field(min_length=3, max_length=12)
    secret: str = Field(min_length=1, max_length=200)


class RequestCodeIn(BaseModel):
    phone: str = Field(min_length=7, max_length=20)


@app.post("/auth/request-code")
def request_code(body: RequestCodeIn, request: Request):
    """DEMO ONLY (SETUHAUL_DEMO_SMS=on, else 404): stands in for the SMS. Returns the current login code so the screen can show it as a toast, exactly where "Send code"
    was pressed. A phone that matches no active driver gets a random decoy code of the same shape (it fails at /auth/login), so this cannot be used to find out which
    numbers are drivers. The code is never logged. Rate limited per address and per phone; the login lockouts still apply to guesses."""
    if not config.demo_sms():
        raise HTTPException(status_code=404, detail="not available")
    digits, ip = _phone_key(body.phone), _client_key(request)
    if not (code_limiter.allow(f"ip:{ip}") and code_phone_limiter.allow(f"phone:{digits}")):
        raise HTTPException(status_code=429, detail="too many requests, try again in a minute")
    conn = db.connect()
    try:
        rows = conn.execute("SELECT driver_id, driver_status FROM drivers WHERE substr(replace(replace(replace(replace(phone,'+',''),' ',''),'-',''),'(',''), -10) = ? LIMIT 2",
                            (digits,)).fetchall()
    finally:
        conn.close()
    row = rows[0] if len(rows) == 1 else None
    if row and row["driver_status"] == "ACTIVE":
        code = auth.otp_code(row["driver_id"], _secret(), int(time.time()))
    else:
        code = f"{secrets.randbelow(10**6):06d}"
    return {"sent": True, "demo_code": code, "valid_minutes": 5}


@app.post("/auth/login")
def login(body: LoginIn, request: Request):
    """Driver login: the phone number on file plus the current time-limited code (valid about 5 to 10 minutes, reusable inside that time). One generic 401 for
    every failure. Lockouts (429, 15 minutes): 5 failures from one address on one phone, 20 on one phone from anywhere, 30 from one address. A stranger therefore
    cannot lock a driver out from another address with five guesses. DEMO: the code comes from `scripts/issue_token.py --otp DRVxxx`, there is no SMS channel."""
    secret = _secret()
    digits, ip = _phone_key(body.phone), _client_key(request)
    pair, phone = f"pair:{digits}|{ip}", f"phone:{digits}"
    if login_failures.locked(pair) or phone_failures.locked(phone) or ip_failures.locked(ip):
        raise HTTPException(status_code=429, detail="too many attempts, try again later")
    conn = db.connect()
    try:
        rows = conn.execute("SELECT driver_id, driver_status FROM drivers WHERE substr(replace(replace(replace(replace(phone,'+',''),' ',''),'-',''),'(',''), -10) = ? LIMIT 2",
                            (digits,)).fetchall()
    finally:
        conn.close()
    row = rows[0] if len(rows) == 1 else None            # an ambiguous number (two drivers share the last ten digits) matches nobody
    driver_id = row["driver_id"] if row and row["driver_status"] == "ACTIVE" else "NONE"
    good = auth.verify_otp(driver_id, body.code, secret, int(time.time())) and driver_id != "NONE"   # always run the check: same work for unknown phones
    if not good:
        login_failures.fail(pair)
        phone_failures.fail(phone)
        ip_failures.fail(ip)
        raise HTTPException(status_code=401, detail="invalid credentials")
    login_failures.succeed(pair)
    phone_failures.succeed(phone)                        # NOT the address counter: one valid login must not buy unlimited guesses against other phones
    conn = db.connect()
    try:
        has_trip = trips.has_trip_in_progress(conn, driver_id)
    finally:
        conn.close()
    if not has_trip:                                     # the auth gate: credentials were right, but there is nothing for this assistant to do without a trip under way
        raise HTTPException(status_code=403, detail=NO_TRIP)
    sid = secrets.token_hex(6)                           # a new conversation key at every login: one conversation per (session, trip)
    return {"token": auth.issue_token(driver_id, secret, int(time.time()), 8 * 3600, session_id=sid), "expires_in": 8 * 3600, "role": "driver"}


class StaffLoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)


@app.post("/auth/staff-login")
def staff_login(body: StaffLoginIn, request: Request):
    """Warehouse, ops or admin login: username and password. Accounts come from STAFF_ACCOUNTS (server environment only, salted scrypt hashes, see
    scripts/make_staff_user.py); no accounts configured means nobody can log in. One generic 401; lockouts: 5 failures per address, 20 per username."""
    secret = _secret()
    ip, user = _client_key(request), f"user:{body.username}"
    if operator_failures.locked(ip) or staff_user_failures.locked(user):
        raise HTTPException(status_code=429, detail="too many attempts, try again later")
    conn = db.connect()
    try:
        table_accounts = cms.staff_accounts(conn)   # users made on the Data screen (active only)
        disabled = cms.staff_disabled(conn)
    finally:
        conn.close()
    admin_ok = auth.check_bootstrap_admin(body.username, body.password, (os.environ.get("ADMIN_USERNAME") or "admin"), os.environ.get("ADMIN_PASSWORD", ""))
    # order: default admin (environment), then the staff table, then the optional STAFF_ACCOUNTS entries; a disabled table user never falls through to a same-named env entry
    role = "admin" if admin_ok else auth.check_staff({**{u: v for u, v in auth.parse_accounts(os.environ.get("STAFF_ACCOUNTS", "")).items() if u not in disabled}, **table_accounts}, body.username, body.password)
    if not role:
        operator_failures.fail(ip)
        staff_user_failures.fail(user)
        raise HTTPException(status_code=401, detail="invalid credentials")
    operator_failures.succeed(ip)
    staff_user_failures.succeed(user)
    if body.username in table_accounts:
        conn = db.connect()
        try:
            cms.staff_seen(conn, body.username)
        finally:
            conn.close()
    return {"token": auth.issue_role_token(role, body.username, secret, int(time.time())), "expires_in": 8 * 3600, "role": role, "username": body.username}


@app.post("/auth/operator-login")
def operator_login(body: OperatorLoginIn, request: Request):
    """Warehouse or operations login with a shared secret from the environment (WAREHOUSE_SECRET / OPS_SECRET, 16+ characters; an unset
    role cannot log in). DEMO-GRADE: replaced by Cognito groups on AWS. Same lockout as the driver login."""
    secret = _secret()
    ip = _client_key(request)
    if operator_failures.locked(ip):
        raise HTTPException(status_code=429, detail="too many attempts, try again later")
    expected = os.environ.get({"warehouse": "WAREHOUSE_SECRET", "ops": "OPS_SECRET"}.get(body.role, "NO_SUCH_SECRET"), "")
    good = len(expected) >= 16 and body.role in auth.ROLES and hmac.compare_digest(body.secret.encode(), expected.encode())
    if not good:
        operator_failures.fail(ip)
        raise HTTPException(status_code=401, detail="invalid credentials")
    operator_failures.succeed(ip)
    return {"token": auth.issue_role_token(body.role, f"{body.role}-1", secret, int(time.time())), "expires_in": 8 * 3600, "role": body.role}


# ---- public ----------------------------------------------------------------------------------------------------------------------
class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    external_message_id: str | None = Field(default=None, max_length=100)


@app.get("/health")
def health():
    """200 only when the database answers and has the expected schema; 503 otherwise (so probes fail the deploy)."""
    try:
        conn = db.connect()
        try:
            shipments = conn.execute("SELECT count(*) FROM shipments").fetchone()[0]
            holds = conn.execute("SELECT count(*) FROM sqlite_master WHERE name='slot_holds'").fetchone()[0]
        finally:
            conn.close()
        ok = shipments > 0 and holds == 1
    except (FileNotFoundError, sqlite3.Error):
        ok = False
    return JSONResponse({"status": "ok" if ok else "degraded", "version": VERSION, "database": "ok" if ok else "unavailable"},
                        status_code=200 if ok else 503)


# ---- driver ----------------------------------------------------------------------------------------------------------------------
class PositionIn(BaseModel):
    model_config = {"extra": "forbid"}
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)
    recorded_at: datetime | None = None            # ISO time with a timezone; empty = now


@app.post("/driver/position")
def driver_position(body: PositionIn, p: auth.Principal = Depends(current_session)):
    """A driver shares where they are (optional). Identity from the token only. Refused: stale or future timestamps, a jump faster than the speed limit (default 120 km/h) from the previous point,
    out-of-range or non-finite numbers; at most 6 per minute. Only the latest points are kept. Positions are never written to logs or traces beyond a 2-decimal rounding."""
    if not position_limiter.allow(p.subject):
        raise HTTPException(status_code=429, detail="too many position updates, please wait a moment")
    now = clock.now()
    at = body.recorded_at or now
    conn = db.connect()
    try:
        try:
            fleet.submit_shared(conn, p.subject, body.lat, body.lon, at, now)
        except fleet.Rejected as e:
            raise HTTPException(status_code=422, detail=f"position refused: {e.code}")
    finally:
        conn.close()
    log.info("position accepted lat~%s lon~%s", fleet.log_round(body.lat), fleet.log_round(body.lon))
    return {"ok": True}


@app.get("/driver/state")
def driver_state(p: auth.Principal = Depends(current_session)):
    """What the driver screen polls (every 2 s; it also carries the unread notices): the live hold, the request waiting for the warehouse, or the confirmed slot. Read from the database for the token's driver only;
    no model, no side effects, nothing is marked read."""
    return {"hold": _conn_call(ui_state.hold_state, p.subject, clock.now()),
            "notices": _conn_call(lambda c: chat_store.screen_notices(c, p.subject))}


class AckIn(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=20)


@app.post("/driver/notices/ack")
def driver_notices_ack(body: AckIn, p: auth.Principal = Depends(current_session)):
    """The screen has drawn these notices: mark them read (only the token's own driver's notices can be marked)."""
    if p.role != "driver":
        raise HTTPException(status_code=403, detail="drivers only")
    return {"acked": _conn_call(lambda c: chat_store.ack_notices(c, p.subject, body.ids))}


@app.post("/chat")
def chat(body: ChatIn, p: auth.Principal = Depends(current_session), llm: LLM = Depends(get_llm)):
    driver_id = p.subject
    if not chat_limiter.allow(driver_id):
        raise HTTPException(status_code=429, detail="too many messages, please wait a moment")
    conn = db.connect()
    try:
        return service.handle_chat(conn, llm, driver_id, body.message, clock.now(), body.external_message_id, session_id=p.session)
    finally:
        conn.close()


# ---- warehouse (and read-only for ops) -------------------------------------------------------------------------------------------
class ConfirmIn(BaseModel):
    ref: str | None = Field(default=None, max_length=60)


class RejectIn(BaseModel):
    reason: str = Field(default="", max_length=200)


def _conn_call(fn, *args):
    conn = db.connect()
    try:
        return redact.mask_phones_obj(fn(conn, *args))   # warehouse and ops screens never receive a full phone number: last 4 digits only
    finally:
        conn.close()


@app.get("/warehouse/requests")
def warehouse_requests(_: auth.Principal = Depends(require("warehouse", "ops"))):
    return {"requests": _conn_call(console.list_requests, clock.now())}


@app.post("/warehouse/requests/{appointment_id}/confirm")
def warehouse_confirm(body: ConfirmIn, appointment_id: str = Path(pattern=ID_RE), _: auth.Principal = Depends(require("warehouse"))):
    return _conn_call(console.confirm_request, appointment_id, clock.now(), body.ref)


@app.post("/warehouse/requests/{appointment_id}/reject")
def warehouse_reject(body: RejectIn, appointment_id: str = Path(pattern=ID_RE), _: auth.Principal = Depends(require("warehouse"))):
    return _conn_call(console.reject_request, appointment_id, clock.now(), body.reason)


# ---- operations ------------------------------------------------------------------------------------------------------------------
class EmailReplyIn(BaseModel):
    model_config = {"extra": "forbid"}                       # a typo like {"choise": 2} is a 422, never a silent decline
    choice: int | None = Field(ge=1, le=3)                   # REQUIRED: 1 to 3 = the tentative time accepted; an explicit null = declined


@app.post("/warehouse/requests/{appointment_id}/reply")
def warehouse_email_reply(body: EmailReplyIn, appointment_id: str = Path(pattern=ID_RE), _: auth.Principal = Depends(require("warehouse"))):
    """The (dummy) email reply of a THIRD_PARTY facility: accept tentative time 1 to 3, or decline with null. Not event-driven: someone posts it."""
    return _conn_call(console.email_reply, appointment_id, body.choice, clock.now())


# ---- admin data screen (CMS): admin role only (ops and warehouse get 403) ----------------------------------------------------------
class CellEditIn(BaseModel):
    column: str = Field(min_length=1, max_length=40, pattern=r"^[a-z_]+$")
    old: str | None = Field(default=None, max_length=200)    # the value the admin saw: the edit is refused (409) if the row changed since
    new: str | None = Field(default=None, max_length=200)


@app.get("/admin/overview")
def admin_overview(_: auth.Principal = Depends(require("admin"))):
    conn = db.connect()
    try:
        return cms.overview(conn)
    finally:
        conn.close()


@app.get("/admin/tables/{table}")
def admin_table(table: str = Path(pattern=r"^[a-z_]{1,40}$"), q: str = "", page: int = 1, _: auth.Principal = Depends(require("admin"))):
    conn = db.connect()
    try:
        out = cms.browse(conn, table, q, min(max(page, 1), 10_000))
    finally:
        conn.close()
    if out is None:
        raise HTTPException(status_code=404, detail="no such table")
    return out


@app.patch("/admin/tables/{table}/rows/{key}")
def admin_edit(body: CellEditIn, table: str = Path(pattern=r"^[a-z_]{1,40}$"), key: str = Path(pattern=ID_RE), p: auth.Principal = Depends(require("admin"))):
    conn = db.connect()
    try:
        return cms.edit(conn, table, key, body.column, body.old, body.new, p.subject)
    except cms.EditRefused as e:
        return JSONResponse(status_code=e.status, content={"ok": False, "detail": e.detail, "current": e.current})
    finally:
        conn.close()


class StaffCreateIn(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    role: str = Field(min_length=1, max_length=12)
    password: str = Field(min_length=1, max_length=200)


class StaffUpdateIn(BaseModel):
    active: bool | None = None
    password: str | None = Field(default=None, max_length=200)


def _staff_call(fn, *args):
    conn = db.connect()
    try:
        fn(conn, *args)
        return {"ok": True}
    except cms.EditRefused as e:
        return JSONResponse(status_code=e.status, content={"ok": False, "detail": e.detail})
    finally:
        conn.close()


@app.get("/admin/staff")
def admin_staff(_: auth.Principal = Depends(require("admin"))):
    conn = db.connect()
    try:
        return {"users": cms.staff_list(conn), "default_admin": os.environ.get("ADMIN_USERNAME") or "admin"}
    finally:
        conn.close()


@app.post("/admin/staff")
def admin_staff_create(body: StaffCreateIn, p: auth.Principal = Depends(require("admin"))):
    return _staff_call(cms.staff_create, body.username, body.role, body.password, p.subject, os.environ.get("ADMIN_USERNAME") or "admin")


@app.patch("/admin/staff/{username}")
def admin_staff_update(body: StaffUpdateIn, username: str = Path(pattern=ID_RE), p: auth.Principal = Depends(require("admin"))):
    return _staff_call(cms.staff_update, username, p.subject, body.active, body.password)


@app.get("/admin/audit")
def admin_audit(_: auth.Principal = Depends(require("admin"))):
    return {"entries": cms.recent_audit()}


class ResolveIn(BaseModel):
    note: str = Field(min_length=1, max_length=300)


@app.get("/ops/fleet")
def ops_fleet(_: auth.Principal = Depends(require("ops"))):
    """The fleet map data (ops only): drivers with a trip in progress, masked phones, positions (SIMULATED unless a driver shared one), both ETAs, confidence and the mismatch flag.
    Opening it fills in simulated points when they are older than 30 seconds of the demo clock. Plain code, no model, nothing here chooses a slot."""
    def run(conn):
        if config.simulate_positions():
            fleet.ensure_simulated(conn, clock.now())
        return fleet.snapshot(conn, clock.now())
    return _conn_call(run)


@app.post("/ops/reconcile")
def ops_reconcile(_: auth.Principal = Depends(require("ops"))):
    """Run the bad-data sweep now (manual trigger, ops only): release lapsed pending requests, reject unusable ones, flag confirmed appointments that cannot work and
    propose replacements for warehouse approval. Idempotent. Returns what it did."""
    return {"actions": _conn_call(reconcile.run_all, clock.now())}


@app.post("/ops/ladder")
def ops_ladder(_: auth.Principal = Depends(require("ops"))):
    """Run the option-timeout ladder now (manual trigger, ops only): nudge once, message again, then a ticket and a queued email. Idempotent. Returns what it did."""
    return {"actions": _conn_call(ladder.run, clock.now())}


@app.get("/ops/handoffs")
def ops_handoffs(_: auth.Principal = Depends(require("ops"))):
    return {"handoffs": _conn_call(console.list_handoffs)}


@app.get("/ops/handoffs/{exception_id}")
def ops_handoff(exception_id: str = Path(pattern=ID_RE), _: auth.Principal = Depends(require("ops"))):
    d = _conn_call(console.handoff_detail, exception_id)
    if d is None:
        raise HTTPException(status_code=404, detail="not found")
    return d


@app.post("/ops/handoffs/{exception_id}/resolve")
def ops_resolve(body: ResolveIn, exception_id: str = Path(pattern=ID_RE), p: auth.Principal = Depends(require("ops"))):
    r = _conn_call(console.resolve_handoff, exception_id, clock.now(), body.note, p.subject)
    if not r["ok"] and r.get("reason") == "NOT_FOUND":
        raise HTTPException(status_code=404, detail="not found")
    return r


@app.exception_handler(NotConfigured)
def _not_configured(request, exc):
    return JSONResponse({"detail": "the assistant is not available right now"}, status_code=503)
