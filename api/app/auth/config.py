"""Auth configuration — loads secrets and OAuth settings from environment."""

import base64
import os

from cryptography.hazmat.primitives import serialization


def _require_env(name: str) -> str:
    """Return an env var or raise with a clear message at import time."""
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(
            f"Required environment variable {name} is not set. "
            f"Set it in .env or export it before starting the API."
        )
    return value


_WEAK_SECRET_DEFAULTS = {
    "dev-secret-change-in-production",
    "dev-secret-change-in-production-32b",
    "changeme",
    "secret",
    "test-secret-key-for-unit-tests-32b",
}


# Required — used for JWT signing
SECRET_KEY: str = _require_env("OVID_SECRET_KEY")
if len(SECRET_KEY.encode("utf-8")) < 32:
    raise RuntimeError(
        "OVID_SECRET_KEY must be at least 32 bytes long for HS384/AES-256-GCM security."
    )

# Required — declares the deployment environment (no default; the app refuses to
# boot until an operator declares it). Mirrors the SECRET_KEY fail-fast above so
# "someone forgot to flip the dev bypass off in prod" is impossible (D-09).
OVID_ENV: str = _require_env("OVID_ENV")
if OVID_ENV not in ("development", "production"):
    raise RuntimeError(
        f"OVID_ENV must be 'development' or 'production', got {OVID_ENV!r}."
    )

if OVID_ENV == "production" and (
    SECRET_KEY in _WEAK_SECRET_DEFAULTS or len(set(SECRET_KEY)) < 12
):
    raise RuntimeError(
        "OVID_SECRET_KEY is too weak or uses a known default for OVID_ENV=production. "
        "Generate a high-entropy 48+ byte secret."
    )

# Single source of truth for the IndieAuth localhost bypass (AUTH-10). Derived
# solely from OVID_ENV and False under production, so routes.py never recomputes
# or hardcodes it — the bypass is unreachable in production by construction.
ALLOW_LOCALHOST_BYPASS: bool = OVID_ENV != "production"

# Explicit import-time production-safety assertion (ROADMAP criterion 6 /
# AUTH-10). Structurally unreachable given the derivation above, but it documents
# and enforces the invariant: production can never enable the localhost bypass.
if OVID_ENV == "production" and ALLOW_LOCALHOST_BYPASS:
    raise RuntimeError(
        "Invariant violation: ALLOW_LOCALHOST_BYPASS must be False when "
        "OVID_ENV=production."
    )

# JWT lifetime in days (default 30)
JWT_EXPIRY_DAYS: int = int(os.environ.get("OVID_JWT_EXPIRY_DAYS", "30"))

# Optional OAuth provider settings — loaded but not required until
# the OAuth callback endpoints are implemented (T02/T03).
GITHUB_CLIENT_ID: str | None = os.environ.get("GITHUB_CLIENT_ID")
GITHUB_CLIENT_SECRET: str | None = os.environ.get("GITHUB_CLIENT_SECRET")
APPLE_CLIENT_ID: str | None = os.environ.get("APPLE_CLIENT_ID")
APPLE_TEAM_ID: str | None = os.environ.get("APPLE_TEAM_ID")
APPLE_KEY_ID: str | None = os.environ.get("APPLE_KEY_ID")
APPLE_PRIVATE_KEY: str | None = os.environ.get("APPLE_PRIVATE_KEY")
OVID_API_URL: str | None = os.environ.get("OVID_API_URL")

# SEC-04: Validate Apple Sign-In private key at startup whenever Apple is configured.
_apple_fields = (APPLE_CLIENT_ID, APPLE_TEAM_ID, APPLE_KEY_ID, APPLE_PRIVATE_KEY)
if any(_apple_fields):
    if not all(_apple_fields):
        raise RuntimeError(
            "Partial Apple Sign-In configuration detected: all of APPLE_CLIENT_ID, "
            "APPLE_TEAM_ID, APPLE_KEY_ID, and APPLE_PRIVATE_KEY must be set together."
        )
    _raw_apple_key = APPLE_PRIVATE_KEY or ""
    if "BEGIN" not in _raw_apple_key:
        try:
            _raw_apple_key = base64.b64decode(_raw_apple_key).decode("utf-8")
        except Exception as exc:
            raise RuntimeError(
                "APPLE_PRIVATE_KEY is neither a valid PEM nor valid base64-encoded PEM."
            ) from exc
    try:
        serialization.load_pem_private_key(_raw_apple_key.encode("utf-8"), password=None)
    except Exception as exc:
        raise RuntimeError(
            f"APPLE_PRIVATE_KEY failed PEM validation at startup: {exc}"
        ) from exc
