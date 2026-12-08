"""D-04: the verified-email merge OFFER must 302-redirect the browser back to
the web app instead of dead-ending on raw 409 JSON on the API host.

Covers WEBUI-04 / D-04:
- with a `web_redirect_uri` in session, `finalize_auth`'s merge-offer branch
  returns a 302 whose `Location` carries `error=email_conflict` +
  `pending_link_id=<id>`, mirroring the existing success-path redirect.
- that `Location` NEVER carries `token` or `existing_user_id` (ME-02
  enumeration guard — ``resolve_auth``'s ``PendingAccountLink`` offer must
  never leak the matched account's identity to the browser).
- with NO `web_redirect_uri` in session, the merge offer still returns the
  existing enumeration-safe 409 JSON (non-browser/API callers keep working).

Drives the scenario through the real HTTP surface (`/v1/auth/google/login` +
`/v1/auth/google/callback`) rather than calling `resolve_auth` directly, so
the assertions exercise `finalize_auth`'s actual redirect-building code path —
not just the pure resolver already covered by ``test_auth_merge.py``.
"""

import uuid

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import PendingAccountLink, User, UserOAuthLink


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _seed_owner(db_session: Session) -> User:
    """Seed an existing GitHub-linked user with a verified email — the account
    a NEW provider's verified-email match will collide against (the exact
    resolve_auth merge-offer trigger, see api/app/auth/merge.py)."""
    owner = User(
        username="owner",
        email="shared@example.com",
        display_name="Owner",
        email_verified=True,
        role="contributor",
    )
    db_session.add(owner)
    db_session.flush()
    db_session.add(UserOAuthLink(user_id=owner.id, provider="github", provider_id="gh_owner"))
    db_session.commit()
    db_session.refresh(owner)
    return owner


def _register_google_if_needed():
    """Mirror test_auth_google.py's registration guard so `oauth.google` exists
    to be patched (GOOGLE_CLIENT_ID is unset in the test environment)."""
    from app.auth.routes import oauth

    if "google" not in oauth._registry:
        oauth.register(name="google", client_id="test")


def _mock_google_callback_oauth(email: str, sub: str) -> MagicMock:
    """A mock google oauth client whose callback resolves a PROVIDER-VERIFIED
    email — the merge-offer trigger."""
    mock = MagicMock()
    mock.authorize_access_token = AsyncMock(
        return_value={
            "access_token": "google_access_token",
            "userinfo": {
                "sub": sub,
                "email": email,
                "email_verified": True,
                "name": "Same Person",
            },
        }
    )
    return mock


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
class TestMergeOfferRedirect:
    def test_merge_offer_redirects_and_is_enumeration_safe(
        self, client: TestClient, db_session: Session
    ):
        owner = _seed_owner(db_session)

        # Step 1: store web_redirect_uri in session via login (mocked authorize_redirect,
        # mirrors TestWebRedirectUri in test_auth_github.py).
        from starlette.responses import JSONResponse

        mock_login_oauth = MagicMock()
        mock_login_oauth.google.authorize_redirect = AsyncMock(
            return_value=JSONResponse(content={"ok": True})
        )
        with patch("app.auth.routes.oauth", mock_login_oauth), patch(
            "app.auth.routes._GOOGLE_CLIENT_ID", "google_test_client_id"
        ):
            login_resp = client.get(
                "/v1/auth/google/login?web_redirect_uri=http://localhost:3000/auth/callback"
            )
        assert login_resp.status_code == 200

        # Step 2: callback with a VERIFIED email matching the seeded owner.
        _register_google_if_needed()
        mock_cb_oauth = _mock_google_callback_oauth(email="shared@example.com", sub="google.new")
        with patch("app.auth.routes._GOOGLE_CLIENT_ID", "google_test_client_id"), patch(
            "app.auth.routes.oauth.google", mock_cb_oauth
        ):
            resp = client.get("/v1/auth/google/callback?code=abc", follow_redirects=False)

        # (1) 302 back to the web app with error=email_conflict + a real pending_link_id.
        assert resp.status_code == 302
        location = resp.headers["location"]
        assert location.startswith("http://localhost:3000/auth/callback?")

        parsed = urlparse(location)
        qs = parse_qs(parsed.query)
        assert qs.get("error") == ["email_conflict"]
        pending_ids = qs.get("pending_link_id")
        assert pending_ids and pending_ids[0]

        # (2) ME-02: the redirect NEVER carries a token or the internal existing_user_id.
        assert "token" not in qs
        assert "existing_user_id" not in qs

        # The pending link row genuinely exists and targets the seeded owner.
        pending = (
            db_session.query(PendingAccountLink)
            .filter(PendingAccountLink.id == uuid.UUID(pending_ids[0]))
            .first()
        )
        assert pending is not None
        assert str(pending.existing_user_id) == str(owner.id)
        assert pending.new_provider == "google"
        assert pending.new_provider_id == "google.new"

    def test_merge_offer_without_web_redirect_uri_returns_409_json(
        self, client: TestClient, db_session: Session
    ):
        """(3) No web_redirect_uri in session (non-browser/API caller) → the
        existing enumeration-safe 409 JSON fallback, unchanged."""
        _seed_owner(db_session)

        _register_google_if_needed()
        mock_cb_oauth = _mock_google_callback_oauth(email="shared@example.com", sub="google.new2")
        with patch("app.auth.routes._GOOGLE_CLIENT_ID", "google_test_client_id"), patch(
            "app.auth.routes.oauth.google", mock_cb_oauth
        ):
            resp = client.get("/v1/auth/google/callback?code=abc")

        assert resp.status_code == 409
        data = resp.json()
        assert data["error"] == "email_conflict"
        assert data["pending_link_id"]
        assert "existing_user_id" not in data
        assert "token" not in data

    def test_already_linked_with_web_redirect_uri_redirects_to_callback(
        self, client: TestClient, db_session: Session
    ):
        """Browser link flow hitting ProviderAlreadyLinkedError redirects 302 to
        web_redirect_uri?error=already_linked instead of raw 400 JSON."""
        from starlette.responses import JSONResponse
        from app.auth.jwt import create_access_token

        owner = _seed_owner(db_session)
        db_session.add(UserOAuthLink(user_id=owner.id, provider="google", provider_id="google.taken"))
        linker = User(
            username="linker",
            email="linker@example.com",
            display_name="Linker",
            email_verified=True,
            role="contributor",
        )
        db_session.add(linker)
        db_session.commit()
        db_session.refresh(linker)

        _register_google_if_needed()
        mock_login_oauth = MagicMock()
        mock_login_oauth.google.authorize_redirect = AsyncMock(
            return_value=JSONResponse(content={"ok": True})
        )
        token = create_access_token(linker.id)
        with patch("app.auth.routes.oauth", mock_login_oauth), patch(
            "app.auth.routes._GOOGLE_CLIENT_ID", "google_test_client_id"
        ):
            link_resp = client.post(
                "/v1/auth/link/google?mode=json&web_redirect_uri=http://localhost:3000/auth/callback",
                headers={"Authorization": f"Bearer {token}"},
            )
        assert link_resp.status_code == 200
        # Follow the returned login_url (or call /login with web_redirect_uri) so session stores web_redirect_uri
        login_url = link_resp.json()["authorize_url"]
        parsed_login = urlparse(login_url)
        with patch("app.auth.routes.oauth", mock_login_oauth), patch(
            "app.auth.routes._GOOGLE_CLIENT_ID", "google_test_client_id"
        ):
            client.get(f"{parsed_login.path}?{parsed_login.query}")

        mock_cb_oauth = _mock_google_callback_oauth(email="shared@example.com", sub="google.taken")
        with patch("app.auth.routes._GOOGLE_CLIENT_ID", "google_test_client_id"), patch(
            "app.auth.routes.oauth.google", mock_cb_oauth
        ):
            resp = client.get("/v1/auth/google/callback?code=abc", follow_redirects=False)

        assert resp.status_code == 303
        location = resp.headers["location"]
        assert location.startswith("http://localhost:3000/auth/callback?")
        qs = parse_qs(urlparse(location).query)
        assert qs == {"error": ["already_linked"]}


