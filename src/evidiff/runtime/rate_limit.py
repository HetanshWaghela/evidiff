"""Rate limiter with token bucket."""

from __future__ import annotations

import asyncio
import time



class TokenBucket:
    """Token bucket rate limiter."""

    def __init__(self, capacity: int = 10, refill_rate: float = 1.0) -> None:
        self.capacity = capacity
        self.refill_rate = refill_rate
        self._tokens = float(capacity)
        self._last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Acquire a token, waiting if necessary."""
        async with self._lock:
            self._refill()
            if self._tokens < 1:
                wait_time = (1 - self._tokens) / self.refill_rate
                await asyncio.sleep(wait_time)
                self._refill()
            self._tokens -= 1

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_refill
        self._tokens = min(self.capacity, self._tokens + elapsed * self.refill_rate)
        self._last_refill = now

    @property
    def available(self) -> float:
        self._refill()
        return self._tokens


class RateLimiter:
    """Rate limiter for tool execution."""

    def __init__(self, requests_per_second: float = 10.0, burst: int = 20) -> None:
        self._bucket = TokenBucket(capacity=burst, refill_rate=requests_per_second)
        self._headers: dict[str, str] = {}

    async def acquire(self) -> None:
        await self._bucket.acquire()

    def update_from_headers(self, headers: dict[str, str]) -> None:
        """Update rate limit state from HTTP response headers."""
        self._headers.update(headers)

        if "retry-after" in headers:
            try:
                retry_after = float(headers["retry-after"])
                # Store for use by retry logic
                self._headers["retry-after"] = str(retry_after)
            except ValueError:
                pass

    @property
    def retry_after(self) -> float | None:
        """Get retry-after value if present."""
        val = self._headers.get("retry-after")
        return float(val) if val else None
