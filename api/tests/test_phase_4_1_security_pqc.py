"""Phase 4.1 tests: SEC-01/03/04/06, BUG-01/03/05, WR-01/04, G-07-3/4, PQC-03/04."""

import asyncio
import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlparse

import httpx
import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.crypto import decrypt_secret, encrypt_secret
from app.auth.jwt import create_access_token, decode_access_token
from app.auth.mastodon import get_or_register_client
from app.models import MastodonOAuthClient, PendingAccountLink, User, UserOAuthLink

_API_ROOT = Path(__file__).resolve().parent.parent


def _boot_config(extra_env: dict[str, str]) -> subprocess.CompletedProcess:
    env = {
        "DATABASE_URL": "sqlite://",
        "OVID_SECRET_KEY": "a-very-strong-production-secret-key-over-48-bytes-long-1234",
        "OVID_ENV": "development",
    }
    if "PATH" in os.environ:
        env["PATH"] = os.environ["PATH"]
    env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-c", "import app.auth.config"],
        cwd=str(_API_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )


class TestStartupValidation:
    def test_short_secret_key_refuses_boot(self):
        res = _boot_config({"OVID_SECRET_KEY": "too-short"})
        assert res.returncode != 0
        assert "32 bytes" in res.stderr

    def test_weak_prod_secret_refuses_boot(self):
        res = _boot_config({
            "OVID_ENV": "production",
            "OVID_SECRET_KEY": "test-secret-key-for-unit-tests-32b",
        })
        assert res.returncode != 0
        assert "too weak" in res.stderr

    def test_invalid_apple_private_key_refuses_boot(self):
        res = _boot_config({
            "APPLE_CLIENT_ID": "com.ovid.test",
            "APPLE_TEAM_ID": "TEAM123",
            "APPLE_KEY_ID": "KEY123",
            "APPLE_PRIVATE_KEY": "not-a-valid-pem-key",
        })
        assert res.returncode != 0
        assert "APPLE_PRIVATE_KEY" in res.stderr

    def test_partial_apple_config_refuses_boot(self):
        res = _boot_config({"APPLE_CLIENT_ID": "com.ovid.test"})
        assert res.returncode != 0
        assert "Partial Apple Sign-In" in res.stderr


class TestCryptoAndJwtPQC:
    def test_hs384_signed_and_hs256_transition_accepted(self):
        uid = uuid.uuid4()
        token = create_access_token(uid)
        header = pyjwt.get_unverified_header(token)
        assert header["alg"] == "HS384"
        assert decode_access_token(token)["sub"] == str(uid)

        legacy = pyjwt.encode(
            {
                "sub": str(uid),
                "exp": datetime.now(timezone.utc) + timedelta(days=1),
                "iss": "ovid",
            },
            "test-secret-key-for-unit-tests-32b",
            algorithm="HS256",
        )
        assert decode_access_token(legacy)["sub"] == str(uid)

    def test_aes_256_gcm_roundtrip_and_plaintext_compat(self):
        enc = encrypt_secret("super-secret-value")
        assert enc.startswith("enc:v1:")
        assert enc != "super-secret-value"
        assert decrypt_secret(enc) == "super-secret-value"
        assert decrypt_secret("legacy-plaintext-secret") == "legacy-plaintext-secret"


