"""CLI browser login flow using loopback callback + one-time auth-code exchange (05-04 + D1=A)."""

from __future__ import annotations

import os
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

from ovid.client import OVIDClient
from ovid.config import set_server_token


def run_login(
    *,
    api_url: str | None = None,
    provider: str = "github",
    domain: str | None = None,
    open_browser: bool = True,
    timeout_secs: float = 180.0,
    echo_fn=print,
) -> dict:
    """Run one-shot loopback OAuth login, exchange the code, and persist the token."""
    client = OVIDClient(base_url=api_url)
    parsed_api = urlparse(client.base_url)
    api_host = (parsed_api.hostname or "").lower()
    if parsed_api.scheme != "https":
        is_loopback = parsed_api.scheme == "http" and api_host in {"localhost", "127.0.0.1", "::1"}
        if not is_loopback and os.environ.get("OVID_ALLOW_INSECURE_HTTP") != "1":
            raise ValueError(
                f"Refusing insecure login over {parsed_api.scheme or 'unknown'}:// to {client.base_url}; "
                "use https:// or set OVID_ALLOW_INSECURE_HTTP=1"
            )
    expected_state = secrets.token_urlsafe(16)
    result_box: dict[str, str] = {}
    done = threading.Event()

    class _CallbackHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return  # suppress stderr logging (never log codes/tokens)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            state_vals = qs.get("state", [])
            code_vals = qs.get("code", [])
            err_vals = qs.get("error", [])

            if not state_vals or not secrets.compare_digest(state_vals[0], expected_state):
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"State mismatch. Please retry `ovid login`.")
                result_box["error"] = "state_mismatch"
                done.set()
                return

            if err_vals:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"Authentication error. See terminal.")
                result_box["error"] = err_vals[0]
                done.set()
                return

            if not code_vals:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"Missing authorization code.")
                return

            result_box["code"] = code_vals[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<html><body><h2>OVID login complete</h2><p>You may close this tab.</p></body></html>")
            done.set()

    server = HTTPServer(("127.0.0.1", 0), _CallbackHandler)
    port = server.server_address[1]
    callback_url = f"http://127.0.0.1:{port}/callback?{urlencode({'state': expected_state})}"

    params: dict[str, str] = {"web_redirect_uri": callback_url}
    if domain:
        params["domain"] = domain
    auth_url = f"{client.base_url}/v1/auth/{provider}/login?{urlencode(params)}"

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        echo_fn(f"Open this URL in your browser to log in:\n  {auth_url}")
        if open_browser:
            webbrowser.open(auth_url)

        if not done.wait(timeout=timeout_secs):
            raise TimeoutError("Timed out waiting for browser login callback.")
        if "error" in result_box:
            raise RuntimeError(f"Login failed: {result_box['error']}")
        code = result_box.get("code")
        if not code:
            raise RuntimeError("No authorization code received.")

        exchanged = client.exchange_auth_code(code)
        token = exchanged["token"]
        user = exchanged.get("user", {})
        username = user.get("username")
        cfg_path = set_server_token(client.base_url, token, username=username)
        return {"server": client.base_url, "user": user, "config_path": str(cfg_path)}
    finally:
        server.shutdown()
        server.server_close()
