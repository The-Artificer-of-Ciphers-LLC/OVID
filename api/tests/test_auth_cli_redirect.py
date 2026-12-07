"""Tests for CLI loopback redirect allowlist (R-D2, Phase 5 Plan 05-04)."""

from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from starlette.responses import JSONResponse


def test_loopback_redirect_with_port_is_allowed(client: TestClient) -> None:
    with (
        patch("app.auth.routes._GITHUB_CLIENT_ID", "cid"),
        patch("app.auth.routes.oauth") as mock_oauth,
    ):
        mock_oauth.github.authorize_redirect = AsyncMock(return_value=JSONResponse({"ok": True}))
        resp = client.get("/v1/auth/github/login?web_redirect_uri=http://127.0.0.1:54321/callback")
        assert resp.status_code == 200

        resp2 = client.get("/v1/auth/github/login?web_redirect_uri=http://localhost:54321/callback")
        assert resp2.status_code == 200


def test_non_loopback_unlisted_redirect_is_rejected(client: TestClient) -> None:
    with patch("app.auth.routes._GITHUB_CLIENT_ID", "cid"):
        resp = client.get("/v1/auth/github/login?web_redirect_uri=https://evil.example.com/steal")
        assert resp.status_code == 400
        assert resp.json()["detail"]["error"] == "invalid_redirect_uri"
