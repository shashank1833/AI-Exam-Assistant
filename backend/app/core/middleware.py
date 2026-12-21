"""Security and request-processing middleware for FastAPI."""
from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import defaultdict
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class AppMetrics:
    """Thread-safe in-process HTTP metrics collector."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started_at = time.monotonic()
        self.total_requests = 0
        self.total_duration_ms = 0.0
        self.status_counts: dict[str, int] = defaultdict(int)

    def record(self, status_code: int, duration_ms: float) -> None:
        bucket = f"{status_code // 100}xx"
        with self._lock:
            self.total_requests += 1
            self.total_duration_ms += duration_ms
            self.status_counts[bucket] += 1

    def snapshot(self) -> dict:
        with self._lock:
            avg_ms = (self.total_duration_ms / self.total_requests) if self.total_requests else 0.0
            return {
                "uptime_seconds": round(time.monotonic() - self._started_at, 2),
                "total_requests": self.total_requests,
                "avg_latency_ms": round(avg_ms, 2),
                "status_counts": dict(self.status_counts),
            }


app_metrics = AppMetrics()


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Assigns X-Request-ID, records metrics, and logs every HTTP request."""

    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())[:12]
        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000.0
        app_metrics.record(response.status_code, duration_ms)
        response.headers["X-Request-ID"] = request_id
        logger.info(
            "HTTP %s %s status=%d duration_ms=%.2f request_id=%s",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
            request_id,
        )
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Injects defensive HTTP headers on all responses."""

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        settings = get_settings()

        if getattr(settings, "ENABLE_SECURITY_HEADERS", True):
            # Standard security headers
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["X-XSS-Protection"] = "1; mode=block"
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
            response.headers["Permissions-Policy"] = "camera=(self), microphone=(self), geolocation=()"

            # Content Security Policy (strict default with self-hosted assets)
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; "
                "media-src 'self' blob:; "
                "connect-src 'self'; "
                "font-src 'self'; "
                "object-src 'none'; "
                "frame-ancestors 'none';"
            )

            # HSTS in production or when enabled
            if settings.is_production and getattr(settings, "STRICT_TRANSPORT_SECURITY", True):
                response.headers["Strict-Transport-Security"] = (
                    "max-age=31536000; includeSubDomains; preload"
                )

        return response


class _PayloadTooLargeError(Exception):
    pass


class RequestSizeLimitMiddleware(BaseHTTPMiddleware):
    """Enforces a maximum payload size to protect against memory-exhaustion DoS attacks."""

    async def dispatch(self, request: Request, call_next) -> Response:
        settings = get_settings()
        content_length = request.headers.get("content-length")
        max_bytes = getattr(settings, "MAX_REQUEST_BODY_BYTES", 25_000_000)

        if content_length:
            try:
                length = int(content_length)
                if length > max_bytes:
                    logger.warning(
                        "Payload too large (%d bytes > %d max bytes) from %s on %s",
                        length,
                        max_bytes,
                        request.client.host if request.client else "unknown",
                        request.url.path,
                    )
                    return JSONResponse(
                        status_code=413,
                        content={
                            "detail": f"Payload too large. Maximum allowed size is {max_bytes // (1024 * 1024)} MB."
                        },
                    )
            except ValueError:
                pass

        # Also guard chunked / streaming bodies without a Content-Length header
        received_bytes = 0
        orig_receive = request._receive

        async def _limited_receive():
            nonlocal received_bytes
            message = await orig_receive()
            if message.get("type") == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > max_bytes:
                    raise _PayloadTooLargeError()
            return message

        request._receive = _limited_receive
        try:
            return await call_next(request)
        except _PayloadTooLargeError:
            return JSONResponse(
                status_code=413,
                content={
                    "detail": f"Payload too large. Maximum allowed size is {max_bytes // (1024 * 1024)} MB."
                },
            )


async def sanitized_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Global exception handler that prevents sensitive stack trace leakage in production."""
    settings = get_settings()
    error_id = str(uuid.uuid4())[:8]
    logger.exception("Unhandled server error [%s] on %s %s: %s", error_id, request.method, request.url.path, exc)

    if settings.is_production:
        return JSONResponse(
            status_code=500,
            content={
                "detail": f"An internal server error occurred. Reference ID: {error_id}",
                "error_id": error_id,
            },
        )
    return JSONResponse(
        status_code=500,
        content={
            "detail": f"Internal Server Error: {str(exc)}",
            "error_id": error_id,
            "error_type": exc.__class__.__name__,
        },
    )
