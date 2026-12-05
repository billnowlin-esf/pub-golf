"""In-memory sliding-window rate limiting, keyed per IP, per session and per user.

In-memory state is correct here because there is exactly one process (one
worker, one replica). Counters reset on restart, which is acceptable.
Memory is bounded: stale keys are pruned and the key count is capped.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Limit:
    count: int
    window_seconds: int


# Tuned for a group of friends who may share one pub Wi-Fi IP address.
LOGIN_PER_IP = Limit(30, 300)
LOGIN_PER_USER = Limit(10, 900)
# A whole group may sign up in the same hour from one address. Until
# TRUSTED_PROXIES is set, every visitor shares the proxy's address too.
REGISTER_PER_IP = Limit(60, 3600)
# Every /api request is counted once before anything else: against its session
# when it carries a session cookie this server signed, otherwise against its
# address. Signed-in people on one Wi-Fi network (or behind a proxy whose range
# isn't in TRUSTED_PROXIES) therefore never share a limit with each other. Only
# signed-out requests share one.
API_PER_IP = Limit(600, 60)
API_PER_SESSION = Limit(600, 60)
# Counted again per account on every signed-in route, across all its devices.
API_PER_USER = Limit(300, 60)
TEST_RESET_PER_IP = Limit(30, 60)
BOOTSTRAP_PER_IP = Limit(5, 900)
ADMIN_WRITE_PER_USER = Limit(60, 60)
ACCOUNT_SENSITIVE_PER_USER = Limit(10, 900)

# A refused key is reported to the event log at most this often.
REPORT_EVERY_SECONDS = 300


class RateLimiter:
    def __init__(self, max_keys: int = 50_000, clock=time.monotonic):
        self._hits: dict[str, deque[float]] = {}
        self._reported: dict[str, float] = {}
        self._lock = threading.Lock()
        self._max_keys = max_keys
        self._clock = clock
        self._ops = 0

    def hit(self, key: str, limit: Limit) -> int | None:
        """Record one request. Return None if allowed, else seconds until retry."""
        now = self._clock()
        cutoff = now - limit.window_seconds
        with self._lock:
            self._ops += 1
            if self._ops % 1000 == 0 or len(self._hits) >= self._max_keys:
                self._prune(now)
            q = self._hits.get(key)
            if q is None:
                if len(self._hits) >= self._max_keys:
                    # Still full after pruning: fail closed for new keys.
                    return 1
                q = self._hits[key] = deque()
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit.count:
                return max(1, math.ceil(q[0] + limit.window_seconds - now))
            q.append(now)
            return None

    def should_report(self, key: str) -> bool:
        """True the first time a refused key is seen in REPORT_EVERY_SECONDS.

        Keeps a brute-force attempt down to one event-log row per key every
        few minutes instead of one per request.
        """
        now = self._clock()
        with self._lock:
            last = self._reported.get(key)
            if last is not None and now - last < REPORT_EVERY_SECONDS:
                return False
            self._reported[key] = now
            return True

    def _prune(self, now: float, horizon: int = 3600) -> None:
        stale = [k for k, q in self._hits.items() if not q or q[-1] < now - horizon]
        for k in stale:
            del self._hits[k]
        for k in [k for k, t in self._reported.items() if t < now - REPORT_EVERY_SECONDS]:
            del self._reported[k]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._reported.clear()
