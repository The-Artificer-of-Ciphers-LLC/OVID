"""Tests for Apple Sign-In OAuth flow."""

import time
from contextlib import ExitStack
from unittest.mock import AsyncMock, MagicMock, patch

import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import User, UserOAuthLink


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _generate_test_ec_key():
    """Generate a test ES256 private key and return PEM string."""
    private_key = ec.generate_private_key(ec.SECP256R1())
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    return pem


def _make_apple_id_token(sub="apple.user.001", email="user@icloud.com"):
    """Create a fake Apple ID token JWT (unsigned — we skip verification)."""
    payload = {
        "iss": "https://appleid.apple.com",
        "sub": sub,
        "aud": "com.ovid.test",
        "exp": int(time.time()) + 3600,
        "iat": int(time.time()),
        "email": email,
        "email_verified": "true",
    }
    # Sign with HS256 for testing — production uses RS256
    return pyjwt.encode(payload, "test-key-that-is-at-least-32-bytes-long", algorithm="HS256")


def _make_apple_id_token_no_email(sub="apple.user.002"):
    """Apple ID token with no email claim."""
    payload = {
        "iss": "https://appleid.apple.com",
        "sub": sub,
        "aud": "com.ovid.test",
        "exp": int(time.time()) + 3600,
        "iat": int(time.time()),
    }
    return pyjwt.encode(payload, "test-key-that-is-at-least-32-bytes-long", algorithm="HS256")


def _apple_login_and_get_state(client: TestClient) -> str:
    """Drive the real /apple/login endpoint to seed request.session['apple_state']
    (via the TestClient's cookie jar) and return the state value the callback must
    round-trip (HI-01)."""
    from urllib.parse import parse_qs, urlparse

    resp = client.get("/v1/auth/apple/login", follow_redirects=False)
    parsed = urlparse(resp.headers["location"])
    return parse_qs(parsed.query)["state"][0]


def _patch_apple_configured():
    """Patch Apple env vars so routes are active."""
    return ExitStack(), {
        "app.auth.routes._APPLE_CONFIGURED": True,
        "app.auth.routes._APPLE_CLIENT_ID": "com.ovid.test",
        "app.auth.routes._APPLE_TEAM_ID": "TEAM123",
        "app.auth.routes._APPLE_KEY_ID": "KEY123",
        "app.auth.routes._APPLE_PRIVATE_KEY": _generate_test_ec_key(),
    }


def _apple_patches(token_response=None, token_status=200, token_error=None, jwks_error=None):
    """Return an ExitStack with Apple config + mocked httpx + mocked JWKS."""
    stack = ExitStack()
    _, config_patches = _patch_apple_configured()
    for target, value in config_patches.items():
        stack.enter_context(patch(target, value))

    if token_error:
        mock_post = AsyncMock(side_effect=token_error)
    else:
        if token_response is None:
            token_response = {
                "access_token": "apple_access_token",
                "id_token": _make_apple_id_token(),
                "token_type": "Bearer",
            }
        mock_resp = MagicMock()
        mock_resp.status_code = token_status
        mock_resp.json.return_value = token_response
        mock_resp.text = str(token_response)
        mock_post = AsyncMock(return_value=mock_resp)

    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.post = mock_post

    stack.enter_context(patch("app.auth.routes.httpx.AsyncClient", return_value=mock_client))
    
    # Mock PyJWKClient and the PyJWT decode
    mock_jwk_client = MagicMock()
    if jwks_error:
        mock_jwk_client.get_signing_key_from_jwt.side_effect = jwks_error
    else:
        mock_signing_key = MagicMock()
        mock_signing_key.key = "mock_key"
        mock_jwk_client.get_signing_key_from_jwt.return_value = mock_signing_key
        
    stack.enter_context(patch("app.auth.routes.pyjwt.PyJWKClient", return_value=mock_jwk_client))
    
    # We still need to patch pyjwt.decode to return the unverified payload 
    # since we're signing with HS256 for testing but calling RS256 in production code
    original_decode = pyjwt.decode
    def mock_decode(token, key=None, *args, **kwargs):
        if key == "mock_key":
            return original_decode(token, options={"verify_signature": False})
        return original_decode(token, key, *args, **kwargs)
        
    stack.enter_context(patch("app.auth.routes.pyjwt.decode", side_effect=mock_decode))
    
    return stack


