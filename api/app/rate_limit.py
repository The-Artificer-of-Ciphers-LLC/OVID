"""Rate limiting configuration — slowapi with auth-aware key function.

Uses Redis storage when REDIS_URL is set for shared counters across
gunicorn workers.  Falls back to in-memory storage (per-process) when
REDIS_URL is unset.  When Redis becomes unavailable at runtime the
limiter flips to per-worker in-memory counters that inherit the
configured limits (slowapi ``in_memory_fallback_enabled``) and any
residual storage error is logged and swallowed
(``swallow_errors=True``) so rate-limited endpoints keep serving instead
of returning 500 (T-1-01).
"""

import logging
import os

from fastapi import Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded

from app.auth.jwt import decode_access_token

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Rate-limit thresholds (R025)
# ---------------------------------------------------------------------------
UNAUTH_LIMIT = "100/minute"
AUTH_LIMIT = "500/minute"


def _get_storage_uri() -> str:
    """Return the rate limiter storage URI based on REDIS_URL.

    Returns the REDIS_URL value when set, otherwise ``"memory://"``.
    Extracted as a function so tests can verify the selection logic.
    """
    return os.environ.get("REDIS_URL") or "memory://"


def _auth_aware_key(request: Request) -> str:
    """Extract a rate-limit key that distinguishes authenticated users from IPs.

    Authenticated requests (valid JWT in Authorization header) are keyed
    as ``user:{user_id}``, giving each user an independent counter.
    Unauthenticated requests fall back to the client IP address.
    """
    auth_header = request.headers.get("authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:]
        try:
            payload = decode_access_token(token)
            user_id = payload.get("sub")
            if user_id:
                return f"user:{user_id}"
        except Exception:
            # Invalid/expired token — fall through to IP-based limiting
            pass

    # Fallback: client IP
    return request.client.host if request.client else "unknown"


def _dynamic_limit(key: str) -> str:
    """Return the rate limit string based on the caller's key.

    Authenticated keys start with ``user:``, getting 500/min.
    IP-based keys (unauthenticated) get 100/min.

    This is passed to ``@limiter.limit()`` as a callable — slowapi
    invokes it with the result of the key function for each request.
    """
    if key.startswith("user:"):
        return AUTH_LIMIT
    return UNAUTH_LIMIT


# Default limit is 100/min per-key.  Routes that need auth-aware
# tiering apply @limiter.limit(_dynamic_limit) explicitly.
#
# T-1-01 (audit 2026-11-30): graceful degradation when the Redis/Valkey
# backend dies at runtime.  Without these flags every @limiter.limit()-
# wrapped endpoint 500s as soon as storage raises, which is exactly the
# availability failure this threat registers:
# - in_memory_fallback_enabled: on the first storage error slowapi flips
#   to a per-worker in-memory fallback that inherits the configured
#   limits, and periodically probes the backend for recovery.
# - swallow_errors: any further storage error is logged and the request
#   is served rather than raised as a 500.  (Both flags are required:
#   with only swallow_errors, slowapi 0.1.9's wrapper still blows up on
#   the unset ``request.state.view_rate_limit`` after a swallowed check
#   error — the fallback path is what keeps that state populated.)
limiter = Limiter(
    key_func=_auth_aware_key,
    default_limits=[UNAUTH_LIMIT],
    storage_uri=_get_storage_uri(),
    swallow_errors=True,
    in_memory_fallback_enabled=True,
)

# Route slowapi's internal storage-failure logging (fallback notice,
# recovery, swallowed errors) through this module's logger so it lands
# with the rest of the app's logs.
limiter.logger = logger


def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """Return a JSON 429 response with structured error body.

    The Retry-After header is set by slowapi automatically; we also
    include it in the response body for programmatic consumers.
    """
    # exc.detail contains the limit string, e.g. "100 per 1 minute"
    retry_after = exc.headers.get("Retry-After", "60") if exc.headers else "60"

    logger.warning(
        "rate_limit_exceeded key=%s limit=%s path=%s",
        _auth_aware_key(request),
        exc.detail,
        request.url.path,
    )

    return JSONResponse(
        status_code=429,
        content={
            "error": "rate_limited",
            "message": f"Rate limit exceeded: {exc.detail}",
            "retry_after": int(retry_after),
        },
        headers={"Retry-After": str(retry_after)},
    )
