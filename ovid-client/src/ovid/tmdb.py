"""Direct TMDB v3 REST API helpers (no tmdbv3api dependency)."""

from __future__ import annotations

import difflib
import os
import re
import statistics
from typing import Any, Sequence

import requests

from ovid.submission import format_episode_code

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


_TMDB_STOPWORDS = frozenset(
    {"i", "the", "a", "an", "of", "in", "and", "to", "for", "heart", "my", "on", "at", "is", "it"}
)
_DISC_NOISE_RE = re.compile(
    r"\b(dvd|blu-?ray|uhd|4k|widescreen|full\s*screen|season\s+\d+|disc\s+\d+)\b",
    re.IGNORECASE,
)
_DIRECT_REF_RE = re.compile(
    r"^(?:(movie|tv):(\d+)|https?://(?:www\.)?themoviedb\.org/(movie|tv)/(\d+)(?:[-/].*)?)$",
    re.IGNORECASE,
)


def _parse_direct_tmdb_ref(query: str) -> tuple[str, int] | None:
    m = _DIRECT_REF_RE.match(query.strip())
    if not m:
        return None
    kind = (m.group(1) or m.group(3)).lower()
    tid = int(m.group(2) or m.group(4))
    return kind, tid


def _normalize_tmdb_query(query: str) -> str:
    cleaned = query.replace("♥", " heart ").replace("&", " and ")
    cleaned = _DISC_NOISE_RE.sub(" ", cleaned)
    cleaned = re.sub(r"[:\-–—·.,!?/()]+", " ", cleaned)
    cleaned = " ".join(cleaned.split())
    return cleaned or query.strip()


def _relaxed_subqueries(query: str, primary_query: str) -> list[str]:
    candidates: list[str] = []
    if ":" in query:
        for part in query.split(":"):
            norm = _normalize_tmdb_query(part)
            if norm:
                candidates.append(norm)

    tokens = [t for t in _normalize_tmdb_query(query).split() if t.lower() not in _TMDB_STOPWORDS]
    if tokens:
        candidates.append(" ".join(tokens))
        for tok in sorted(tokens, key=len, reverse=True):
            if len(tok) >= 3:
                candidates.append(tok)

    seen = {primary_query.lower()}
    out: list[str] = []
    for c in candidates:
        low = c.lower()
        if low and low not in seen:
            seen.add(low)
            out.append(c)
        if len(out) >= 3:
            break
    return out


def _token_overlap(query: str, title: str) -> float:
    q_tokens = set(_normalize_tmdb_query(query).lower().split())
    t_tokens = set(_normalize_tmdb_query(title).lower().split())
    if not q_tokens:
        return 0.0
    return len(q_tokens & t_tokens) / len(q_tokens)


def _score_tmdb_result(query: str, title: str, orig_index: int) -> tuple[float, float, int]:
    q_norm = _normalize_tmdb_query(query).lower()
    t_norm = _normalize_tmdb_query(title).lower()
    overlap = _token_overlap(query, title)
    exact_sub = 1.0 if q_norm and q_norm in t_norm else 0.0
    sim = difflib.SequenceMatcher(None, q_norm, t_norm).ratio() if q_norm and t_norm else 0.0
    return (exact_sub, overlap, sim, -orig_index)


def _parse_tmdb_search_items(items: list[dict[str, Any]]) -> list[dict]:
    out: list[dict] = []
    for item in items:
        media_type = item.get("media_type") or "movie"
        if media_type not in ("movie", "tv"):
            continue
        if media_type == "tv":
            title = item.get("name") or item.get("original_name") or ""
            date_str = item.get("first_air_date") or ""
        else:
            title = item.get("title") or item.get("original_title") or ""
            date_str = item.get("release_date") or ""
        year = date_str[:4] if len(date_str) >= 4 else ""
        out.append(
            {
                "id": item["id"],
                "title": title,
                "year": year,
                "overview": item.get("overview") or "",
                "media_type": media_type,
            }
        )
    return out


def search_movies(query: str) -> list[dict]:
    """Search TMDB (movies & TV) with partial-query fallback and re-ranking."""
    if not has_tmdb_credentials():
        return []

    direct = _parse_direct_tmdb_ref(query)
    if direct is not None:
        kind, tid = direct
        item = get_tv(tid) if kind == "tv" else get_movie(tid)
        return [item] if item else []

    primary_query = _normalize_tmdb_query(query)
    if not primary_query:
        return []

    data = _tmdb_get("/search/multi", {"query": primary_query})
    candidates = _parse_tmdb_search_items(data.get("results") or [])

    best_overlap = max((_token_overlap(query, c["title"]) for c in candidates), default=0.0)
    if len(candidates) < 5 or best_overlap < 0.6:
        for subq in _relaxed_subqueries(query, primary_query):
            sub_data = _tmdb_get("/search/multi", {"query": subq})
            candidates.extend(_parse_tmdb_search_items(sub_data.get("results") or []))

    deduped: list[dict] = []
    seen_keys: set[tuple[str, int]] = set()
    for c in candidates:
        key = (c.get("media_type", "movie"), c["id"])
        if key not in seen_keys:
            seen_keys.add(key)
            deduped.append(c)

    ranked = sorted(
        enumerate(deduped),
        key=lambda pair: _score_tmdb_result(query, pair[1]["title"], pair[0]),
        reverse=True,
    )
    return [item for _, item in ranked[:10]]


search_media = search_movies


def get_movie(tmdb_id: int) -> dict | None:
    """Fetch TMDB movie details (including ``imdb_id``) for *tmdb_id*."""
    if not has_tmdb_credentials():
        return None

    try:
        data = _tmdb_get(f"/movie/{tmdb_id}")
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            return None
        raise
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