# ---------------------------------------------------------------------------
# Apple client-secret generation (AUTH-03 — short-lived, per-exchange rotation)
# ---------------------------------------------------------------------------

def _patch_apple_env_for_secret():
    """ExitStack patching the module-level Apple env used by generate_apple_client_secret."""
    stack = ExitStack()
    patches = {
        "app.auth.routes._APPLE_CLIENT_ID": "com.ovid.test",
        "app.auth.routes._APPLE_TEAM_ID": "TEAM123",
        "app.auth.routes._APPLE_KEY_ID": "KEY123",
        "app.auth.routes._APPLE_PRIVATE_KEY": _generate_test_ec_key(),
    }
    for target, value in patches.items():
        stack.enter_context(patch(target, value))
    return stack


class TestAppleClientSecret:
    def test_client_secret_exp_is_short_lived(self):
        """The ES256 client_secret is short-lived (exp - iat ~300s), NOT months (AUTH-03)."""
        from app.auth import routes as auth_routes

        with _patch_apple_env_for_secret():
            secret = auth_routes.generate_apple_client_secret()

        claims = pyjwt.decode(secret, options={"verify_signature": False})
        # exp - iat must be a few-minutes lifetime, never a multi-month value.
        assert 250 <= claims["exp"] - claims["iat"] <= 350
        # Deterministic, non-tautological claim assertions on the exact env we patched.
        assert claims["iss"] == "TEAM123"
        assert claims["sub"] == "com.ovid.test"
        assert claims["aud"] == "https://appleid.apple.com"

    def test_client_secret_regenerated_per_exchange(self):
        """Each call produces an independently-generated secret (per-exchange rotation)."""
        from app.auth import routes as auth_routes

        with _patch_apple_env_for_secret():
            secret1 = auth_routes.generate_apple_client_secret()
            secret2 = auth_routes.generate_apple_client_secret()

        # Independently generated: ES256 signs with a fresh random nonce per call,
        # so two secrets over the same claims never share signature bytes.
        assert secret1 != secret2
        claims1 = pyjwt.decode(secret1, options={"verify_signature": False})
        claims2 = pyjwt.decode(secret2, options={"verify_signature": False})
        # Both carry the short lifetime — rotation preserves the short exp window.
        assert 250 <= claims1["exp"] - claims1["iat"] <= 350
        assert 250 <= claims2["exp"] - claims2["iat"] <= 350


# ---------------------------------------------------------------------------
# Apple callback — happy path
# ---------------------------------------------------------------------------

