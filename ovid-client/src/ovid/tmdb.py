"""Direct TMDB v3 REST API helpers (no tmdbv3api dependency)."""

from __future__ import annotations

from dataclasses import dataclass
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


def _title_chapters(title: Any) -> int | None:
    ch = title.get("chapter_count") if isinstance(title, dict) else getattr(title, "chapter_count", None)
    return int(ch) if isinstance(ch, int) else None


def _title_audio_count(title: Any) -> int:
    tracks = title.get("audio_tracks") if isinstance(title, dict) else getattr(title, "audio_tracks", None)
    return len(tracks) if tracks else 0


def _title_clip_names(title: Any) -> list[str]:
    clips = title.get("clip_names") if isinstance(title, dict) else getattr(title, "clip_names", None)
    return [str(c) for c in clips] if clips else []


def _contains_clip_sequence(haystack: list[str], needle: list[str]) -> int | None:
    """Return the start index if *needle* appears as a contiguous slice in *haystack*, else None."""
    if not needle or len(needle) > len(haystack):
        return None
    n = len(needle)
    for idx in range(len(haystack) - n + 1):
        if haystack[idx : idx + n] == needle:
            return idx
    return None


@dataclass
class SeriesLayoutPrefs:
    """Preferred handling of alternate-cut pairs and combined-cut titles across a TV series."""

    alternate_cut_mode: str | None = None  # "same_episode", "drop_alternate", "separate"
    combined_cut_mode: str | None = None  # "combined_duplicate", "drop", "consume"

    def is_empty(self) -> bool:
        """Return True when no layout preferences are set."""
        return self.alternate_cut_mode is None and self.combined_cut_mode is None

    def describe(self) -> str:
        """Return a concise human-readable description of active preferences."""
        parts: list[str] = []
        alt_labels = {
            "same_episode": "alternates: same episode",
            "drop_alternate": "alternates: drop",
            "separate": "alternates: separate",
        }
        comb_labels = {
            "combined_duplicate": "combined: duplicate",
            "drop": "combined: drop",
            "consume": "combined: consume",
        }
        if self.alternate_cut_mode is not None:
            parts.append(alt_labels.get(self.alternate_cut_mode, f"alternates: {self.alternate_cut_mode}"))
        if self.combined_cut_mode is not None:
            parts.append(comb_labels.get(self.combined_cut_mode, f"combined: {self.combined_cut_mode}"))
        return ", ".join(parts) if parts else "default"


_TV_LAYOUT_ALTERNATE_TOKENS: dict[str, str] = {
    "drop-alternates": "drop_alternate",
    "same-episode-alternates": "same_episode",
    "separate-alternates": "separate",
}

_TV_LAYOUT_COMBINED_TOKENS: dict[str, str] = {
    "combined-dup": "combined_duplicate",
    "drop-combined": "drop",
    "consume-combined": "consume",
}


def parse_tv_layout_option(raw: str) -> SeriesLayoutPrefs:
    """Parse a comma-separated ``--tv-layout`` option string into ``SeriesLayoutPrefs``."""
    prefs = SeriesLayoutPrefs()
    if not raw or not raw.strip():
        return prefs
    for part in raw.split(","):
        token = part.strip().lower()
        if not token:
            continue
        if token in _TV_LAYOUT_ALTERNATE_TOKENS:
            prefs.alternate_cut_mode = _TV_LAYOUT_ALTERNATE_TOKENS[token]
        elif token in _TV_LAYOUT_COMBINED_TOKENS:
            prefs.combined_cut_mode = _TV_LAYOUT_COMBINED_TOKENS[token]
        else:
            valid = sorted([*_TV_LAYOUT_ALTERNATE_TOKENS, *_TV_LAYOUT_COMBINED_TOKENS])
            raise ValueError(
                f"Unknown --tv-layout token {token!r}. Valid tokens: {', '.join(valid)}"
            )
    return prefs


