"""In-memory rate limiting (single process: documented limit; on AWS this moves to API Gateway / a shared store). The clock is injectable."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class Limiter:
    """At most `limit` events per `window_s` per key (a sliding window)."""

    def __init__(self, limit: int, window_s: float, clock=time.monotonic):
        self.limit, self.window, self.clock = limit, window_s, clock
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self.clock()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class FailureLimiter:
    """After `max_failures` failures within `window_s` a key is locked for `lockout_s`. A success clears the key."""

    def __init__(self, max_failures: int, window_s: float, lockout_s: float, clock=time.monotonic, max_keys: int = 10_000):
        self.max, self.window, self.lockout, self.clock, self.max_keys = max_failures, window_s, lockout_s, clock, max_keys
        self._fails: dict[str, deque] = defaultdict(deque)
        self._locked_until: dict[str, float] = {}
        self._lock = threading.Lock()

    def locked(self, key: str) -> bool:
        with self._lock:
            until = self._locked_until.get(key)
            if until is None:
                return False
            if self.clock() >= until:
                del self._locked_until[key]
                self._fails.pop(key, None)
                return False
            return True

    def _prune(self, now: float) -> None:
        """Memory is bounded: forget keys whose failures are all outside the window (and that are not locked); if still over the cap,
        forget the oldest unlocked keys. An attacker rotating random phone numbers cannot grow this without limit."""
        for k in [k for k, q in self._fails.items() if k not in self._locked_until and (not q or now - q[-1] > self.window)]:
            del self._fails[k]
        for k in [k for k, until in self._locked_until.items() if now >= until]:
            del self._locked_until[k]
            self._fails.pop(k, None)
        if len(self._fails) > self.max_keys:
            unlocked = sorted((q[-1], k) for k, q in self._fails.items() if k not in self._locked_until and q)
            for _, k in unlocked[: len(self._fails) - self.max_keys]:
                del self._fails[k]

    def fail(self, key: str) -> None:
        now = self.clock()
        with self._lock:
            if len(self._fails) >= self.max_keys:
                self._prune(now)
            q = self._fails[key]
            while q and now - q[0] > self.window:
                q.popleft()
            q.append(now)
            if len(q) >= self.max:
                self._locked_until[key] = now + self.lockout

    def succeed(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)
            self._locked_until.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._fails.clear()
            self._locked_until.clear()
