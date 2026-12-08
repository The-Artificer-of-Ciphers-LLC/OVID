"""Direct TMDB v3 REST API helpers (no tmdbv3api dependency)."""

from __future__ import annotations

import os
from typing import Any

import requests

TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_TIMEOUT_SECONDS = 10


class TMDBAuthError(RuntimeError):
    """Raised when TMDB rejects the configured API key or access token (HTTP 401)."""


def has_tmdb_credentials() -> bool:
    """Return True when either TMDB_ACCESS_TOKEN or TMDB_API_KEY is configured."""
    return bool(
        (os.environ.get("TMDB_ACCESS_TOKEN") or "").strip()
        or (os.environ.get("TMDB_API_KEY") or "").strip()
    )


def _tmdb_auth() -> tuple[dict[str, str], dict[str, str]]:
    """Return (headers, query_params) for TMDB v3 requests.

    Supports both TMDB Read Access Tokens (``TMDB_ACCESS_TOKEN`` or a JWT
    value placed in ``TMDB_API_KEY``) via ``Authorization: Bearer`` and
    legacy v3 API keys via ``?api_key=``.
    """
    headers: dict[str, str] = {"Accept": "application/json"}
    access_token = (os.environ.get("TMDB_ACCESS_TOKEN") or "").strip()
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
        return headers, {}

    api_key = (os.environ.get("TMDB_API_KEY") or "").strip()
    if not api_key:
        return headers, {}

    if api_key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {api_key}"
        return headers, {}

    return headers, {"api_key": api_key}


def _tmdb_get(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute a bounded GET against TMDB v3, raising TMDBAuthError on 401."""
    headers, auth_params = _tmdb_auth()
    merged_params = dict(params or {})
    merged_params.update(auth_params)

    resp = requests.get(
        f"{TMDB_BASE_URL}{path}",
        headers=headers,
        params=merged_params,
        timeout=TMDB_TIMEOUT_SECONDS,
    )
    if resp.status_code == 401:
        raise TMDBAuthError(
            "TMDB authentication failed (HTTP 401). "
            "Verify TMDB_ACCESS_TOKEN or TMDB_API_KEY."
        )
    resp.raise_for_status()
    return resp.json()


def search_movies(query: str) -> list[dict]:
    """Search TMDB for movies matching *query* (up to 10 results)."""
    if not has_tmdb_credentials():
        return []

    data = _tmdb_get("/search/movie", {"query": query})
    out: list[dict] = []
    for item in (data.get("results") or [])[:10]:
        release_date = item.get("release_date") or ""
        year = release_date[:4] if len(release_date) >= 4 else ""
        out.append(
            {
                "id": item["id"],
                "title": item.get("title") or "",
                "year": year,
                "overview": item.get("overview") or "",
            }
        )
    return out


def get_movie(tmdb_id: int) -> dict | None:
    """Fetch TMDB movie details (including ``imdb_id``) for *tmdb_id*."""
    if not has_tmdb_credentials():
        return None

    data = _tmdb_get(f"/movie/{tmdb_id}")
    if not data:
        return None
    release_date = data.get("release_date") or ""
    year = release_date[:4] if len(release_date) >= 4 else ""
    return {
        "id": data.get("id", tmdb_id),
        "title": data.get("title") or "",
        "year": year,
        "imdb_id": data.get("imdb_id") or "",
        "overview": data.get("overview") or "",
    }
