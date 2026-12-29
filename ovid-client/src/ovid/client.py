"""OVID API client — wraps GET /v1/disc/{fingerprint} and POST /v1/disc."""

from __future__ import annotations

import os
import time
import urllib.parse
from typing import Any

import click
import requests

from ovid.config import resolve_server_url, resolve_token


class OVIDClient:
    """HTTP wrapper for the OVID disc metadata API.

    Uses ``requests.Session`` for connection reuse and consistent headers.
    """

    def __init__(
        self,
        base_url: str | None = None,
        token: str | None = None,
    ) -> None:
        self.base_url = resolve_server_url(base_url)
        self.token = resolve_token(self.base_url, token)
        self._session = requests.Session()

    def _auth_headers(self) -> dict[str, str]:
        """Return Authorization header if token is set, enforcing HTTPS for external hosts."""
        if not self.token:
            return {}
        parsed = urllib.parse.urlparse(self.base_url)
        if parsed.scheme != "https":
            host = (parsed.hostname or "").lower()
            allowed_http = parsed.scheme == "http" and host in {
                "localhost",
                "127.0.0.1",
                "::1",
                "testserver",
                "test",
            }
            if not allowed_http and os.environ.get("OVID_ALLOW_INSECURE_HTTP") != "1":
                raise click.ClickException(
                    f"Refusing to send Bearer token over insecure {parsed.scheme or 'unknown'}:// "
                    f"to {self.base_url} (set OVID_ALLOW_INSECURE_HTTP=1 to override)"
                )
        return {"Authorization": f"Bearer {self.token}"}

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def lookup(self, fingerprint: str) -> dict | None:
        """GET /v1/disc/{fingerprint}.

        Returns parsed JSON on 200, ``None`` on 404.
        Raises ``click.ClickException`` on other HTTP errors.
        """
        encoded_fp = urllib.parse.quote(fingerprint, safe=":")
        url = f"{self.base_url}/v1/disc/{encoded_fp}"
        resp = self._session.get(url)

        if resp.status_code == 200:
            return resp.json()
        if resp.status_code == 404:
            return None

        self._raise_for_status(resp, "lookup")

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    def me(self) -> dict:
        """GET /v1/auth/me with Bearer token header."""
        headers = self._auth_headers()
        resp = self._session.get(f"{self.base_url}/v1/auth/me", headers=headers)
        if resp.status_code == 200:
            return resp.json()
        self._raise_for_status(resp, "auth/me")

    def exchange_auth_code(self, code: str) -> dict:
        """POST /v1/auth/exchange to trade a one-time code for a JWT + user."""
        resp = self._session.post(f"{self.base_url}/v1/auth/exchange", json={"code": code})
        if resp.status_code == 200:
            return resp.json()
        self._raise_for_status(resp, "auth/exchange")

    def _post_with_retry(self, url: str, payload: dict, headers: dict[str, str]) -> requests.Response:
        """POST with bounded Retry-After backoff on HTTP 429 (max 5 attempts, 300s cap)."""
        max_attempts = 5
        for attempt in range(max_attempts):
            resp = self._session.post(url, json=payload, headers=headers)
            if resp.status_code != 429 or attempt == max_attempts - 1:
                return resp
            raw_after = resp.headers.get("Retry-After", "5")
            try:
                delay = min(300.0, max(1.0, float(raw_after)))
            except ValueError:
                delay = 5.0
            time.sleep(delay)
        return resp  # pragma: no cover

    def submit(self, payload: dict) -> dict:
        """POST /v1/disc with Bearer token header.

        Returns response JSON on 200 (verify/dispute/identify) or 201 (create).
        Raises ``click.ClickException`` on auth/conflict/server errors.
        """
        headers = self._auth_headers()

        url = f"{self.base_url}/v1/disc"
        resp = self._post_with_retry(url, payload, headers)

        if resp.status_code in (200, 201):
            return resp.json()

        self._raise_for_status(resp, "submit")

    def register(self, payload: dict) -> dict:
        """POST /v1/disc/register with Bearer token header.

        Registers an untitled disc fingerprint as ``pending_identification``.
        """
        headers = self._auth_headers()

        url = f"{self.base_url}/v1/disc/register"
        resp = self._post_with_retry(url, payload, headers)

        if resp.status_code in (200, 201):
            return resp.json()

        self._raise_for_status(resp, "register")

    # ------------------------------------------------------------------
    # Sets
    # ------------------------------------------------------------------

    def search_sets(self, query: str, page: int = 1) -> dict | None:
        """Search disc sets by release title or edition name.

        GET /v1/set?q={query}&page={page}

        Returns:
            Parsed JSON response with results, page, total_pages, total_results.
            None if the request failed.
        """
        url = f"{self.base_url}/v1/set"
        resp = self._session.get(url, params={"q": query, "page": page})
        if resp.status_code == 200:
            return resp.json()
        return None

    def create_set(
        self,
        release_id: str,
        edition_name: str | None = None,
        total_discs: int = 1,
    ) -> dict:
        """Create a new disc set.

        POST /v1/set with Bearer token.

        Args:
            release_id: UUID of the release this set belongs to.
            edition_name: Optional edition name (e.g., "Extended Edition").
            total_discs: Number of discs in the set.

        Returns:
            Parsed JSON response with id, release_id, edition_name,
            total_discs, created_at.

        Raises:
            click.ClickException: On HTTP error.
        """
        headers = self._auth_headers()
        url = f"{self.base_url}/v1/set"
        payload: dict[str, str | int] = {
            "release_id": release_id,
            "total_discs": total_discs,
        }
        if edition_name:
            payload["edition_name"] = edition_name
        resp = self._session.post(url, json=payload, headers=headers)
        if resp.status_code == 201:
            return resp.json()
        self._raise_for_status(resp, "create_set")

    def patch_set(
        self,
        set_id: str,
        *,
        edition_name: str | None = None,
        total_discs: int | None = None,
        add_disc_fingerprint: str | None = None,
        disc_number: int | None = None,
    ) -> dict:
        """Update set metadata or link an existing disc via PATCH /v1/set/{set_id}."""
        headers = self._auth_headers()
        encoded_set_id = urllib.parse.quote(set_id, safe="")
        url = f"{self.base_url}/v1/set/{encoded_set_id}"
        payload: dict[str, str | int] = {}
        if edition_name is not None:
            payload["edition_name"] = edition_name
        if total_discs is not None:
            payload["total_discs"] = total_discs
        if add_disc_fingerprint is not None:
            payload["add_disc_fingerprint"] = add_disc_fingerprint
        if disc_number is not None:
            payload["disc_number"] = disc_number

        resp = self._session.patch(url, json=payload, headers=headers)
        if resp.status_code == 200:
            return resp.json()
        self._raise_for_status(resp, "patch_set")

    def patch_disc_titles(
        self,
        fingerprint: str,
        titles: list[dict[str, Any]],
        edit_note: str | None = None,
    ) -> dict:
        """Update title/episode metadata on a disc via PATCH /v1/disc/{fingerprint}/titles."""
        headers = self._auth_headers()
        encoded_fp = urllib.parse.quote(fingerprint, safe=":")
        url = f"{self.base_url}/v1/disc/{encoded_fp}/titles"
        payload: dict[str, Any] = {"titles": titles}
        if edit_note is not None:
            payload["edit_note"] = edit_note

        resp = self._session.patch(url, json=payload, headers=headers)
        if resp.status_code == 200:
            return resp.json()
        self._raise_for_status(resp, "patch_disc_titles")

    # ------------------------------------------------------------------
    # Voting
    # ------------------------------------------------------------------

    def vote_disc(
        self,
        fingerprint: str,
        vote: str,
        rationale: str | None = None,
    ) -> dict[str, Any]:
        """Cast or update a community vote on a disc via POST /v1/disc/{fingerprint}/vote."""
        headers = self._auth_headers()
        encoded_fp = urllib.parse.quote(fingerprint, safe=":")
        url = f"{self.base_url}/v1/disc/{encoded_fp}/vote"
        payload: dict[str, Any] = {"vote": vote}
        if rationale is not None:
            payload["rationale"] = rationale

        resp = self._post_with_retry(url, payload, headers)
        if resp.status_code in (200, 201):
            return resp.json()
        self._raise_for_status(resp, "vote_disc")

    def get_disc_votes(self, fingerprint: str) -> dict[str, Any]:
        """Fetch community vote tally for a disc via GET /v1/disc/{fingerprint}/votes."""
        encoded_fp = urllib.parse.quote(fingerprint, safe=":")
        url = f"{self.base_url}/v1/disc/{encoded_fp}/votes"
        resp = self._session.get(url)
        if resp.status_code == 200:
            return resp.json()
        self._raise_for_status(resp, "get_disc_votes")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _raise_for_status(resp: requests.Response, action: str) -> None:
        """Raise a ``click.ClickException`` with status code and message."""
        try:
            body = resp.json()
            detail = body.get("message") or body.get("error") or resp.text
        except (ValueError, KeyError):
            detail = resp.text

        raise click.ClickException(
            f"API {action} failed ({resp.status_code}): {detail}"
        )
