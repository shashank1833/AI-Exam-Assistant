"""Security and request-processing middleware for FastAPI."""
from __future__ import annotations

import logging
import uuid
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import get_settings

logger = logging.getLogger(__name__)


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

        return await call_next(request)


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