def detect_alternate_cut_pairs(
    titles: Sequence[Any],
    *,
    duration_tolerance_secs: float = 3.0,
) -> list[tuple[int, int]]:
    """Pair sorted titles whose duration+chapter cluster has exact size 2.

    Groups titles into connected clusters where any two titles match when
    durations are within ``duration_tolerance_secs`` and chapter counts match
    (when both are present). Only clusters of exact size ``2`` are emitted so
    3+ identical-duration regular episodes are never flagged as alternate cuts.
    """
    sorted_titles = sorted(titles, key=_title_index)
    valid: list[tuple[int, float, int | None]] = []
    for t in sorted_titles:
        dur = _title_duration(t)
        if dur is None or dur <= 0:
            continue
        valid.append((_title_index(t), dur, _title_chapters(t)))

    n = len(valid)
    visited = [False] * n
    pairs: list[tuple[int, int]] = []

    for i in range(n):
        if visited[i]:
            continue
        visited[i] = True
        queue = [i]
        cluster: list[int] = [i]
        while queue:
            cur = queue.pop(0)
            _, dur_a, ch_a = valid[cur]
            for j in range(n):
                if visited[j]:
                    continue
                _, dur_b, ch_b = valid[j]
                if abs(dur_a - dur_b) > duration_tolerance_secs:
                    continue
                if ch_a is not None and ch_b is not None and ch_a != ch_b:
                    continue
                visited[j] = True
                queue.append(j)
                cluster.append(j)
        if len(cluster) == 2:
            idx_a = valid[cluster[0]][0]
            idx_b = valid[cluster[1]][0]
            pairs.append((min(idx_a, idx_b), max(idx_a, idx_b)))
    return pairs


