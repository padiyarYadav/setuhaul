"""The ONE place the wall clock is read (API edge). Business logic always receives `now` as an argument.

The seed data is a snapshot of 4 Aug 2026, so a real clock would see every slot in the past. For demos set
SETUHAUL_DEMO_START to an ISO time (for example 2026-08-04T10:15:00+05:30): `now()` then runs from that moment at real speed,
so holds and pending confirmations still expire in real time."""
import os
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
_anchor: tuple[str, timedelta] | None = None


def now() -> datetime:
    global _anchor
    real = datetime.now(IST)
    start = (os.environ.get("SETUHAUL_DEMO_START") or "").strip()
    if not start:
        return real
    if _anchor is None or _anchor[0] != start:
        _anchor = (start, datetime.fromisoformat(start).astimezone(IST) - real)
    return real + _anchor[1]
