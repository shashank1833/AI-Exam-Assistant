"""Sliding-window in-memory rate limiter for FastAPI.

Provides defense against brute-force attacks, credential stuffing, and DoS frame flooding.
Thread-safe, zero external dependencies (Redis-compatible design), with automatic stale key eviction.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict, deque
from typing import Callable

from fastapi import HTTPException, Request, status

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding window rate limiter."""

    def __init__(self) -> None:
        self._windows: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._last_cleanup = time.monotonic()
        self._cleanup_interval = 300.0  # clean every 5 minutes

    def _cleanup_stale_keys(self, now: float) -> None:
        """Prune empty deques and timestamps older than 1 hour to prevent memory bloat."""
        if now - self._last_cleanup < self._cleanup_interval:
            return
        self._last_cleanup = now
        stale_keys = []
        for key, dq in self._windows.items():
            while dq and (now - dq[0]) > 3600.0:
                dq.popleft()
            if not dq:
                stale_keys.append(key)
        for key in stale_keys:
            self._windows.pop(key, None)

    def is_rate_limited(self, key: str, max_requests: int, window_seconds: float) -> tuple[bool, int, int]:
        """Check if key is rate limited.

        Returns:
            (is_limited: bool, remaining_requests: int, retry_after_seconds: int)
        """
        now = time.monotonic()
        with self._lock:
            self._cleanup_stale_keys(now)
            dq = self._windows[key]
            cutoff = now - window_seconds
            # Remove timestamps outside the sliding window
            while dq and dq[0] <= cutoff:
                dq.popleft()

            if len(dq) >= max_requests:
                # Oldest timestamp + window - now is the retry time
                oldest = dq[0]
                retry_after = max(1, int(oldest + window_seconds - now))
                return True, 0, retry_after

            dq.append(now)
            remaining = max(0, max_requests - len(dq))
            return False, remaining, 0

    def reset(self) -> None:
        """Reset all rate limiter state (used in tests)."""
        with self._lock:
            self._windows.clear()
            self._last_cleanup = time.monotonic()


# Global in-memory instance
global_rate_limiter = SlidingWindowRateLimiter()


def get_client_ip(request: Request) -> str:
    """Extract client IP; only trust X-Forwarded-For when TRUST_PROXY_HEADERS is enabled."""
    settings = get_settings()
    if getattr(settings, "TRUST_PROXY_HEADERS", False):
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "127.0.0.1"


class RateLimit:
    """FastAPI dependency for rate limiting specific routes.

    Example:
        @router.post("/login", dependencies=[Depends(RateLimit(5, 60, "login"))])
        def login(...): ...
    """

    def __init__(
        self,
        times: int,
        seconds: float = 60.0,
        scope: str = "generic",
        key_func: Callable[[Request], str] | None = None,
    ) -> None:
        self.times = times
        self.seconds = seconds
        self.scope = scope
        self.key_func = key_func or get_client_ip

    async def __call__(self, request: Request) -> None:
        settings = get_settings()
        if not getattr(settings, "RATE_LIMIT_ENABLED", True):
            return

        client_key = self.key_func(request)
        rate_key = f"{self.scope}:{client_key}"

        limited, remaining, retry_after = global_rate_limiter.is_rate_limited(
            rate_key, self.times, self.seconds
        )

        if limited:
            logger.warning(
                "Rate limit exceeded for %s on scope %s (limit: %d/%ds). Retry-After: %ds",
                client_key,
                self.scope,
                self.times,
                self.seconds,
                retry_after,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many requests. Please try again in {retry_after} second(s).",
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(self.times),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(retry_after),
                },
            )