def get_tv(tmdb_id: int) -> dict | None:
    """Fetch TMDB TV series details (including external ``imdb_id``) for *tmdb_id*."""
    if not has_tmdb_credentials():
        return None

    try:
        data = _tmdb_get(f"/tv/{tmdb_id}")
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            return None
        raise
    if not data:
        return None
    first_air = data.get("first_air_date") or ""
    year = first_air[:4] if len(first_air) >= 4 else ""
    imdb_id = ""
    try:
        ext = _tmdb_get(f"/tv/{tmdb_id}/external_ids")
        imdb_id = ext.get("imdb_id") or ""
    except Exception:
        imdb_id = ""
    return {
        "id": data.get("id", tmdb_id),
        "title": data.get("name") or "",
        "year": year,
        "imdb_id": imdb_id,
        "overview": data.get("overview") or "",
        "media_type": "tv",
    }


def get_tv_season(tmdb_id: int, season_number: int) -> list[dict[str, Any]]:
    """Fetch TMDB TV season episodes for *tmdb_id* and *season_number*."""
    if not has_tmdb_credentials():
        return []

    try:
        data = _tmdb_get(f"/tv/{tmdb_id}/season/{season_number}")
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            return []
        raise
    if not data:
        return []

    episodes: list[dict[str, Any]] = []
    for raw in data.get("episodes") or []:
        ep_num = raw.get("episode_number")
        if not isinstance(ep_num, int) or ep_num < 1:
            continue
        raw_runtime = raw.get("runtime")
        runtime = int(raw_runtime) if isinstance(raw_runtime, (int, float)) and raw_runtime > 0 else None
        raw_id = raw.get("id")
        tmdb_ep_id = int(raw_id) if isinstance(raw_id, int) and raw_id >= 1 else None
        episodes.append(
            {
                "episode_number": ep_num,
                "name": (raw.get("name") or "").strip(),
                "runtime": runtime,
                "tmdb_episode_id": tmdb_ep_id,
            }
        )
    episodes.sort(key=lambda ep: ep["episode_number"])
    return episodes


def _title_index(title: Any) -> int:
    return title["title_index"] if isinstance(title, dict) else title.title_index


def _title_duration(title: Any) -> float | None:
    dur = title.get("duration_secs") if isinstance(title, dict) else title.duration_secs
    if dur is None:
        return None
    return float(dur)


def suggest_episode_mappings(
    titles: Sequence[Any],
    episodes: Sequence[dict[str, Any]],
    season_number: int,
    starting_episode: int = 1,
) -> list[dict[str, Any]]:
    """Suggest duration-assisted episode mappings for playable disc titles."""
    remaining_eps = sorted(
        (ep for ep in episodes if isinstance(ep.get("episode_number"), int) and ep["episode_number"] >= starting_episode),
        key=lambda ep: ep["episode_number"],
    )
    if not titles or not remaining_eps:
        return []

    runtimes_secs = [
        float(ep["runtime"]) * 60.0
        for ep in remaining_eps
        if isinstance(ep.get("runtime"), (int, float)) and ep["runtime"] > 0
    ]
    if not runtimes_secs:
        runtimes_secs = [
            float(ep["runtime"]) * 60.0
            for ep in episodes
            if isinstance(ep.get("runtime"), (int, float)) and ep["runtime"] > 0
        ]
    typical_secs: float | None = statistics.median(runtimes_secs) if runtimes_secs else None

    sorted_titles = sorted(titles, key=_title_index)
    if typical_secs is not None:
        min_secs = max(120.0, 0.55 * typical_secs)
        max_secs = 2.55 * typical_secs
        playable = [
            t for t in sorted_titles
            if (dur := _title_duration(t)) is not None and min_secs <= dur <= max_secs
        ]
    else:
        playable = [
            t for t in sorted_titles
            if (dur := _title_duration(t)) is not None and dur >= 600.0
        ]
        if not playable:
            playable = [
                t for t in sorted_titles
                if (dur := _title_duration(t)) is not None and dur >= 180.0
            ]

    mappings: list[dict[str, Any]] = []
    ep_idx = 0
    for title in playable:
        if ep_idx >= len(remaining_eps):
            break
        ep = remaining_eps[ep_idx]
        dur = _title_duration(title)
        end_ep: int | None = None
        ep_name: str | None = (ep.get("name") or "")[:200] or None

        if typical_secs is not None and dur is not None and ep_idx + 1 < len(remaining_eps):
            next_ep = remaining_eps[ep_idx + 1]
            ep_secs = float(ep["runtime"]) * 60.0 if ep.get("runtime") else typical_secs
            next_secs = float(next_ep["runtime"]) * 60.0 if next_ep.get("runtime") else typical_secs
            combined_secs = ep_secs + next_secs
            if (
                dur >= max(1.6 * typical_secs, 0.75 * combined_secs)
                and dur <= min(2.55 * typical_secs, 1.3 * combined_secs)
            ):
                end_ep = next_ep["episode_number"]
                combined_name = f"{ep.get('name') or ''} / {next_ep.get('name') or ''}".strip(" /")
                ep_name = combined_name[:200] or None
                ep_idx += 2
            else:
                ep_idx += 1
        else:
            ep_idx += 1

        mappings.append(
            {
                "title_index": _title_index(title),
                "season_number": season_number,
                "episode_number": ep["episode_number"],
                "episode_end_number": end_ep,
                "episode_name": ep_name,
                "tmdb_episode_id": ep.get("tmdb_episode_id"),
                "episode_code": format_episode_code(season_number, ep["episode_number"], end_ep),
            }
        )
    return mappings