class TestAppleCallback:
    def test_callback_decodes_id_token_and_upserts_user(self, client: TestClient, db_session: Session):
        """Apple callback extracts sub from ID token and creates user."""
        with _apple_patches():
            state = _apple_login_and_get_state(client)
            resp = client.get(f"/v1/auth/apple/callback?code=auth_code_123&state={state}")

        assert resp.status_code == 200
        data = resp.json()
        assert "token" in data
        assert data["user"]["username"] == "apple_apple.user.001"

        user = db_session.query(User).filter(User.username == "apple_apple.user.001").first()
        assert user is not None
        assert user.email == "user@icloud.com"

        link = db_session.query(UserOAuthLink).filter(
            UserOAuthLink.provider == "apple",
            UserOAuthLink.provider_id == "apple.user.001",
        ).first()
        assert link is not None

    def test_callback_idempotent(self, client: TestClient, db_session: Session):
        """Second callback with same Apple sub returns same user."""
        with _apple_patches():
            state1 = _apple_login_and_get_state(client)
            resp1 = client.get(f"/v1/auth/apple/callback?code=code1&state={state1}")
        with _apple_patches():
            state2 = _apple_login_and_get_state(client)
            resp2 = client.get(f"/v1/auth/apple/callback?code=code2&state={state2}")

        assert resp1.json()["user"]["id"] == resp2.json()["user"]["id"]

    def test_callback_no_email_in_id_token(self, client: TestClient, db_session: Session):
        """Apple ID token without email still creates user with placeholder."""
        token_resp = {
            "access_token": "at",
            "id_token": _make_apple_id_token_no_email(),
            "token_type": "Bearer",
        }
        with _apple_patches(token_response=token_resp):
            state = _apple_login_and_get_state(client)
            resp = client.get(f"/v1/auth/apple/callback?code=code3&state={state}")

        assert resp.status_code == 200
        user = db_session.query(User).filter(User.username == "apple_apple.user.002").first()
        assert user is not None
        assert "noemail.placeholder" in user.email

    def test_callback_post_parses_user_display_name(self, client: TestClient, db_session: Session):
        """POST /apple/callback extracts name.firstName + name.lastName from form user JSON."""
        import json

        with _apple_patches():
            state = _apple_login_and_get_state(client)
            resp = client.post(
                "/v1/auth/apple/callback",
                data={
                    "code": "auth_code_123",
                    "state": state,
                    "user": json.dumps({"name": {"firstName": "Ada", "lastName": "Lovelace"}}),
                },
            )

        assert resp.status_code == 200
        user = db_session.query(User).filter(User.username == "apple_apple.user.001").first()
        assert user is not None
        assert user.display_name == "Ada Lovelace"

    def test_callback_post_malformed_user_json_falls_back_to_none(self, client: TestClient, db_session: Session):
        """POST /apple/callback ignores malformed user JSON without failing login."""
        with _apple_patches():
            state = _apple_login_and_get_state(client)
            resp = client.post(
                "/v1/auth/apple/callback",
                data={
                    "code": "auth_code_123",
                    "state": state,
                    "user": "{not-valid-json",
                },
            )

        assert resp.status_code == 200
        user = db_session.query(User).filter(User.username == "apple_apple.user.001").first()
        assert user is not None
        assert user.display_name is None


# ---------------------------------------------------------------------------
# Apple callback — error paths
# ---------------------------------------------------------------------------

