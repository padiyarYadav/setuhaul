"""All database access lives here. Swapping in the real DB is a DB_PATH change.

Rules (docs/backend-spec.md): WAL, busy_timeout, foreign_keys ON, parameterized SQL only,
ISO timestamps with +05:30, `now` is passed in by callers (never read the clock inside logic),
hold/confirm run inside BEGIN IMMEDIATE. No LLM code touches this module directly.
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator
from urllib.parse import quote

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_DB_PATH = "data/setuhaul_work.db"
BUSY_TIMEOUT_MS = 5000
MIGRATIONS = [ROOT / "sql" / "001_slot_holds.sql"]

load_dotenv(ROOT / ".env")  # once at import; real environment variables win over .env


def db_path() -> Path:
    """DB_PATH from the environment/.env, relative paths resolved against the project root."""
    p = Path(os.environ.get("DB_PATH") or DEFAULT_DB_PATH)
    return p if p.is_absolute() else ROOT / p


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """New connection (one per thread/request). autocommit mode so we control BEGIN IMMEDIATE ourselves.
    Never creates a database: a wrong DB_PATH raises instead of silently making an empty file."""
    target = Path(path or db_path()).resolve()
    if not target.is_file():
        raise FileNotFoundError(f"database not found: {target} (check DB_PATH; build one with db.build_from_seed)")
    conn = sqlite3.connect(f"file:{quote(str(target))}?mode=rw", uri=True, timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def immediate(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE (takes the write lock up front so concurrent writers queue), commit or roll back."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:  # SQLite may already have rolled back; never mask the original error
            conn.execute("ROLLBACK")
        raise


def apply_migrations(conn: sqlite3.Connection) -> None:
    """Idempotent: every statement is CREATE ... IF NOT EXISTS. Work copy only."""
    for f in MIGRATIONS:
        conn.executescript(f.read_text())


def build_from_seed(target: str | Path, seed_sql: str | Path | None = None) -> None:
    """Rebuild a fresh DB from the supplied schema+seed SQL (data/setuhaul_schema_and_seed.sql).

    Dev/test helper: the SQL is trusted and must never come from user or model input.
    """
    target = Path(target)
    if target.exists():
        raise FileExistsError(f"{target} already exists; refusing to overwrite")
    seed = Path(seed_sql) if seed_sql else ROOT / "data" / "setuhaul_schema_and_seed.sql"
    conn = sqlite3.connect(str(target))
    try:
        conn.executescript(seed.read_text())
    except BaseException:
        conn.close()
        target.unlink(missing_ok=True)  # no partial DB left behind
        raise
    else:
        conn.close()


def iso(dt: datetime) -> str:
    """ISO-8601 text with the +05:30 offset (naive datetimes are rejected: no silent timezone guesses)."""
    if dt.tzinfo is None:
        raise ValueError("naive datetime; pass an aware datetime")
    return dt.astimezone(IST).isoformat(timespec="seconds")
