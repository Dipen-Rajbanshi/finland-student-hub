"""Small in-process sliding-window limiter for the public AI endpoint."""

from collections import deque
import math
import threading
import time
from typing import Callable


class SlidingWindowLimiter:
    """Best-effort per-instance protection for a serverless public endpoint.

    Vercel may run multiple instances, so this complements platform firewall
    controls; it is not a globally consistent quota.
    """

    def __init__(
        self,
        limit: int,
        window_seconds: int,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 5000,
    ) -> None:
        self.limit = max(0, int(limit))
        self.window_seconds = max(1, int(window_seconds))
        self._clock = clock
        self._max_keys = max_keys
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def retry_after(self, key: str) -> int | None:
        """Record an attempt or return seconds until that caller may retry."""
        if self.limit == 0:
            return None
        now = self._clock()
        cutoff = now - self.window_seconds
        with self._lock:
            queue = self._hits.get(key)
            if queue is None:
                if len(self._hits) >= self._max_keys:
                    stale = [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]
                    for stale_key in stale:
                        self._hits.pop(stale_key, None)
                    if len(self._hits) >= self._max_keys:
                        self._hits.clear()
                queue = deque()
                self._hits[key] = queue
            while queue and queue[0] <= cutoff:
                queue.popleft()
            if len(queue) >= self.limit:
                return max(1, math.ceil(queue[0] + self.window_seconds - now))
            queue.append(now)
        return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