class TestAuthCodeExchangeAndCookies:
    def test_github_redirect_code_exchange_cookie_and_logout(self, client: TestClient):
        gh_user = {"id": 424242, "login": "codeuser", "name": "Code User", "email": None}
        mock_oauth = MagicMock()
        mock_oauth.github.authorize_access_token = AsyncMock(return_value={"access_token": "gho_x"})
        resp_mock = MagicMock()
        resp_mock.status_code = 200
        resp_mock.json.return_value = gh_user
        mock_oauth.github.get = AsyncMock(return_value=resp_mock)
        from starlette.responses import JSONResponse
        mock_oauth.github.authorize_redirect = AsyncMock(return_value=JSONResponse({"ok": True}))

        with patch("app.auth.routes.oauth", mock_oauth), patch("app.auth.routes._GITHUB_CLIENT_ID", "cid"):
            login_resp = client.get("/v1/auth/github/login?web_redirect_uri=http://localhost:3000/auth/callback")
            assert login_resp.status_code == 200
            cb_resp = client.get("/v1/auth/github/callback", follow_redirects=False)

        assert cb_resp.status_code == 302
        qs = parse_qs(urlparse(cb_resp.headers["location"]).query)
        assert "code" in qs and "token" not in qs
        code = qs["code"][0]

        ex_resp = client.post("/v1/auth/exchange", json={"code": code})
        assert ex_resp.status_code == 200
        assert "token" in ex_resp.json()
        assert "ovid_session" in ex_resp.cookies

        # Cookie alone authenticates /v1/auth/me
        me_resp = client.get("/v1/auth/me")
        assert me_resp.status_code == 200
        assert me_resp.json()["username"] == "github_424242"

        # Single-use code replay rejected
        replay_resp = client.post("/v1/auth/exchange", json={"code": code})
        assert replay_resp.status_code == 401

        # Logout clears cookie
        out_resp = client.post("/v1/auth/logout")
        assert out_resp.status_code == 200
        assert client.get("/v1/auth/me").status_code == 401


class TestAppleFormPostDBState:
    def test_apple_form_post_succeeds_without_session_cookie(self, client: TestClient):
        private_key = ec.generate_private_key(ec.SECP256R1())
        pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("utf-8")

        id_token = pyjwt.encode(
            {
                "iss": "https://appleid.apple.com",
                "sub": "apple.post.001",
                "aud": "com.ovid.test",
                "exp": int(datetime.now(timezone.utc).timestamp()) + 3600,
                "iat": int(datetime.now(timezone.utc).timestamp()),
                "email": "applepost@icloud.com",
                "email_verified": "true",
            },
            "test-key-that-is-at-least-32-bytes-long",
            algorithm="HS256",
        )

        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {"id_token": id_token}
        mock_client = MagicMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_client.post = AsyncMock(return_value=mock_resp)

        mock_jwk = MagicMock()
        mock_jwk.get_signing_key_from_jwt.return_value = MagicMock(key="k")

        with (
            patch("app.auth.routes._APPLE_CONFIGURED", True),
            patch("app.auth.routes._APPLE_CLIENT_ID", "com.ovid.test"),
            patch("app.auth.routes._APPLE_TEAM_ID", "TEAM123"),
            patch("app.auth.routes._APPLE_KEY_ID", "KEY123"),
            patch("app.auth.routes._APPLE_PRIVATE_KEY", pem),
            patch("app.auth.routes.httpx.AsyncClient", return_value=mock_client),
            patch("app.auth.routes.pyjwt.PyJWKClient", return_value=mock_jwk),
            patch("app.auth.routes.pyjwt.decode", return_value=pyjwt.decode(id_token, options={"verify_signature": False})),
        ):
            login_resp = client.get("/v1/auth/apple/login", follow_redirects=False)
            assert login_resp.status_code == 307
            qs = parse_qs(urlparse(login_resp.headers["location"]).query)
            assert qs["response_mode"] == ["form_post"]
            state = qs["state"][0]

            # Clear session cookies to simulate SameSite=Lax drop on cross-site POST
            client.cookies.clear()
            cb_resp = client.post("/v1/auth/apple/callback", data={"code": "acode", "state": state})
            assert cb_resp.status_code == 200
            assert "token" in cb_resp.json()


