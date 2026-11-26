"""Settings that are policy, not code. Read from the environment with safe defaults; nothing secret lives here (secrets: env now, SSM Parameter Store plan in
docs/class-guidance-nov24.md). Tests set the variables they need with monkeypatch."""
import os

DEFAULT_ACTIVE_TRIP_STATUSES = ("IN_TRANSIT", "WAITING", "IN_DOCK")


def active_trip_statuses() -> tuple[str, ...]:
    """Shipment statuses that count as 'a trip in progress' (the seed has no status literally called IN_PROGRESS). ASSIGNED has not started, so it does not count."""
    raw = os.environ.get("SETUHAUL_ACTIVE_TRIP_STATUSES", "")
    parts = tuple(p.strip().upper() for p in raw.split(",") if p.strip())
    return parts or DEFAULT_ACTIVE_TRIP_STATUSES


DEV_ENVS = ("", "dev", "development", "test", "local")


def env() -> str:
    """SETUHAUL_ENV: 'prod' (or 'production') for the deployed demo. Empty or dev/development/test/local is development. Any OTHER value is refused at start
    (check_startup), so a typo like 'PROD1' can never silently skip the production checks."""
    v = os.environ.get("SETUHAUL_ENV", "").strip().lower()
    return "prod" if v in ("prod", "production") else v


def reconcile_enabled() -> bool:
    """Bad-data reconciliation on every chat turn (class guidance item 6). Default on in development and OFF when SETUHAUL_ENV=prod (the deployed demo runs it from the
    ops screen button, so the state change is a visible step); an explicit SETUHAUL_RECONCILE always wins. The ops endpoint and the script work either way."""
    raw = os.environ.get("SETUHAUL_RECONCILE", "").strip().lower()
    if not raw:
        return env() != "prod"
    return raw not in ("off", "0", "false", "no")


def demo_sms() -> bool:
    """SETUHAUL_DEMO_SMS=on simulates the SMS: POST /auth/request-code returns the login code so the screen can show it as a toast. DEMO ONLY: anyone who knows a
    driver's phone number can then sign in as that driver, so it is OFF unless set explicitly (also in prod). Real channel on AWS: Cognito/SNS sends it."""
    return os.environ.get("SETUHAUL_DEMO_SMS", "").strip().lower() in ("on", "1", "true", "yes")


def check_startup() -> None:
    """Fail LOUDLY at start, never half-work. In prod the supplied data is a snapshot of 4 Aug 2026: without SETUHAUL_DEMO_START every slot is in the past and every
    pending request has lapsed, so the demo would silently do the wrong thing. Raises RuntimeError with the fix in the message."""
    if env() not in DEV_ENVS and env() != "prod":
        raise RuntimeError(f"SETUHAUL_ENV={os.environ.get('SETUHAUL_ENV')!r} is not recognised: use 'prod' for the deployed demo, or leave it empty / dev / test for development.")
    _int_env("SETUHAUL_HOLD_TTL_NORMAL_MIN", 10, 1, 120)    # both are checked, whichever mode is on
    _int_env("SETUHAUL_HOLD_TTL_SPIKE_MIN", 5, 1, 120)
    clarify_limit()
    batch_window_minutes()
    positions_keep(); avg_speed_kmh(); gate_entry_min(); unload_buffer_min(); eta_mismatch_min(); position_fresh_min(); max_speed_jump_kmh(); position_max_age_min()
    _ownership_map()          # a malformed ownership entry or timeout stops the start, not the first booking
    pending_ttl_minutes()
    if env() != "prod":
        return
    if len(os.environ.get("ADMIN_PASSWORD", "")) < 12:
        raise RuntimeError("SETUHAUL_ENV=prod requires ADMIN_PASSWORD (12+ characters, in deploy/.env): it is the default admin login, like AUTH_SECRET. "
                           "ADMIN_USERNAME defaults to 'admin'.")
    from datetime import datetime
    start = os.environ.get("SETUHAUL_DEMO_START", "").strip()
    if not start:
        raise RuntimeError("SETUHAUL_ENV=prod requires SETUHAUL_DEMO_START (for example 2026-08-04T10:15:00+05:30): the supplied data is a snapshot of 4 Aug 2026 and "
                           "without it every slot is in the past. Set it in the deploy config (deploy/demo.env.example) and start again.")
    try:
        if datetime.fromisoformat(start).tzinfo is None:
            raise ValueError("no timezone")
    except ValueError:
        raise RuntimeError(f"SETUHAUL_DEMO_START={start!r} is not an ISO time with a timezone, for example 2026-08-04T10:15:00+05:30") from None


# ---- facility ownership (class guidance item 5) -----------------------------------------------------------------------------------------------
OWNERSHIP = ("OWN", "THIRD_PARTY")


def _ownership_map() -> dict[str, str]:
    """SETUHAUL_FACILITY_OWNERSHIP="FAC-JAI-01=OWN,FAC-GGN-01=THIRD_PARTY". A facility not listed is THIRD_PARTY (the safe default: a confirmation request)."""
    out: dict[str, str] = {}
    for part in os.environ.get("SETUHAUL_FACILITY_OWNERSHIP", "").split(","):
        if not part.strip():
            continue
        fid, _, kind = part.partition("=")
        fid, kind = fid.strip(), kind.strip().upper()
        if not fid or kind not in OWNERSHIP:
            raise RuntimeError(f"SETUHAUL_FACILITY_OWNERSHIP entry {part.strip()!r} is not FACILITY=OWN or FACILITY=THIRD_PARTY")
        out[fid] = kind
    return out


