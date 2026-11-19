"""DB layer tests: zero paid API calls, a fresh DB is built from the committed seed SQL in tmp_path."""
import itertools
import sqlite3
import threading
from datetime import datetime

import pytest

import db

_ids = itertools.count()
T0 = "2026-08-04T10:00:00+05:30"
T1 = "2026-08-04T10:05:00+05:30"


@pytest.fixture()
def conn(tmp_path):
    path = tmp_path / "t.db"
    db.build_from_seed(path)
    c = db.connect(path)
    db.apply_migrations(c)
    yield c
    c.close()


def free_slots(c, n):
    rows = c.execute(
        """SELECT slot_id FROM appointment_slots s WHERE slot_status='OPEN' AND NOT EXISTS
           (SELECT 1 FROM appointments a WHERE a.slot_id=s.slot_id
            AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS'))
           ORDER BY slot_id LIMIT ?""", (n,)).fetchall()
    return [r["slot_id"] for r in rows]


def shipments(c, n):
    rows = c.execute("SELECT shipment_id, driver_id FROM shipments ORDER BY shipment_id LIMIT ?", (n,)).fetchall()
    return [(r["shipment_id"], r["driver_id"]) for r in rows]


def hold(c, slot, ship, key, status="HELD"):
    sid, did = ship
    c.execute(
        "INSERT INTO slot_holds(hold_id,slot_id,shipment_id,driver_id,hold_status,idempotency_key,"
        "created_at,hold_expires_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (f"H-{key}-{next(_ids)}", slot, sid, did, status, key, T0, T1, T0))  # unique PK: only the index under test can fail


def test_pragmas(conn):
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == db.BUSY_TIMEOUT_MS


def test_supplied_indexes_kept_and_enforced(conn):
    names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert {"ux_active_appointment_per_slot", "ux_current_active_appointment_per_shipment"} <= names
    a = conn.execute("SELECT slot_id, appointment_id FROM appointments WHERE appointment_status='CONFIRMED' LIMIT 1").fetchone()
    other = next(s for s, _ in shipments(conn, 21) if s not in
                 {r[0] for r in conn.execute("SELECT shipment_id FROM appointments WHERE is_current=1")})
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO appointments(appointment_id,shipment_id,slot_id,appointment_status,booking_source,"
            "is_current,booked_at,updated_at) VALUES ('APT-X',?,?,'CONFIRMED','DRIVER_CHAT',1,?,?)",
            (other, a["slot_id"], T0, T0))


def test_migrations_idempotent(conn):
    db.apply_migrations(conn)
    db.apply_migrations(conn)
    assert conn.execute("SELECT count(*) FROM slot_holds").fetchone()[0] == 0


def test_one_live_hold_per_slot_and_per_shipment_and_key(conn):
    s1, s2 = free_slots(conn, 2)
    a, b = shipments(conn, 2)
    hold(conn, s1, a, "k1")
    with pytest.raises(sqlite3.IntegrityError):  # same slot, other driver
        hold(conn, s1, b, "k2")
    with pytest.raises(sqlite3.IntegrityError):  # same shipment, other slot
        hold(conn, s2, a, "k3")
    # replayed idempotency key by the SAME driver: first hold released so only the key index can fail
    conn.execute("UPDATE slot_holds SET hold_status='RELEASED' WHERE idempotency_key='k1'")
    with pytest.raises(sqlite3.IntegrityError, match="idempotency_key"):
        hold(conn, s2, a, "k1")


def test_idempotency_key_is_scoped_per_driver(conn):
    s1, s2 = free_slots(conn, 2)
    ships = shipments(conn, 21)
    a = ships[0]
    b = next(s for s in ships if s[1] != a[1])  # a different driver
    hold(conn, s1, a, "same-key")
    conn.execute("INSERT INTO slot_holds(hold_id,slot_id,shipment_id,driver_id,hold_status,idempotency_key,"
                 "created_at,hold_expires_at,updated_at) VALUES ('H-other',?,?,?,'HELD','same-key',?,?,?)",
                 (s2, b[0], b[1], T0, T1, T0))  # no error: another driver's key space


def test_confirmed_hold_requires_appointment(conn):
    s1, = free_slots(conn, 1)
    a, = shipments(conn, 1)
    with pytest.raises(sqlite3.IntegrityError):
        hold(conn, s1, a, "k1", status="CONFIRMED")


def test_failed_build_leaves_no_partial_file(tmp_path):
    bad = tmp_path / "bad.sql"
    bad.write_text("CREATE TABLE t(x); THIS IS NOT SQL;")
    target = tmp_path / "x.db"
    with pytest.raises(sqlite3.Error):
        db.build_from_seed(target, bad)
    assert not target.exists()


def test_expired_hold_frees_the_slot(conn):
    s1, = free_slots(conn, 1)
    a, b = shipments(conn, 2)
    hold(conn, s1, a, "k1")
    conn.execute("UPDATE slot_holds SET hold_status='EXPIRED' WHERE idempotency_key='k1'")
    hold(conn, s1, b, "k2")  # no error: the slot is free again


def test_immediate_rolls_back(conn):
    s1, = free_slots(conn, 1)
    a, = shipments(conn, 1)
    with pytest.raises(RuntimeError):
        with db.immediate(conn):
            hold(conn, s1, a, "k1")
            raise RuntimeError("boom")
    assert conn.execute("SELECT count(*) FROM slot_holds").fetchone()[0] == 0


def test_ten_threads_one_slot_exactly_one_winner(tmp_path):
    path = tmp_path / "race.db"
    db.build_from_seed(path)
    setup = db.connect(path)
    db.apply_migrations(setup)
    slot, = free_slots(setup, 1)
    ships = shipments(setup, 10)
    setup.close()
    results, barrier = [], threading.Barrier(10)

    def worker(i):
        c = db.connect(path)
        try:
            barrier.wait()
            with db.immediate(c):
                hold(c, slot, ships[i], f"key{i}")
            results.append("won")
        except sqlite3.IntegrityError as e:
            # a loser must lose BECAUSE of slot contention, not an FK/NOT NULL error
            results.append("lost" if "slot_holds.slot_id" in str(e) else f"other:{e}")
        except Exception as e:  # noqa: BLE001 - record anything unexpected so the test fails loudly
            results.append(f"error:{e!r}")
        finally:
            c.close()

    ts = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
    [t.start() for t in ts]
    for t in ts:
        t.join(timeout=30)
        assert not t.is_alive(), "worker hung"
    check = db.connect(path)
    assert results.count("won") == 1 and results.count("lost") == 9, results
    assert check.execute("SELECT count(*) FROM slot_holds WHERE slot_id=? AND hold_status='HELD'", (slot,)).fetchone()[0] == 1
    check.close()


def test_build_refuses_to_overwrite(tmp_path):
    p = tmp_path / "x.db"
    db.build_from_seed(p)
    with pytest.raises(FileExistsError):
        db.build_from_seed(p)


def test_iso_requires_aware_datetime_and_uses_ist():
    with pytest.raises(ValueError):
        db.iso(datetime(2026, 8, 4, 10, 0))
    assert db.iso(datetime(2026, 8, 4, 10, 0, tzinfo=db.IST)).endswith("+05:30")


def test_connect_never_creates_a_missing_database(tmp_path):
    missing = tmp_path / "typo.db"
    with pytest.raises(FileNotFoundError):
        db.connect(missing)
    assert not missing.exists()


def test_connect_handles_paths_with_spaces_and_special_characters(tmp_path):
    p = tmp_path / "my db #1?.db"
    db.build_from_seed(p)
    c = db.connect(p)
    assert c.execute("SELECT count(*) FROM shipments").fetchone()[0] == 21
    c.close()


def test_db_path_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "other.db"))
    assert db.db_path() == tmp_path / "other.db"
