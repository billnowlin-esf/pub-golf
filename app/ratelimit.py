"""In-memory sliding-window rate limiting, keyed per IP and per user.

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
REGISTER_PER_IP = Limit(10, 3600)
API_PER_IP = Limit(600, 60)
API_PER_USER = Limit(300, 60)
TEST_RESET_PER_IP = Limit(30, 60)


class RateLimiter:
    def __init__(self, max_keys: int = 50_000, clock=time.monotonic):
        self._hits: dict[str, deque[float]] = {}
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

    def _prune(self, now: float, horizon: int = 3600) -> None:
        stale = [k for k, q in self._hits.items() if not q or q[-1] < now - horizon]
        for k in stale:
            del self._hits[k]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
