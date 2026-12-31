"""Token-bucket rate limiting for the HTTP boundary.

The API can spend real money (model calls) and consume real approvals, so a
runaway or hostile client should be throttled rather than trusted. The limiter
is in-process and per key: one bucket per presented token (hashed, so the token
itself is never stored) or per client address when no token is sent. State is
bounded, because an unbounded key map is itself a denial-of-service.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Callable


class RateLimiter:
    """Per-key token bucket with a bounded key set.

    ``per_minute`` is the sustained rate; ``burst`` defaults to the same number,
    so a client may spend a full minute's allowance at once and then must slow
    down. ``clock`` is injectable so tests do not sleep.
    """

    def __init__(self, per_minute: int, burst: int | None = None,
                 max_keys: int = 4096,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if int(per_minute) < 0:
            raise ValueError("per_minute must not be negative")
        self.per_minute = int(per_minute)
        self.burst = float(self.per_minute if burst is None else max(1, int(burst)))
        self.max_keys = max(1, int(max_keys))
        self._rate = self.per_minute / 60.0
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()

    @property
    def enabled(self) -> bool:
        return self.per_minute > 0

    def allow(self, key: str) -> tuple[bool, float]:
        """Return ``(allowed, retry_after_seconds)`` and consume one token."""
        if not self.enabled:
            return True, 0.0
        now = self._clock()
        with self._lock:
            tokens, updated = self._buckets.pop(str(key), (self.burst, now))
            tokens = min(self.burst, tokens + max(0.0, now - updated) * self._rate)
            if tokens >= 1.0:
                self._buckets[str(key)] = (tokens - 1.0, now)
                self._buckets.move_to_end(str(key))
                self._evict()
                return True, 0.0
            self._buckets[str(key)] = (tokens, now)
            self._buckets.move_to_end(str(key))
            self._evict()
            missing = 1.0 - tokens
            return False, round(missing / self._rate, 3) if self._rate else 60.0

    def _evict(self) -> None:
        while len(self._buckets) > self.max_keys:
            self._buckets.popitem(last=False)

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._buckets.clear()
            else:
                self._buckets.pop(str(key), None)

    def tracked(self) -> int:
        with self._lock:
            return len(self._buckets)
