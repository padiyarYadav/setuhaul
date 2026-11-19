"""Shared fixtures for capacity/integrity tests. Zero paid API calls; `now` is always passed in."""
from datetime import datetime

import pytest

import db

NOW = datetime.fromisoformat("2026-08-04T10:15:00+05:30")  # ASSUMPTION: snapshot time is not stored in the DB


def at(hhmm: str, base=NOW) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return base.replace(hour=h, minute=m, second=0, microsecond=0)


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
