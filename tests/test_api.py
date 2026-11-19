"""Deployable skeleton: /health and first-start database creation. Zero paid API calls."""
import os
import threading

import pytest
from fastapi.testclient import TestClient

import db


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "fresh" / "vol.db"))   # a fresh, empty volume
    import api
    with TestClient(api.app) as c:   # runs lifespan: the DB is built from the seed on first start
        yield c


def test_health_ok_on_a_fresh_volume(client):
    r = client.get("/health")
    assert r.status_code == 200
    import api
    assert r.json() == {"status": "ok", "version": api.VERSION, "database": "ok"}


def test_health_exposes_exactly_status_version_database(client):
    assert set(client.get("/health").json()) == {"status", "version", "database"}


def test_api_docs_are_not_public(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_health_is_503_when_the_database_disappears_or_is_wrong(client, tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "nope.db"))            # missing file
    r = client.get("/health")
    assert r.status_code == 503 and r.json()["status"] == "degraded" and "nope" not in r.text
    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")                                              # exists but has no schema
    monkeypatch.setenv("DB_PATH", str(empty))
    assert client.get("/health").status_code == 503


def test_ensure_db_never_overwrites_an_existing_database(tmp_path):
    path = tmp_path / "x.db"
    db.ensure_db(path)
    c = db.connect(path)
    c.execute("UPDATE shipments SET load_weight_kg=1 WHERE shipment_id='SHP1001'")
    c.close()
    db.ensure_db(path)                     # restart on an existing volume
    c = db.connect(path)
    assert c.execute("SELECT load_weight_kg FROM shipments WHERE shipment_id='SHP1001'").fetchone()[0] == 1
    assert c.execute("SELECT count(*) FROM sqlite_master WHERE name='slot_holds'").fetchone()[0] == 1
    c.close()


def test_many_processes_starting_at_once_leave_one_intact_database(tmp_path):
    path = tmp_path / "vol" / "x.db"
    barrier, errs = threading.Barrier(8, timeout=10), []

    def start():
        try:
            barrier.wait()
            db.ensure_db(path)
        except BaseException as e:  # noqa: BLE001
            errs.append(repr(e))

    ts = [threading.Thread(target=start) for _ in range(8)]
    [t.start() for t in ts]
    [t.join(timeout=60) for t in ts]
    assert not errs, errs
    c = db.connect(path)
    assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert c.execute("SELECT count(*) FROM shipments").fetchone()[0] == 21
    c.close()
    assert [f for f in os.listdir(path.parent) if f.endswith(".tmp")] == []   # no temp files left behind


def test_a_killed_build_leaves_no_half_database_and_the_next_start_recovers(tmp_path):
    path = tmp_path / "x.db"
    stale = tmp_path / f".x.db.{os.getpid()}.{threading.get_ident()}.tmp"
    stale.write_bytes(b"half written")        # what a SIGKILL during a build leaves behind (never the target itself)
    assert not path.exists()
    db.ensure_db(path)
    c = db.connect(path)
    assert c.execute("SELECT count(*) FROM shipments").fetchone()[0] == 21
    c.close()
    assert not stale.exists()