class TestAppleCallbackErrors:
    def test_not_configured_returns_501(self, client: TestClient):
        """Apple routes return 501 when env vars not set."""
        resp = client.get("/v1/auth/apple/callback?code=abc")
        assert resp.status_code == 501
        assert "not configured" in resp.json()["detail"]

    def test_login_not_configured_returns_501(self, client: TestClient):
        """Apple login returns 501 when not configured."""
        resp = client.get("/v1/auth/apple/login")
        assert resp.status_code == 501

    def test_login_not_configured_with_web_redirect_uri_redirects_303(self, client: TestClient):
        """Apple login with web_redirect_uri when unconfigured redirects 303 with error=provider_not_configured."""
        resp = client.get(
            "/v1/auth/apple/login",
            params={"web_redirect_uri": "http://localhost:3000/auth/callback?next=/settings"},
            follow_redirects=False,
        )
        assert resp.status_code == 303
        location = resp.headers["location"]
        assert location.startswith("http://localhost:3000/auth/callback?next=/settings&")
        assert "error=provider_not_configured" in location

    def test_no_code_returns_401(self, client: TestClient):
        """Missing authorization code → 401."""
        with _apple_patches():
            resp = client.get("/v1/auth/apple/callback")
        assert resp.status_code == 401
        assert resp.json()["detail"]["error"] == "auth_failed"

    def test_token_exchange_timeout_returns_502(self, client: TestClient):
        """httpx timeout during token exchange → 502."""
        import httpx
        with _apple_patches(token_error=httpx.TimeoutException("timeout")):
            state = _apple_login_and_get_state(client)
            resp = client.get(f"/v1/auth/apple/callback?code=abc&state={state}")
        assert resp.status_code == 502

    def test_token_exchange_error_returns_502(self, client: TestClient):
        """Generic exception during token exchange → 502."""
        with _apple_patches(token_error=Exception("connection error")):
            state = _apple_login_and_get_state(client)
            resp = client.get(f"/v1/auth/apple/callback?code=abc&state={state}")
        assert resp.status_code == 502

    def test_token_endpoint_non_200_returns_401(self, client: TestClient):
        """Apple token endpoint returns error status → 401."""
        with _apple_patches(token_status=400, token_response={"error": "invalid_grant"}):
            state = _apple_login_and_get_state(client)
            resp = client.get(f"/v1/auth/apple/callback?code=abc&state={state}")
        assert resp.status_code == 401
        assert resp.json()["detail"]["error"] == "auth_failed"

    def test_no_id_token_in_response_returns_401(self, client: TestClient):
        """Token response missing id_token → 401."""
        with _apple_patches(token_response={"access_token": "at"}):
            state = _apple_login_and_get_state(client)
            resp = client.get(f"/v1/auth/apple/callback?code=abc&state={state}")
        assert resp.status_code == 401
        assert resp.json()["detail"]["error"] == "provider_error"

    def test_invalid_id_token_returns_401(self, client: TestClient):
        """Malformed id_token string → 401."""
        with _apple_patches(token_response={"id_token": "not.valid.jwt", "access_token": "at"}):
            state = _apple_login_and_get_state(client)
            resp = client.get(f"/v1/auth/apple/callback?code=abc&state={state}")
        assert resp.status_code == 401
        assert resp.json()["detail"]["error"] == "invalid_token"

    def test_id_token_missing_sub_returns_401(self, client: TestClient):
        """ID token with no sub claim → 401."""
        bad_token = pyjwt.encode(
            {"iss": "apple", "exp": int(time.time()) + 3600, "iat": int(time.time())},
            "k-that-is-at-least-32-bytes-long", algorithm="HS256",
        )
        with _apple_patches(token_response={"id_token": bad_token, "access_token": "at"}):
            state = _apple_login_and_get_state(client)
            resp = client.get(f"/v1/auth/apple/callback?code=abc&state={state}")
        assert resp.status_code == 401
        assert resp.json()["detail"]["error"] == "invalid_token"

    def test_jwks_error_returns_502(self, client: TestClient):
        """JWKS fetch error → 502."""
        with _apple_patches(jwks_error=pyjwt.PyJWKClientError("Connection error")):
            state = _apple_login_and_get_state(client)
            resp = client.get(f"/v1/auth/apple/callback?code=abc&state={state}")
        assert resp.status_code == 502
        assert resp.json()["detail"]["error"] == "provider_error"

    def test_state_mismatch_returns_401(self, client: TestClient):
        """A callback presenting a wrong/stale state is rejected (HI-01 — login
        CSRF / auth-code injection defense), mirroring indieauth/mastodon."""
        with _apple_patches():
            _apple_login_and_get_state(client)  # seeds request.session['apple_state']
            resp = client.get("/v1/auth/apple/callback?code=abc&state=attacker-supplied-state")
        assert resp.status_code == 401
        assert resp.json()["detail"]["error"] == "auth_failed"
        assert resp.json()["detail"]["reason"] == "State mismatch"

    def test_missing_state_returns_401(self, client: TestClient):
        """A callback with no state param at all is rejected (HI-01)."""
        with _apple_patches():
            _apple_login_and_get_state(client)  # seeds request.session['apple_state']
            resp = client.get("/v1/auth/apple/callback?code=abc")
        assert resp.status_code == 401
        assert resp.json()["detail"]["error"] == "auth_failed"
        assert resp.json()["detail"]["reason"] == "State mismatch"