class TestMastodonBugFixes:
    def test_mastodon_placeholder_email_includes_domain(self, client: TestClient, db_session: Session):
        db_client = MastodonOAuthClient(
            domain="social.example",
            client_id="cid",
            client_secret=encrypt_secret("csec"),
            expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        )
        db_session.add(db_client)
        db_session.commit()

        token_resp = httpx.Response(200, json={"access_token": "tok"}, request=httpx.Request("POST", "https://social.example/oauth/token"))
        acct_resp = httpx.Response(200, json={"id": "99", "username": "alice", "display_name": "Alice"}, request=httpx.Request("GET", "https://social.example/api/v1/accounts/verify_credentials"))

        with (
            patch("app.auth.mastodon.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("8.8.8.8", 0))]),
            patch("httpx.AsyncClient.post", AsyncMock(return_value=token_resp)),
            patch("httpx.AsyncClient.get", AsyncMock(return_value=acct_resp)),
        ):
            client.get("/v1/auth/mastodon/login?domain=social.example", follow_redirects=False)
            # Extract state from session via callback after capturing login redirect
            login_resp = client.get("/v1/auth/mastodon/login?domain=social.example", follow_redirects=False)
            state = parse_qs(urlparse(login_resp.headers["location"]).query)["state"][0]
            cb = client.get(f"/v1/auth/mastodon/callback?code=mcode&state={state}")

        assert cb.status_code == 200
        user = db_session.query(User).filter(User.email.like("mastodon_social.example%")).first()
        assert user is not None
        assert "social.example" in user.email and "99" in user.email

    def test_mastodon_expired_client_reregisters_and_handles_race(self, db_session: Session):
        expired = MastodonOAuthClient(
            domain="race.example",
            client_id="old_id",
            client_secret=encrypt_secret("old_sec"),
            expires_at=datetime.now(timezone.utc) - timedelta(days=1),
        )
        db_session.add(expired)
        db_session.commit()

        reg_resp = httpx.Response(
            200,
            json={"client_id": "new_id", "client_secret": "new_sec"},
            request=httpx.Request("POST", "https://race.example/api/v1/apps"),
        )
        with patch("httpx.AsyncClient.post", AsyncMock(return_value=reg_resp)):
            row = asyncio.run(get_or_register_client(db_session, "race.example", pinned_ip="8.8.8.8"))
        assert row.client_id == "new_id"
        assert decrypt_secret(row.client_secret) == "new_sec"

        # Simulate IntegrityError race on commit
        winner = MastodonOAuthClient(
            domain="concurrent.example",
            client_id="winner_id",
            client_secret=encrypt_secret("winner_sec"),
            expires_at=datetime.now(timezone.utc) + timedelta(days=90),
        )
        db_session.add(winner)
        db_session.commit()

        orig_commit = db_session.commit
        with (
            patch.object(db_session, "query") as mock_q,
            patch("httpx.AsyncClient.post", AsyncMock(return_value=reg_resp)),
        ):
            # First query returns None (misses cache), second query after IntegrityError returns winner
            mock_filter = MagicMock()
            mock_filter.first.side_effect = [None, winner]
            mock_q.return_value.filter_by.return_value = mock_filter
            with patch.object(db_session, "commit", side_effect=IntegrityError("dup", {}, None)):
                raced = asyncio.run(get_or_register_client(db_session, "concurrent.example", pinned_ip="8.8.8.8"))
        assert raced.client_id == "winner_id"
        _ = orig_commit


class TestPendingLinkAndAuthRateLimit:
    def test_pending_link_validation_endpoint(self, client: TestClient, db_session: Session, test_user: User):
        active = PendingAccountLink(
            existing_user_id=test_user.id,
            new_provider="google",
            new_provider_id="g_1",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        )
        expired = PendingAccountLink(
            existing_user_id=test_user.id,
            new_provider="google",
            new_provider_id="g_2",
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
        db_session.add_all([active, expired])
        db_session.commit()

        assert client.get(f"/v1/auth/pending-link/{active.id}").status_code == 200
        assert client.get(f"/v1/auth/pending-link/{expired.id}").status_code == 404
        assert client.get("/v1/auth/pending-link/not-a-uuid").status_code == 404

    def test_auth_exchange_is_rate_limited(self, client: TestClient):
        statuses = [client.post("/v1/auth/exchange", json={"code": f"bad-{i}"}).status_code for i in range(21)]
        assert 429 in statuses

    def test_link_provider_json_mode_returns_signed_link_token(self, client: TestClient, test_user: User, auth_header: dict):
        resp = client.post(
            "/v1/auth/link/github?mode=json&web_redirect_uri=http://localhost:3000/auth/callback",
            headers=auth_header,
        )
        assert resp.status_code == 200
        url = resp.json()["authorize_url"]
        qs = parse_qs(urlparse(url).query)
        assert "link_token" in qs
        assert qs["web_redirect_uri"] == ["http://localhost:3000/auth/callback"]
