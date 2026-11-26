"""Settings that are policy, not code. Read from the environment with safe defaults; nothing secret lives here (secrets: env now, SSM Parameter Store plan in
docs/class-guidance-nov24.md). Tests set the variables they need with monkeypatch."""
import os

DEFAULT_ACTIVE_TRIP_STATUSES = ("IN_TRANSIT", "WAITING", "IN_DOCK")


def active_trip_statuses() -> tuple[str, ...]:
    """Shipment statuses that count as 'a trip in progress' (the seed has no status literally called IN_PROGRESS). ASSIGNED has not started, so it does not count."""
    raw = os.environ.get("SETUHAUL_ACTIVE_TRIP_STATUSES", "")
    parts = tuple(p.strip().upper() for p in raw.split(",") if p.strip())
    return parts or DEFAULT_ACTIVE_TRIP_STATUSES


def reconcile_enabled() -> bool:
    """Bad-data reconciliation on every chat turn (class guidance item 6). Default on; set SETUHAUL_RECONCILE=off to stop it (the ops endpoint and the script still work)."""
    return os.environ.get("SETUHAUL_RECONCILE", "on").strip().lower() not in ("off", "0", "false", "no")
