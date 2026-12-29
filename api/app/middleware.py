"""Request-ID middleware — generates a UUID4 per request.
MirrorModeMiddleware — rejects write methods when OVID_MODE=mirror.
"""

import logging
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

logger = logging.getLogger(__name__)

_WRITE_METHODS = {"POST", "PUT", "DELETE", "PATCH"}
_AUTH_PATH_PREFIX = "/v1/auth/"
_PREFETCH_TOKENS = ("prefetch", "preview", "prerender")
_AUTH_NO_CACHE_HEADERS = {
    "Cache-Control": "no-store, no-cache, max-age=0, must-revalidate",
    "Pragma": "no-cache",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Referrer-Policy": "no-referrer",
}


class AuthHardeningMiddleware(BaseHTTPMiddleware):
    """Harden OAuth/auth endpoints against browser prefetching and caching."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        if not request.url.path.startswith(_AUTH_PATH_PREFIX):
            return await call_next(request)

        purpose_headers = " ".join(
            [
                request.headers.get("sec-purpose", ""),
                request.headers.get("purpose", ""),
                request.headers.get("x-purpose", ""),
            ]
        ).lower()
        if any(token in purpose_headers for token in _PREFETCH_TOKENS):
            return Response(status_code=204, headers=dict(_AUTH_NO_CACHE_HEADERS))

        response = await call_next(request)
        for key, value in _AUTH_NO_CACHE_HEADERS.items():
            response.headers[key] = value
        return response


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Attach a unique request_id to every request/response cycle."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach baseline defensive HTTP security headers to all responses."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        response = await call_next(request)
        for key, value in _SECURITY_HEADERS.items():
            response.headers[key] = value
        if "referrer-policy" not in response.headers:
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response


class MirrorModeMiddleware(BaseHTTPMiddleware):
    """Return 405 on all mutating HTTP methods when active.

    This middleware is added only when ``OVID_MODE=mirror``.  Read-only
    methods (GET, HEAD, OPTIONS) pass through unchanged.
    """

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        if request.method in _WRITE_METHODS:
            logger.warning(
                "mirror_mode_blocked method=%s path=%s",
                request.method,
                request.url.path,
            )
            return JSONResponse(
                status_code=405,
                content={
                    "error": "mirror_mode",
                    "message": (
                        "This OVID instance is in mirror mode. "
                        "Write operations are disabled."
                    ),
                },
            )
        return await call_next(request)
