"""Shared fixtures for capacity/integrity tests. Zero paid API calls; `now` is always passed in."""
import socket
from datetime import datetime

import pytest

import db

NOW = datetime.fromisoformat("2026-08-04T10:15:00+05:30")  # ASSUMPTION: snapshot time is not stored in the DB


def at(hhmm: str, base=NOW) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return base.replace(hour=h, minute=m, second=0, microsecond=0)


@pytest.fixture(autouse=True)
def _tests_never_use_real_credentials_or_the_network(monkeypatch):
    """Importing db loads the developer's .env, which may hold REAL keys. Tests must never use them and never touch the network:
    strip every credential from the environment and refuse all outbound socket connections (mock transports and the in-process
    ASGI test client do not open sockets). A test that needs a key sets a fake one itself."""
    for var in ("OPENROUTER_API_KEY", "OPENROUTER_MODEL", "LANGSMITH_API_KEY", "LANGSMITH_TRACING", "LANGSMITH_PROJECT",
                "LLM_MAX_TOTAL_TOKENS", "AUTH_SECRET", "ADMIN_PASSWORD", "ADMIN_USERNAME", "STAFF_ACCOUNTS", "SETUHAUL_DEMO_START", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY",
                "AWS_SESSION_TOKEN", "AWS_PROFILE"):
        monkeypatch.setenv(var, "")   # set EMPTY, not deleted: load_dotenv never overrides an existing variable, so a lazy first import of db cannot re-inject a real key

    monkeypatch.setenv("SETUHAUL_RECONCILE", "off")   # bad-data reconciliation (class guidance item 6) is tested explicitly; the older tests assert on an untouched seed

    def refuse(self, *args, **kwargs):
        raise RuntimeError("network access is disabled in tests (a test tried to open a real connection)")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)                        # no DNS lookups either
    try:
        import api
        api._openrouter.cache_clear()
        api.reset_limits()
    except Exception:  # noqa: BLE001 - api may not import in a minimal environment
        pass
    yield


@pytest.fixture()
def db_path(tmp_path):
    path = tmp_path / "t.db"
    db.build_from_seed(path)
    c = db.connect(path)
    db.apply_migrations(c)
    c.close()
    return path


@pytest.fixture()
def conn(db_path):
    c = db.connect(db_path)
    yield c
    c.close()


def driver_of(c, shipment_id):
    return c.execute("SELECT driver_id FROM shipments WHERE shipment_id=?", (shipment_id,)).fetchone()[0]


def free_slot(c, dock="DOCK-JAI-D2", after="2026-08-04T14:00"):
    """First OPEN slot on a dock after `after` with no active appointment."""
    r = c.execute(
        "SELECT slot_id FROM appointment_slots s WHERE dock_id=? AND slot_status='OPEN' AND slot_start_ts>=? AND NOT EXISTS "
        "(SELECT 1 FROM appointments a WHERE a.slot_id=s.slot_id AND a.appointment_status IN "
        "('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')) ORDER BY slot_start_ts LIMIT 1", (dock, after)).fetchone()
    return r[0]


@pytest.fixture(autouse=True)
def _positions_are_simulated_only_when_a_test_asks(monkeypatch):
    monkeypatch.setenv("SETUHAUL_SIMULATE_POSITIONS", "off")