def facility_ownership(facility_id: str) -> str:
    """OWN: a driver's confirmed choice books directly, no confirmation from the warehouse. THIRD_PARTY: a confirmation request with 2 to 3 tentative times and a timeout."""
    return _ownership_map().get(facility_id, "THIRD_PARTY")


def pending_ttl_minutes() -> int:
    """How long a THIRD_PARTY request may wait for the facility's answer (SETUHAUL_PENDING_TTL_MIN, default 30)."""
    raw = os.environ.get("SETUHAUL_PENDING_TTL_MIN", "").strip()
    if not raw:
        return 30
    try:
        v = int(raw)
    except ValueError:
        raise RuntimeError(f"SETUHAUL_PENDING_TTL_MIN={raw!r} is not a whole number of minutes") from None
    if not 1 <= v <= 1440:
        raise RuntimeError("SETUHAUL_PENDING_TTL_MIN must be between 1 and 1440")
    return v


# ---- escalation ladder and option timeouts (class guidance item 4) ---------------------------------------------------------------------------
def _int_env(name: str, default: int, lo: int, hi: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        v = int(raw)
    except ValueError:
        raise RuntimeError(f"{name}={raw!r} is not a whole number") from None
    if not lo <= v <= hi:
        raise RuntimeError(f"{name} must be between {lo} and {hi}")
    return v


def spike_mode() -> bool:
    """SETUHAUL_SPIKE=on during a disruption spike (rain, a closed road): options time out faster so scarce slots return to the pool sooner."""
    return os.environ.get("SETUHAUL_SPIKE", "").strip().lower() in ("on", "1", "true", "yes")


def hold_ttl_minutes() -> int:
    """How long an offered slot is held for a driver: 10 minutes normally, 5 in a spike (SETUHAUL_HOLD_TTL_NORMAL_MIN / SETUHAUL_HOLD_TTL_SPIKE_MIN)."""
    return _int_env("SETUHAUL_HOLD_TTL_SPIKE_MIN", 5, 1, 120) if spike_mode() else _int_env("SETUHAUL_HOLD_TTL_NORMAL_MIN", 10, 1, 120)


def clarify_limit() -> int:
    """Clarifying follow-ups allowed before the case goes to a human (class guidance: at most 2)."""
    return _int_env("SETUHAUL_CLARIFY_LIMIT", 2, 1, 5)


def batch_window_minutes() -> int:
    """Requests contend only inside this window (SETUHAUL_BATCH_WINDOW_MIN, default 5 minutes; class guidance item 7)."""
    return _int_env("SETUHAUL_BATCH_WINDOW_MIN", 5, 1, 120)


# ---- fleet map and position-based ETA (class guidance item 8, supplied data has no GPS) -------------------------------------------------------------
def _float_env(name: str, default: float, lo: float, hi: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        v = float(raw)
    except ValueError:
        raise RuntimeError(f"{name}={raw!r} is not a number") from None
    if not lo <= v <= hi:
        raise RuntimeError(f"{name} must be between {lo} and {hi}")
    return v


def positions_keep() -> int:
    """How many of the latest points are kept per driver (pruned on every write)."""
    return _int_env("SETUHAUL_POSITIONS_KEEP", 20, 2, 500)


def avg_speed_kmh() -> float:
    return _float_env("SETUHAUL_AVG_SPEED_KMH", 40.0, 5.0, 120.0)


def gate_entry_min() -> int:
    return _int_env("SETUHAUL_GATE_ENTRY_MIN", 15, 0, 120)


def unload_buffer_min() -> int:
    """Loading or unloading buffer added to the position ETA (default: 45 minutes; the shipment's own expected unload time wins when it has one)."""
    return _int_env("SETUHAUL_UNLOAD_BUFFER_MIN", 45, 0, 480)


def eta_mismatch_min() -> int:
    """The gap between the position-based ETA and the declared ETA that makes a driver a mismatch (default 20 minutes)."""
    return _int_env("SETUHAUL_ETA_MISMATCH_MIN", 20, 1, 600)


def position_fresh_min() -> int:
    """A position older than this is stale: it can no longer correct an ETA (confidence LOW)."""
    return _int_env("SETUHAUL_POSITION_FRESH_MIN", 10, 1, 240)


def max_speed_jump_kmh() -> float:
    """A driver-shared point that implies a speed above this since their previous point is rejected as a jump (default 120 km/h)."""
    return _float_env("SETUHAUL_MAX_JUMP_KMH", 120.0, 20.0, 400.0)


def position_max_age_min() -> int:
    """A driver-shared point older than this (by its own timestamp) is rejected as stale."""
    return _int_env("SETUHAUL_POSITION_MAX_AGE_MIN", 5, 1, 120)


def simulate_positions() -> bool:
    """The ops map fills in SIMULATED positions on demand (default on: the supplied data has no GPS). Real shared positions always win while they are fresh."""
    return os.environ.get("SETUHAUL_SIMULATE_POSITIONS", "on").strip().lower() not in ("off", "0", "false", "no")
