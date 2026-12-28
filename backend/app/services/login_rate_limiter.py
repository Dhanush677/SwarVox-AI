"""Bounded single-process limiter for dashboard login attempts.

This in-memory limiter is suitable only for a single-process pilot. Multi-worker
deployments need a shared limiter such as Redis or trusted ingress controls.
"""

from collections import OrderedDict, deque
from threading import Lock
import time


class LoginRateLimiter:
    def __init__(
        self,
        *,
        window_seconds: int,
        threshold: int,
        max_entries: int,
    ) -> None:
        if window_seconds < 1 or threshold < 1 or max_entries < 2:
            raise ValueError("Invalid login rate-limiter configuration")
        self.window_seconds = window_seconds
        self.threshold = threshold
        self.max_entries = max_entries
        self._attempts: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
        self._lock = Lock()

    def allow_attempt(
        self,
        client_ip: str,
        normalized_email: str,
        *,
        now: float | None = None,
    ) -> bool:
        """Record one attempt and reject it when either key exceeds its window."""
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_seconds
        keys = (("ip", client_ip), ("email", normalized_email))

        with self._lock:
            for key in list(self._attempts):
                attempts = self._attempts[key]
                while attempts and attempts[0] <= cutoff:
                    attempts.popleft()
                if not attempts:
                    del self._attempts[key]

            if any(len(self._attempts.get(key, ())) >= self.threshold for key in keys):
                return False

            for key in keys:
                attempts = self._attempts.get(key)
                if attempts is None:
                    while len(self._attempts) >= self.max_entries:
                        self._attempts.popitem(last=False)
                    attempts = deque()
                    self._attempts[key] = attempts
                else:
                    self._attempts.move_to_end(key)
                attempts.append(current)
            return True

    def clear(self) -> None:
        """Clear stored buckets; useful for isolated tests and process shutdown."""
        with self._lock:
            self._attempts.clear()