class TestSafariAuthHardening:
    """Middleware no-cache/prefetch guard + browser OAuth error redirects."""

    def test_auth_routes_emit_no_cache_and_privacy_headers(self, client: TestClient):
        resp = client.get("/v1/auth/github/login", follow_redirects=False)
        assert resp.status_code in (302, 501)
        assert resp.headers["cache-control"] == "no-store, no-cache, max-age=0, must-revalidate"
        assert resp.headers["pragma"] == "no-cache"
        assert resp.headers["x-robots-tag"] == "noindex, nofollow, noarchive"
        assert resp.headers["referrer-policy"] == "no-referrer"

    @pytest.mark.parametrize(
        "header_name,header_val",
        [
            ("Sec-Purpose", "prefetch"),
            ("Purpose", "preview"),
        ],
    )
    def test_prefetch_or_preview_on_auth_callback_returns_204(
        self, client: TestClient, header_name: str, header_val: str
    ):
        resp = client.get(
            "/v1/auth/github/callback?code=stale&state=bad",
            headers={header_name: header_val},
            follow_redirects=False,
        )
        assert resp.status_code == 204
        assert resp.headers["cache-control"] == "no-store, no-cache, max-age=0, must-revalidate"
        assert resp.headers["x-robots-tag"] == "noindex, nofollow, noarchive"

    def test_browser_github_callback_oauth_error_redirects_303_while_json_gets_401(
        self, client: TestClient
    ):
        from authlib.integrations.starlette_client import OAuthError

        mock_oauth = MagicMock()
        mock_oauth.github.authorize_access_token = AsyncMock(
            side_effect=OAuthError(error="mismatching_state")
        )

        with patch("app.auth.routes._GITHUB_CLIENT_ID", "gh_test_id"), patch(
            "app.auth.routes.oauth", mock_oauth
        ):
            browser_resp = client.get(
                "/v1/auth/github/callback?code=stale&state=bad",
                headers={"Accept": "text/html"},
                follow_redirects=False,
            )
            api_resp = client.get(
                "/v1/auth/github/callback?code=stale&state=bad",
                headers={"Accept": "application/json"},
                follow_redirects=False,
            )

        assert browser_resp.status_code == 303
        assert browser_resp.headers["location"] == "http://localhost:3000/auth/callback?error=auth_failed"
        assert browser_resp.headers["cache-control"] == "no-store, no-cache, max-age=0, must-revalidate"

        assert api_resp.status_code == 401
        assert api_resp.json()["detail"]["error"] == "auth_failed"
