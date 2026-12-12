"""Sliding-window rate limiting (in process, thread safe)."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Callable


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic, max_keys: int = 4096) -> None:
        self._clock = clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._max_keys = max_keys

    def check(self, key: str, limit: int, window: float = 60.0) -> tuple[bool, int, int]:
        """Return (allowed, remaining, retry_after_seconds)."""
        now = self._clock()
        with self._lock:
            bucket = self._events[key]
            cutoff = now - window
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = int(window - (now - bucket[0])) + 1
                return False, 0, max(retry_after, 1)
            bucket.append(now)
            if len(self._events) > self._max_keys:
                self._prune(now, window)
            return True, limit - len(bucket), 0

    def _prune(self, now: float, window: float) -> None:
        cutoff = now - window
        for key in [k for k, v in self._events.items() if not v or v[-1] < cutoff]:
            self._events.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()
