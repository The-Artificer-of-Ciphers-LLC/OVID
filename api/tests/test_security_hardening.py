"""Security hardening regression tests for API, auth, SSRF, schemas, and Dockerfile."""

from __future__ import annotations

import uuid
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.auth.crypto import encrypt_secret
from app.auth.indieauth import DiscoveryError, discover_endpoints, resolve_public_ip
from app.auth.mastodon import get_or_register_client, validate_mastodon_domain
from app.auth.routes import _LINK_INTENT_SERIALIZER, _hash_token
from app.models import AuthCode, Disc, MastodonOAuthClient, OAuthState, User
from app.schemas import DiscSubmitRequest, DiscTitlesPatchRequest
from main import app
from tests.conftest import seed_test_disc


def _seed_disc_with_fp(db: Session, fingerprint: str, status: str) -> Disc:
    ids = seed_test_disc(db, status=status)
    disc = db.query(Disc).filter(Disc.id == ids["disc_id"]).one()
    disc.fingerprint = fingerprint
    db.commit()
    db.refresh(disc)
    return disc


def _make_user_with_role(db: Session, role: str) -> tuple[User, dict[str, str]]:
    from app.auth.jwt import create_access_token

    uid = uuid.uuid4()
    user = User(
        id=uid,
        username=f"user_{role}_{uid.hex[:8]}",
        email=f"{role}_{uid.hex[:8]}@example.com",
        display_name=f"{role.title()} User",
        role=role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_access_token(user.id)
    return user, {"Authorization": f"Bearer {token}"}


def _make_stream_client(
    *,
    status_code: int = 200,
    headers: dict[str, str] | None = None,
    chunks: list[bytes] | None = None,
):
    mock_resp = MagicMock()
    mock_resp.status_code = status_code
    mock_resp.headers = headers or {}
    mock_resp.encoding = "utf-8"
    mock_resp.raise_for_status = MagicMock()

    async def _aiter_bytes():
        for c in chunks or [b""]:
            yield c

    mock_resp.aiter_bytes = _aiter_bytes

    stream_cm = MagicMock()
    stream_cm.__aenter__ = AsyncMock(return_value=mock_resp)
    stream_cm.__aexit__ = AsyncMock(return_value=False)

    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.stream = MagicMock(return_value=stream_cm)
    return mock_client


# ---------------------------------------------------------------------------
# 1. SecurityHeadersMiddleware
# ---------------------------------------------------------------------------
class TestSecurityHeadersMiddleware:
    def test_default_security_headers_on_api_routes(self, client: TestClient) -> None:
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.headers["X-Content-Type-Options"] == "nosniff"
        assert resp.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
        assert resp.headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"
        assert resp.headers["Cross-Origin-Opener-Policy"] == "same-origin"
        assert resp.headers["Cross-Origin-Resource-Policy"] == "same-origin"

    def test_auth_routes_preserve_no_referrer(self, client: TestClient) -> None:
        resp = client.post("/v1/auth/logout")
        assert resp.status_code == 200
        assert resp.headers["Referrer-Policy"] == "no-referrer"
        assert resp.headers["X-Content-Type-Options"] == "nosniff"
        assert resp.headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"
        assert resp.headers["Cross-Origin-Opener-Policy"] == "same-origin"
        assert resp.headers["Cross-Origin-Resource-Policy"] == "same-origin"


# ---------------------------------------------------------------------------
# 2. Disc route authorization, dispute state, and query bounds
# ---------------------------------------------------------------------------
class TestDiscRouteHardening:
    @pytest.mark.parametrize("role,expected", [
        ("contributor", 409),
        ("trusted", 409),
        ("editor", 409),
        ("admin", 200),
    ])
    def test_patch_disc_rejected_requires_admin(
        self, client: TestClient, db_session: Session, role: str, expected: int
    ) -> None:
        fp = f"dvd-REJ-{role}"
        _seed_disc_with_fp(db_session, fp, "rejected")
        _, headers = _make_user_with_role(db_session, role)
        resp = client.patch(f"/v1/disc/{fp}", json={"edition_name": "Special"}, headers=headers)
        assert resp.status_code == expected
        if expected == 409:
            assert resp.json()["error"] == "invalid_state"

    @pytest.mark.parametrize("role,expected", [
        ("contributor", 409),
        ("trusted", 409),
        ("editor", 409),
        ("admin", 200),
    ])
    def test_patch_disc_titles_rejected_requires_admin(
        self, client: TestClient, db_session: Session, role: str, expected: int
    ) -> None:
        fp = f"dvd-REJ-T-{role}"
        _seed_disc_with_fp(db_session, fp, "rejected")
        _, headers = _make_user_with_role(db_session, role)
        resp = client.patch(
            f"/v1/disc/{fp}/titles",
            json={"titles": [{"title_index": 1, "display_name": "Main"}]},
            headers=headers,
        )
        assert resp.status_code == expected
        if expected == 409:
            assert resp.json()["error"] == "invalid_state"

    @pytest.mark.parametrize("role,expected", [
        ("contributor", 403),
        ("trusted", 200),
        ("editor", 200),
        ("admin", 200),
    ])
    def test_patch_disc_verified_requires_trusted_or_higher(
        self, client: TestClient, db_session: Session, role: str, expected: int
    ) -> None:
        fp = f"dvd-VER-{role}"
        _seed_disc_with_fp(db_session, fp, "verified")
        _, headers = _make_user_with_role(db_session, role)
        resp = client.patch(f"/v1/disc/{fp}", json={"edition_name": "Updated"}, headers=headers)
        assert resp.status_code == expected
        if expected == 403:
            assert resp.json()["error"] == "forbidden"

    @pytest.mark.parametrize("role,expected", [
        ("contributor", 403),
        ("trusted", 200),
        ("editor", 200),
        ("admin", 200),
    ])
    def test_patch_disc_titles_verified_requires_trusted_or_higher(
        self, client: TestClient, db_session: Session, role: str, expected: int
    ) -> None:
        fp = f"dvd-VER-T-{role}"
        _seed_disc_with_fp(db_session, fp, "verified")
        _, headers = _make_user_with_role(db_session, role)
        resp = client.patch(
            f"/v1/disc/{fp}/titles",
            json={"titles": [{"title_index": 1, "display_name": "Updated"}]},
            headers=headers,
        )
        assert resp.status_code == expected
        if expected == 403:
            assert resp.json()["error"] == "forbidden"

    @pytest.mark.parametrize("status", ["unverified", "disputed"])
    def test_contributor_can_still_edit_unverified_and_disputed_discs(
        self, client: TestClient, db_session: Session, auth_header: dict, status: str
    ) -> None:
        fp = f"dvd-EDIT-{status}"
        _seed_disc_with_fp(db_session, fp, status)
        r1 = client.patch(f"/v1/disc/{fp}", json={"edition_name": "New Ed"}, headers=auth_header)
        assert r1.status_code == 200
        r2 = client.patch(
            f"/v1/disc/{fp}/titles",
            json={"titles": [{"title_index": 1, "display_name": "Feature"}]},
            headers=auth_header,
        )
        assert r2.status_code == 200

    def test_flag_dispute_on_rejected_disc_returns_409(
        self, client: TestClient, db_session: Session, auth_header: dict
    ) -> None:
        _seed_disc_with_fp(db_session, "dvd-REJ-DISP", "rejected")
        resp = client.post(
            "/v1/disc/dvd-REJ-DISP/dispute",
            json={"reason": "Should not dispute rejected"},
            headers=auth_header,
        )
        assert resp.status_code == 409
        assert resp.json()["error"] == "invalid_state"

    def test_list_disputed_discs_bounds(self, client: TestClient) -> None:
        assert client.get("/v1/disc/disputed?limit=0").status_code == 422
        assert client.get("/v1/disc/disputed?limit=201").status_code == 422
        assert client.get("/v1/disc/disputed?offset=-1").status_code == 422
        assert client.get("/v1/disc/disputed?limit=50&offset=0").status_code == 200

    def test_search_routes_bound_q_max_length(self, client: TestClient) -> None:
        too_long = "a" * 201
        assert client.get(f"/v1/search?q={too_long}").status_code == 422
        assert client.get(f"/v1/set?q={too_long}").status_code == 422


# ---------------------------------------------------------------------------
# 3. Schema list length bounds
# ---------------------------------------------------------------------------
class TestSchemaBounds:
    def test_disc_submit_request_bounds(self) -> None:
        base = {
            "fingerprint": "dvd-BOUND-01",
            "format": "DVD",
            "release": {"title": "Test", "content_type": "movie"},
        }
        with pytest.raises(ValidationError):
            DiscSubmitRequest(
                **base,
                fingerprint_aliases=[f"dvd-ALIAS-{i}" for i in range(33)],
            )
        with pytest.raises(ValidationError):
            DiscSubmitRequest(
                **base,
                titles=[{"title_index": i} for i in range(501)],
            )

    def test_disc_titles_patch_request_bounds(self) -> None:
        with pytest.raises(ValidationError):
            DiscTitlesPatchRequest(
                titles=[{"title_index": i} for i in range(501)],
            )


# ---------------------------------------------------------------------------
# 4. SSRF & IPv6 pinning in Mastodon & IndieAuth
# ---------------------------------------------------------------------------
class TestSSRFAndIPv6Hardening:
    @pytest.mark.parametrize(
        "blocked_ip",
        ["100.64.0.1", "0.0.0.0", "127.0.0.1", "169.254.169.254", "10.0.0.1", "::1", "fe80::1"],
    )
    def test_mastodon_and_indieauth_block_non_global_ips(self, blocked_ip: str) -> None:
        with patch(
            "app.auth.mastodon.socket.getaddrinfo",
            return_value=[(2, 1, 6, "", (blocked_ip, 0))],
        ):
            with pytest.raises(ValueError, match="private or restricted"):
                validate_mastodon_domain("evil.example.com")

        with patch(
            "app.auth.indieauth.socket.getaddrinfo",
            return_value=[(2, 1, 6, "", (blocked_ip, 0))],
        ):
            with pytest.raises(DiscoveryError, match="private or restricted"):
                resolve_public_ip("evil.example.com")

    @pytest.mark.anyio
    async def test_mastodon_registration_brackets_ipv6_and_passes_bytes_sni(
        self, db_session: Session
    ) -> None:
        mock_post = AsyncMock(
            return_value=httpx.Response(
                200,
                json={"client_id": "cid", "client_secret": "csec"},
                request=httpx.Request("POST", "https://[2606:4700:4700::1111]/api/v1/apps"),
            )
        )
        with patch("app.auth.mastodon.httpx.AsyncClient.post", mock_post):
            client_row = await get_or_register_client(
                db_session, "ipv6.example.com", pinned_ip="2606:4700:4700::1111"
            )
        assert client_row.client_id == "cid"
        args, kwargs = mock_post.call_args
        assert args[0] == "https://[2606:4700:4700::1111]/api/v1/apps"
        assert kwargs["extensions"]["sni_hostname"] == b"ipv6.example.com"
        assert isinstance(kwargs["extensions"]["sni_hostname"], bytes)

    @pytest.mark.anyio
    async def test_indieauth_caps_response_at_256kib(self) -> None:
        # Place token_endpoint past the 262144-byte cap so it must be ignored
        padding = b"a" * 262200
        html = (
            b'<html><head><link rel="authorization_endpoint" href="https://auth.example.com/auth">'
            + padding
            + b'<link rel="token_endpoint" href="https://auth.example.com/token"></head></html>'
        )
        mock_client = _make_stream_client(chunks=[html[:131072], html[131072:]])
        with (
            patch(
                "app.auth.indieauth.socket.getaddrinfo",
                return_value=[(2, 1, 6, "", ("93.184.216.34", 0))],
            ),
            patch("app.auth.indieauth.httpx.AsyncClient", return_value=mock_client),
        ):
            with pytest.raises(DiscoveryError, match="token_endpoint"):
                await discover_endpoints("https://example.com/")

    @pytest.mark.anyio
    async def test_indieauth_html_parser_ignores_comments(self) -> None:
        html = (
            b'<html><head><!-- <link rel="authorization_endpoint" href="https://evil.example.com/auth"> -->'
            b'<link href="https://auth.example.com/auth" rel="other authorization_endpoint">'
            b'<link rel="token_endpoint" href="https://auth.example.com/token"></head></html>'
        )
        mock_client = _make_stream_client(chunks=[html])
        with (
            patch(
                "app.auth.indieauth.socket.getaddrinfo",
                return_value=[(2, 1, 6, "", ("93.184.216.34", 0))],
            ),
            patch("app.auth.indieauth.httpx.AsyncClient", return_value=mock_client),
        ):
            eps = await discover_endpoints("https://example.com/")
        assert eps["authorization_endpoint"] == "https://auth.example.com/auth"
        assert eps["token_endpoint"] == "https://auth.example.com/token"


# ---------------------------------------------------------------------------
# 5. Auth routes hardening (atomic used_at, state pop, link_token provider)
# ---------------------------------------------------------------------------
class TestAuthRoutesHardening:
    def test_auth_code_exchange_is_single_use(
        self, client: TestClient, db_session: Session, test_user: User
    ) -> None:
        raw_code = "single-use-code-123"
        db_session.add(
            AuthCode(
                code_hash=_hash_token(raw_code),
                user_id=test_user.id,
                expires_at=datetime.now(timezone.utc) + timedelta(seconds=60),
            )
        )
        db_session.commit()

        r1 = client.post("/v1/auth/exchange", json={"code": raw_code})
        assert r1.status_code == 200
        r2 = client.post("/v1/auth/exchange", json={"code": raw_code})
        assert r2.status_code == 401

    def test_apple_oauth_state_is_single_use(
        self, client: TestClient, db_session: Session
    ) -> None:
        raw_state = "apple-state-atomic-1"
        db_session.add(
            OAuthState(
                state_hash=_hash_token(raw_state),
                provider="apple",
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
            )
        )
        db_session.commit()

        fake_resp = httpx.Response(
            200,
            json={"id_token": "fake.jwt.token"},
            request=httpx.Request("POST", "https://appleid.apple.com/auth/token"),
        )
        with (
            patch("app.auth.routes._APPLE_CONFIGURED", True),
            patch("app.auth.routes.generate_apple_client_secret", return_value="sec"),
            patch("app.auth.routes.httpx.AsyncClient.post", AsyncMock(return_value=fake_resp)),
            patch("app.auth.routes.pyjwt.PyJWKClient") as mock_jwks,
            patch(
                "app.auth.routes.pyjwt.decode",
                return_value={"sub": "apple-sub-1", "email": "a@example.com", "email_verified": "true"},
            ),
        ):
            mock_jwks.return_value.get_signing_key_from_jwt.return_value = MagicMock(key="k")
            r1 = client.post("/v1/auth/apple/callback", data={"code": "c1", "state": raw_state})
            assert r1.status_code == 200
            r2 = client.post("/v1/auth/apple/callback", data={"code": "c1", "state": raw_state})
            assert r2.status_code == 401

    def test_link_token_provider_mismatch_rejected(
        self, client: TestClient, test_user: User
    ) -> None:
        gh_token = _LINK_INTENT_SERIALIZER.dumps({"uid": str(test_user.id), "provider": "github"})
        with patch("app.auth.routes._GOOGLE_CLIENT_ID", "gid"):
            resp = client.get(
                f"/v1/auth/google/login?link_token={gh_token}",
                follow_redirects=False,
            )
        assert resp.status_code == 400
        assert resp.json()["detail"]["error"] == "invalid_link_token"

    def test_mastodon_callback_pops_state_before_exchange_and_brackets_ipv6(
        self, client: TestClient, db_session: Session
    ) -> None:
        with ExitStack() as stack:
            stack.enter_context(
                patch(
                    "app.auth.routes.validate_mastodon_domain",
                    return_value=("masto6.example.com", "2606:4700:4700::1111"),
                )
            )
            fake_client = MastodonOAuthClient(
                domain="masto6.example.com",
                client_id="cid",
                client_secret=encrypt_secret("csec"),
            )
            db_session.add(fake_client)
            db_session.commit()
            stack.enter_context(
                patch("app.auth.routes.get_or_register_client", AsyncMock(return_value=fake_client))
            )
            login_resp = client.get(
                "/v1/auth/mastodon/login?domain=masto6.example.com",
                follow_redirects=False,
            )
            assert login_resp.status_code == 307

        from urllib.parse import parse_qs, urlparse

        state = parse_qs(urlparse(login_resp.headers["location"]).query)["state"][0]

        mock_post = AsyncMock(side_effect=httpx.TimeoutException("timeout"))
        with patch("app.auth.routes.httpx.AsyncClient.post", mock_post):
            r1 = client.get(f"/v1/auth/mastodon/callback?code=c&state={state}")
            assert r1.status_code == 504
        # State was popped before token exchange, so replay fails with 401
        r2 = client.get(f"/v1/auth/mastodon/callback?code=c&state={state}")
        assert r2.status_code == 401

        called_url = mock_post.call_args[0][0]
        assert called_url == "https://[2606:4700:4700::1111]/oauth/token"
        assert mock_post.call_args.kwargs["extensions"]["sni_hostname"] == b"masto6.example.com"

    def test_indieauth_callback_pops_state_before_exchange(self, db_session: Session) -> None:
        from main import indieauth_router

        app.include_router(indieauth_router)
        try:
            with TestClient(app) as ia_client:
                with (
                    patch(
                        "app.auth.routes.discover_endpoints",
                        AsyncMock(
                            return_value={
                                "authorization_endpoint": "https://auth.example.com/auth",
                                "token_endpoint": "https://auth.example.com/token",
                            }
                        ),
                    ),
                ):
                    login_resp = ia_client.get(
                        "/v1/auth/indieauth/login?url=https://user.example.com/",
                        follow_redirects=False,
                    )
                assert login_resp.status_code == 307
                from urllib.parse import parse_qs, urlparse

                state = parse_qs(urlparse(login_resp.headers["location"]).query)["state"][0]

                with (
                    patch(
                        "app.auth.routes.build_pinned_request",
                        return_value=(
                            "https://93.184.216.34/token",
                            {"Host": "auth.example.com"},
                            {"sni_hostname": b"auth.example.com"},
                        ),
                    ),
                    patch(
                        "app.auth.routes.httpx.AsyncClient.post",
                        AsyncMock(side_effect=httpx.TimeoutException("timeout")),
                    ),
                ):
                    r1 = ia_client.get(f"/v1/auth/indieauth/callback?code=c&state={state}")
                    assert r1.status_code == 502

                r2 = ia_client.get(f"/v1/auth/indieauth/callback?code=c&state={state}")
                assert r2.status_code == 401
        finally:
            # Remove temporarily added indieauth routes if not originally enabled
            app.router.routes[:] = [
                r for r in app.router.routes if "/indieauth/" not in getattr(r, "path", "")
            ]


# ---------------------------------------------------------------------------
# 6. Dockerfile non-root user
# ---------------------------------------------------------------------------
class TestDockerfileHardening:
    def test_dockerfile_runs_as_non_root_ovid_user(self) -> None:
        dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text()
        assert "useradd --system --uid 1001 --create-home ovid" in dockerfile
        assert "chown -R ovid:ovid /app" in dockerfile
        assert "USER ovid" in dockerfile