def suggest_episode_mappings(
    titles: Sequence[Any],
    episodes: Sequence[dict[str, Any]],
    season_number: int,
    starting_episode: int = 1,
    *,
    layout_prefs: SeriesLayoutPrefs | None = None,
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
        one_x_min = max(120.0, 0.70 * typical_secs)
        one_x_max = 1.35 * typical_secs
        two_x_min = 1.65 * typical_secs
        two_x_max = 2.35 * typical_secs

        one_x_raw = [
            t for t in sorted_titles
            if (dur := _title_duration(t)) is not None and one_x_min <= dur <= one_x_max
        ]
        one_x_chapters = [ch for t in one_x_raw if (ch := _title_chapters(t)) is not None]
        one_x_audios = [_title_audio_count(t) for t in one_x_raw]
        filter_bonus = (
            bool(one_x_chapters)
            and bool(one_x_audios)
            and statistics.median(one_x_chapters) >= 4
            and statistics.median(one_x_audios) >= 2
        )

        def _is_bonus_structure(t: Any) -> bool:
            if not filter_bonus:
                return False
            ch = _title_chapters(t)
            return ch is not None and ch <= 2 and _title_audio_count(t) <= 1

        one_x_titles = [t for t in one_x_raw if not _is_bonus_structure(t)]
        long_candidates = [
            t for t in sorted_titles
            if (dur := _title_duration(t)) is not None and dur >= two_x_min and not _is_bonus_structure(t)
        ]
    else:
        one_x_titles = [
            t for t in sorted_titles
            if (dur := _title_duration(t)) is not None and dur >= 600.0
        ]
        if not one_x_titles:
            one_x_titles = [
                t for t in sorted_titles
                if (dur := _title_duration(t)) is not None and dur >= 180.0
            ]
        long_candidates = []

    alt_mode = layout_prefs.alternate_cut_mode if layout_prefs is not None else None
    comb_mode = layout_prefs.combined_cut_mode if layout_prefs is not None else None

    # 1. Detect composite titles (Blu-ray clip_names first, then DVD duration+chapter heuristic)
    composite_constituents: dict[int, list[Any]] = {}

    for title in sorted_titles:
        clips_a = _title_clip_names(title)
        if len(clips_a) < 2:
            continue
        dur_a = _title_duration(title)
        matched: list[tuple[int, Any]] = []
        for candidate in one_x_titles:
            if _title_index(candidate) == _title_index(title):
                continue
            clips_b = _title_clip_names(candidate)
            if not clips_b or len(clips_b) >= len(clips_a):
                continue
            dur_b = _title_duration(candidate)
            if dur_a is not None and dur_b is not None and dur_b >= dur_a:
                continue
            pos = _contains_clip_sequence(clips_a, clips_b)
            if pos is not None:
                matched.append((pos, candidate))
        if len(matched) >= 2:
            matched.sort(key=lambda pair: (pair[0], _title_index(pair[1])))
            composite_constituents[_title_index(title)] = [c for _, c in matched]

    if typical_secs is not None and len(one_x_titles) >= 2:
        for title in long_candidates:
            t_idx = _title_index(title)
            if t_idx in composite_constituents:
                continue
            dur_a = _title_duration(title)
            if dur_a is None:
                continue
            ch_a = _title_chapters(title)
            best_slice: list[Any] | None = None
            best_score: tuple[int, float] | None = None
            n_one_x = len(one_x_titles)
            for i in range(n_one_x):
                for j in range(i + 2, n_one_x + 1):
                    slice_t = one_x_titles[i:j]
                    sum_dur = sum(_title_duration(t) or 0.0 for t in slice_t)
                    if not (0.85 * dur_a <= sum_dur <= 1.15 * dur_a):
                        continue
                    if ch_a is not None:
                        slice_chs = [_title_chapters(t) for t in slice_t]
                        if all(c is not None for c in slice_chs):
                            sum_ch = sum(c for c in slice_chs if c is not None)
                            if abs(sum_ch - ch_a) > 3:
                                continue
                    rel_err = abs(sum_dur - dur_a) / dur_a
                    score = (-(j - i), rel_err)
                    if best_score is None or score < best_score:
                        best_score = score
                        best_slice = slice_t
            if best_slice is not None:
                composite_constituents[t_idx] = best_slice

    # 1b. Bonus Features Play-All filter (Blu-ray clip_names containing >= 2 short titles)
    if typical_secs is not None:
        short_titles = [
            t for t in sorted_titles
            if (dur := _title_duration(t)) is not None and 30.0 <= dur < one_x_min and _title_clip_names(t)
        ]
        if short_titles:
            bonus_play_all_indices: set[int] = set()
            for t in [*one_x_titles, *long_candidates]:
                t_idx = _title_index(t)
                if t_idx in composite_constituents or t_idx in bonus_play_all_indices:
                    continue
                clips_a = _title_clip_names(t)
                if len(clips_a) < 2:
                    continue
                dur_a = _title_duration(t)
                matched_shorts: set[int] = set()
                for st in short_titles:
                    st_idx = _title_index(st)
                    if st_idx == t_idx:
                        continue
                    clips_b = _title_clip_names(st)
                    if not clips_b or len(clips_b) >= len(clips_a):
                        continue
                    dur_b = _title_duration(st)
                    if dur_a is not None and dur_b is not None and dur_b >= dur_a:
                        continue
                    if _contains_clip_sequence(clips_a, clips_b) is not None:
                        matched_shorts.add(st_idx)
                        if len(matched_shorts) >= 2:
                            bonus_play_all_indices.add(t_idx)
                            break
            if bonus_play_all_indices:
                one_x_titles = [t for t in one_x_titles if _title_index(t) not in bonus_play_all_indices]
                long_candidates = [t for t in long_candidates if _title_index(t) not in bonus_play_all_indices]

    # 1c. Unpaired duration-outlier filter on twin-paired discs
    twin_pairs = detect_alternate_cut_pairs(one_x_titles)
    if len(twin_pairs) >= 2:
        paired_indices = {idx for pair in twin_pairs for idx in pair}
        paired_durs = [
            dur for t in one_x_titles
            if _title_index(t) in paired_indices and (dur := _title_duration(t)) is not None
        ]
        if paired_durs:
            paired_median = statistics.median(paired_durs)
            low_bound = 0.85 * paired_median
            high_bound = 1.15 * paired_median
            one_x_titles = [
                t for t in one_x_titles
                if _title_index(t) in paired_indices
                or (
                    (dur := _title_duration(t)) is not None
                    and low_bound <= dur <= high_bound
                )
            ]

    # 1d. Apply alternate-cut mode preferences before episode assignment
    alt_by_primary: dict[int, int] = {}
    if alt_mode in ("drop_alternate", "same_episode"):
        alt_pairs = detect_alternate_cut_pairs(one_x_titles)
        alt_indices = {alt_idx for _, alt_idx in alt_pairs}
        if alt_mode == "same_episode":
            alt_by_primary = dict(alt_pairs)
        one_x_titles = [t for t in one_x_titles if _title_index(t) not in alt_indices]

    # 2. Assign sequential episodes to individual (and standalone 2-part) titles FIRST
    individual_playable: list[Any] = [
        t for t in one_x_titles if _title_index(t) not in composite_constituents
    ]
    if typical_secs is not None and comb_mode not in ("drop", "combined_duplicate"):
        for t in long_candidates:
            t_idx = _title_index(t)
            if t_idx in composite_constituents:
                continue
            dur = _title_duration(t)
            if dur is not None and two_x_min <= dur <= two_x_max:
                individual_playable.append(t)
    individual_playable.sort(key=_title_index)

    mappings: list[dict[str, Any]] = []
    mapped_by_idx: dict[int, dict[str, Any]] = {}
    ep_idx = 0
    for title in individual_playable:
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
                dur >= max(1.65 * typical_secs, 0.75 * combined_secs)
                and dur <= min(2.35 * typical_secs, 1.3 * combined_secs)
            ):
                end_ep = next_ep["episode_number"]
                combined_name = f"{ep.get('name') or ''} / {next_ep.get('name') or ''}".strip(" /")
                ep_name = combined_name[:200] or None
                ep_idx += 2
            else:
                ep_idx += 1
        else:
            ep_idx += 1

        mapping = {
            "title_index": _title_index(title),
            "season_number": season_number,
            "episode_number": ep["episode_number"],
            "episode_end_number": end_ep,
            "episode_name": ep_name,
            "tmdb_episode_id": ep.get("tmdb_episode_id"),
            "episode_code": format_episode_code(season_number, ep["episode_number"], end_ep),
        }
        mappings.append(mapping)
        mapped_by_idx[_title_index(title)] = mapping
        if _title_index(title) in alt_by_primary:
            alt_idx = alt_by_primary[_title_index(title)]
            alt_mapping = dict(mapping)
            alt_mapping["title_index"] = alt_idx
            mappings.append(alt_mapping)
            mapped_by_idx[alt_idx] = alt_mapping

    # 3. Annotate composite titles WITHOUT advancing ep_idx
    for t_idx, constituents in composite_constituents.items():
        const_mappings = [
            mapped_by_idx[_title_index(c)]
            for c in constituents
            if _title_index(c) in mapped_by_idx
        ]
        if len(const_mappings) < 2:
            continue
        first_m = const_mappings[0]
        last_m = const_mappings[-1]
        start_ep = first_m["episode_number"]
        end_ep = last_m["episode_end_number"] or last_m["episode_number"]
        title_type = "play_all" if len(const_mappings) >= 3 else "combined_episode"
        if len(const_mappings) == 2:
            ep_name = f"{first_m.get('episode_name') or ''} / {last_m.get('episode_name') or ''}".strip(" /")[:200] or None
        else:
            ep_name = None
        mappings.append(
            {
                "title_index": t_idx,
                "season_number": season_number,
                "episode_number": start_ep,
                "episode_end_number": end_ep,
                "episode_name": ep_name,
                "tmdb_episode_id": first_m.get("tmdb_episode_id"),
                "episode_code": format_episode_code(season_number, start_ep, end_ep),
                "is_composite": True,
                "title_type": title_type,
            }
        )

    if comb_mode == "combined_duplicate" and len(remaining_eps) >= 2:
        ep1 = remaining_eps[0]
        ep2 = remaining_eps[1]
        start_ep = ep1["episode_number"]
        end_ep = ep2["episode_number"]
        combined_name = f"{ep1.get('name') or ''} / {ep2.get('name') or ''}".strip(" /")[:200] or None
        combined_code = format_episode_code(season_number, start_ep, end_ep)
        for t in long_candidates:
            t_idx = _title_index(t)
            if t_idx in composite_constituents or t_idx in mapped_by_idx:
                continue
            mappings.append(
                {
                    "title_index": t_idx,
                    "season_number": season_number,
                    "episode_number": start_ep,
                    "episode_end_number": end_ep,
                    "episode_name": combined_name,
                    "tmdb_episode_id": ep1.get("tmdb_episode_id"),
                    "episode_code": combined_code,
                    "is_composite": True,
                    "title_type": "combined_episode",
                }
            )

    mappings.sort(key=lambda m: m["title_index"])
    return mappings
