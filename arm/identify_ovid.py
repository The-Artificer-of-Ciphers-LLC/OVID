"""OVID lookup wrapper for ARM (Automatic Ripping Machine).

Standalone script that ARM's identify.py can import.  Takes a disc mount
path, fingerprints the disc via the ovid-client library, queries the OVID
API with a hard 5-second timeout, and returns a structured result dict on
hit or ``None`` on miss/error.

**Contract:** this module never raises — every failure path logs to stderr
and returns ``None`` so ARM's ripping pipeline is never blocked by OVID.

Usage (imported)::

    from arm.identify_ovid import lookup_ovid
    result = lookup_ovid("/mnt/dev/sr0")
    if result:
        print(result["title"], result["year"])

Usage (standalone)::

    python -m arm.identify_ovid /mnt/dev/sr0
"""

from __future__ import annotations

import json
import logging
import os
import stat
import sys
import tempfile
import urllib.parse
from typing import Any

import requests

logger = logging.getLogger("arm.identify_ovid")

# If no handler is attached, add a stderr handler so ARM log capture
# picks up OVID messages even when the root logger isn't configured.
if not logger.handlers:
    _handler = logging.StreamHandler(sys.stderr)
    _handler.setFormatter(
        logging.Formatter("%(asctime)s [%(name)s] %(levelname)s: %(message)s")
    )
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)

# Hard timeout for all OVID API calls — ARM must never block on OVID.
_TIMEOUT_SECONDS = 5


# ------------------------------------------------------------------
# BD vs DVD detection (mirrors ovid.cli._is_bd_path)
# ------------------------------------------------------------------

def _is_bd_path(path: str) -> bool:
    """Return True if *path* contains a BDMV subdirectory."""
    if not os.path.isdir(path):
        return False
    basename = os.path.basename(os.path.normpath(path))
    if basename.upper() == "BDMV":
        return True
    try:
        for entry in os.listdir(path):
            if entry.upper() == "BDMV" and os.path.isdir(
                os.path.join(path, entry)
            ):
                return True
    except OSError:
        pass
    return False


# ------------------------------------------------------------------
# Fingerprinting
# ------------------------------------------------------------------

def fingerprint_disc_with_identity(disc_path: str) -> tuple[str, list[str]]:
    """Fingerprint a disc at *disc_path*, returning the primary fingerprint
    string plus any alias fingerprint strings the parse discovered.

    Detects BD vs DVD automatically. Raises on failure (caller catches).

    Returns:
        A ``(primary_fingerprint, [alias_fingerprint, ...])`` tuple. The
        alias list is empty when the disc's ``_identity_set`` is ``None``
        or has no aliases (e.g. libdvdread unavailable at read time).
    """
    if _is_bd_path(disc_path):
        from ovid.bd_disc import BDDisc

        disc = BDDisc.from_path(disc_path)
    else:
        from ovid.disc import Disc

        disc = Disc.from_path(disc_path)

    identity_set = getattr(disc, "_identity_set", None)
    aliases = (
        [alias.fingerprint for alias in identity_set.aliases]
        if identity_set is not None
        else []
    )
    return disc.fingerprint, aliases


def fingerprint_disc(disc_path: str) -> str:
    """Fingerprint a disc at *disc_path*, returning the fingerprint string.

    Detects BD vs DVD automatically. Raises on failure (caller catches).

    Thin backward-compatible wrapper over
    :func:`fingerprint_disc_with_identity` — existing callers (e.g.
    :func:`lookup_ovid`) that only need the primary fingerprint string are
    unaffected.
    """
    return fingerprint_disc_with_identity(disc_path)[0]


# ------------------------------------------------------------------
# OVID API lookup (with timeout)
# ------------------------------------------------------------------

def _lookup_api(fingerprint: str, api_url: str) -> dict[str, Any] | None:
    """GET /v1/disc/{fingerprint} with a hard timeout.

    Returns parsed JSON on 200, ``None`` on 404 or any error.
    """
    encoded_fp = urllib.parse.quote(fingerprint, safe="")
    url = f"{api_url.rstrip('/')}/v1/disc/{encoded_fp}"
    resp = requests.get(url, timeout=_TIMEOUT_SECONDS)

    if resp.status_code == 200:
        return resp.json()
    if resp.status_code == 404:
        return None

    logger.warning(
        "OVID API returned HTTP %d for fingerprint %s",
        resp.status_code,
        fingerprint,
    )
    return None


# ------------------------------------------------------------------
# Result extraction
# ------------------------------------------------------------------

def format_episode_code(
    season_number: int,
    episode_number: int,
    episode_end_number: int | None = None,
) -> str:
    """Format a season/episode pair (or multi-part range) as ``S01E01`` or ``S01E01-E02``."""
    base = f"S{season_number:02d}E{episode_number:02d}"
    if episode_end_number is not None and episode_end_number > episode_number:
        return f"{base}-E{episode_end_number:02d}"
    return base


def _extract_result(fingerprint: str, data: dict[str, Any]) -> dict[str, Any]:
    """Pull the fields ARM cares about from the OVID API response.

    Uses safe ``.get()`` everywhere — partial data is fine.
    """
    release = data.get("release") or {}
    raw_titles = data.get("titles") or []

    standalone_covered: set[tuple[int, int]] = set()
    for title in raw_titles:
        if title.get("title_type") in ("play_all", "combined_episode"):
            continue
        s = title.get("season_number")
        e = title.get("episode_number")
        if s is not None and e is not None:
            e_end = title.get("episode_end_number")
            end = e_end if isinstance(e_end, int) and e_end >= e else e
            for ep_num in range(e, end + 1):
                standalone_covered.add((s, ep_num))

    episodes: list[dict[str, Any]] = []
    for title in raw_titles:
        season_number = title.get("season_number")
        episode_number = title.get("episode_number")
        if season_number is not None and episode_number is not None:
            episode_end_number = title.get("episode_end_number")
            if title.get("title_type") in ("play_all", "combined_episode"):
                end = (
                    episode_end_number
                    if isinstance(episode_end_number, int) and episode_end_number >= episode_number
                    else episode_number
                )
                if all(
                    (season_number, ep_num) in standalone_covered
                    for ep_num in range(episode_number, end + 1)
                ):
                    continue
            episodes.append(
                {
                    "title_index": title.get("title_index"),
                    "season_number": season_number,
                    "episode_number": episode_number,
                    "episode_end_number": episode_end_number,
                    "episode_name": title.get("episode_name"),
                    "episode_code": format_episode_code(
                        season_number, episode_number, episode_end_number
                    ),
                    "tmdb_episode_id": title.get("tmdb_episode_id"),
                    "duration_secs": title.get("duration_secs"),
                }
            )
    episodes.sort(
        key=lambda ep: ep["title_index"] if ep["title_index"] is not None else 0
    )

    _NON_EXTRA_TYPES = ("episode", "combined_episode", "play_all", "main_feature")
    extras: list[dict[str, Any]] = []
    for title in raw_titles:
        season_number = title.get("season_number")
        episode_number = title.get("episode_number")
        if season_number is not None and episode_number is not None:
            continue
        title_type = title.get("title_type") or ""
        display_name = title.get("display_name")
        if title_type in _NON_EXTRA_TYPES:
            continue
        if display_name or title_type:
            extras.append(
                {
                    "title_index": title.get("title_index"),
                    "display_name": display_name,
                    "title_type": title_type,
                    "duration_secs": title.get("duration_secs"),
                }
            )
    extras.sort(
        key=lambda ex: ex["title_index"] if ex["title_index"] is not None else 0
    )

    disc_format = data.get("format")
    fmt_lower = (disc_format or "").lower()
    content_type = release.get("content_type")
    arm_video_type = (
        "series" if (content_type == "tv_series" or bool(episodes)) else "movie"
    )
    arm_disctype = "bluray" if ("blu" in fmt_lower or "uhd" in fmt_lower) else "dvd"

    return {
        "fingerprint": fingerprint,
        "title": release.get("title"),
        "year": release.get("year"),
        "imdb_id": release.get("imdb_id"),
        "tmdb_id": release.get("tmdb_id"),
        "confidence": data.get("confidence"),
        "video_type": disc_format,
        "disc_format": disc_format,
        "content_type": content_type,
        "arm_video_type": arm_video_type,
        "arm_disctype": arm_disctype,
        "edition_name": data.get("edition_name"),
        "disc_number": data.get("disc_number"),
        "total_discs": data.get("total_discs"),
        "disc_set": data.get("disc_set"),
        "episodes": episodes,
        "extras": extras,
    }


# ------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------

def lookup_ovid(
    disc_path: str,
    api_url: str = "http://api:8000",
) -> dict[str, Any] | None:
    """Fingerprint a disc and look it up against the OVID API.

    Args:
        disc_path: Mount point of the disc (e.g. ``/mnt/dev/sr0``).
        api_url:   Base URL of the OVID API (default ``http://api:8000``
                   for the Docker-internal network).

    Returns:
        A dict with ``fingerprint``, ``title``, ``year``, ``imdb_id``,
        ``tmdb_id``, ``confidence``, ``video_type``, and ``episodes`` on a hit.
        ``None`` on a miss or any error.
    """
    # ── Step 1: Fingerprint ──────────────────────────────────────────
    try:
        fingerprint = fingerprint_disc(disc_path)
    except FileNotFoundError as exc:
        logger.info("OVID fingerprint skipped (not found): %s", exc)
        return None
    except (ValueError, OSError) as exc:
        logger.warning("OVID fingerprint failed: %s", exc)
        return None
    except Exception as exc:  # noqa: BLE001
        logger.warning("OVID fingerprint unexpected error: %s", exc)
        return None

    logger.info("OVID fingerprint: %s", fingerprint)

    # ── Step 2: API lookup ───────────────────────────────────────────
    try:
        data = _lookup_api(fingerprint, api_url)
    except requests.exceptions.Timeout:
        logger.warning(
            "OVID lookup timed out after %ds for %s",
            _TIMEOUT_SECONDS,
            fingerprint,
        )
        return None
    except requests.exceptions.ConnectionError:
        logger.warning("OVID API unreachable at %s", api_url)
        return None
    except Exception as exc:  # noqa: BLE001
        logger.warning("OVID lookup unexpected error: %s", exc)
        return None

    if data is None:
        logger.info("OVID lookup: no match for %s", fingerprint)
        return None

    result = _extract_result(fingerprint, data)
    logger.info(
        "OVID lookup: %s → %s (%s) [%s]",
        fingerprint,
        result.get("title"),
        result.get("year"),
        result.get("confidence"),
    )
    return result


# ------------------------------------------------------------------
# Auto-submit on miss
# ------------------------------------------------------------------

def _is_safe_token_url(api_url: str) -> bool:
    """Return True if *api_url* is HTTPS, loopback, single-label Docker host, or explicitly allowed."""
    parsed = urllib.parse.urlparse(api_url)
    if parsed.scheme == "https":
        return True
    if parsed.scheme != "http":
        return False
    if os.environ.get("OVID_ALLOW_INSECURE_HTTP") == "1":
        return True
    host = (parsed.hostname or "").lower()
    if host in {"localhost", "127.0.0.1", "::1"}:
        return True
    # Allow single-label Docker service hostnames (e.g. "api", "ovid", "ovid-prod-api")
    return bool(host) and "." not in host and ":" not in host


def _get_api_token() -> str:
    """Resolve the OVID API bearer token from env or .ovid_token file."""
    token = os.environ.get("OVID_API_TOKEN", "")
    if token:
        return token
    for path in ("/home/arm/ovid/.ovid_token",):
        try:
            st = os.stat(path)
            if st.st_mode & 0o077:
                logger.warning(
                    "OVID token file %s has overly permissive mode %04o; expected 0600",
                    path,
                    stat.S_IMODE(st.st_mode),
                )
            with open(path) as f:
                token = f.read().strip()
            if token:
                return token
        except OSError:
            continue
    return ""


def submit_to_ovid(
    fingerprint: str,
    disc_format: str,
    disc_label: str | None = None,
    fingerprint_aliases: list[str] | None = None,
    api_url: str = "http://ovid-prod-api:8000",
) -> bool:
    """Register a disc fingerprint with OVID after a miss.

    Called after ARM's original identify runs.  Only submits the fingerprint
    and format — no release metadata.  The disc is created with status
    ``pending_identification``; a human attaches title/year via the web UI.

    Requires ``OVID_API_TOKEN`` environment variable or
    ``/home/arm/ovid/.ovid_token`` file with a valid JWT.

    Args:
        fingerprint_aliases: Additional Disc Identity strings discovered
            for the same physical disc (e.g. a demoted ``dvd1-*`` value
            alongside a ``dvdread1-*`` primary). Mirrors
            ``ovid.submission.build_submit_payload``'s convention — omitted
            from the payload entirely when ``None`` or empty, never sent as
            an empty list.

    Returns:
        True if registration succeeded (HTTP 201 or 409), False otherwise.
    """
    token = _get_api_token()
    if not token:
        logger.info("OVID auto-register skipped — no OVID_API_TOKEN or .ovid_token")
        return False

    if not fingerprint:
        logger.info("OVID register skipped — no fingerprint")
        return False

    # Map ARM's disctype to OVID format (preserving backwards-compatible dvd/bluray)
    if disc_format and "uhd" in disc_format.lower():
        fmt = "UHD"
    elif disc_format and "blu" in disc_format.lower():
        fmt = "bluray"
    else:
        fmt = "dvd"

    payload = {
        "fingerprint": fingerprint,
        "format": fmt,
        "disc_label": disc_label or "",
    }
    if fingerprint_aliases:
        payload["fingerprint_aliases"] = fingerprint_aliases

    if not _is_safe_token_url(api_url):
        logger.warning(
            "Refusing to send Bearer token over insecure HTTP to %s "
            "(set OVID_ALLOW_INSECURE_HTTP=1 to override)",
            api_url,
        )
        return False

    headers = {"Authorization": f"Bearer {token}"}
    url = f"{api_url.rstrip('/')}/v1/disc/register"
    try:
        resp = requests.post(
            url, json=payload, headers=headers, timeout=_TIMEOUT_SECONDS
        )
    except requests.exceptions.Timeout:
        logger.warning("OVID register timed out after %ds", _TIMEOUT_SECONDS)
        return False
    except requests.exceptions.ConnectionError:
        logger.warning("OVID API unreachable at %s for register", api_url)
        return False
    except Exception as exc:  # noqa: BLE001
        logger.warning("OVID register unexpected error: %s", exc)
        return False

    if resp.status_code == 201:
        logger.info(
            "OVID register: %s — fingerprint recorded, pending identification",
            fingerprint,
        )
        return True

    if resp.status_code == 409:
        logger.info("OVID register: %s already exists (409)", fingerprint)
        return True

    logger.warning(
        "OVID register failed: HTTP %d for %s — %s",
        resp.status_code,
        fingerprint,
        resp.text[:200] if resp.text else "(no body)",
    )
    return False


def _coerce_optional_int(value: Any) -> int | None:
    """Best-effort conversion of *value* to int, returning None if invalid."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        text = str(value).strip()
        return int(text) if text else None
    except (TypeError, ValueError):
        return None


def capture_disc_snapshot(disc_path: str) -> dict[str, Any] | None:
    """Capture normalized structure, identity set, and fingerprint JSON before unmount.

    Never raises — returns ``None`` if *disc_path* is empty or disc parsing fails.
    """
    if not disc_path:
        return None
    try:
        from ovid.cli import _disc_identity_set, _open_disc
        from ovid.disc_structure import normalize_disc_structure, to_fingerprint_json

        disc = _open_disc(disc_path)
        structure = normalize_disc_structure(disc)
        identity_set = _disc_identity_set(disc)
        fingerprint_json = to_fingerprint_json(structure, identity_set)
        return {
            "structure": structure,
            "identity_set": identity_set,
            "fingerprint_json": fingerprint_json,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("OVID disc snapshot capture failed for %s: %s", disc_path, exc)
        return None


def submit_full_to_ovid(
    disc_path: str,
    *,
    title: str,
    year: int | str | None,
    imdb_id: str = "",
    tmdb_id: int | None = None,
    content_type: str = "movie",
    edition_name: str | None = None,
    disc_number: int = 1,
    total_discs: int = 1,
    api_url: str = "http://ovid-prod-api:8000",
    disc_snapshot: dict[str, Any] | None = None,
) -> bool:
    """Fingerprint, normalize, and submit full disc metadata to ``POST /v1/disc``.

    Never raises — logs and returns ``True`` on HTTP 200/201/409, ``False`` otherwise.
    """
    token = _get_api_token()
    if not token:
        logger.info("OVID full submit skipped — no OVID_API_TOKEN or .ovid_token")
        return False

    try:
        from ovid.submission import ContributorMetadata, build_submit_payload

        if disc_snapshot is not None and disc_snapshot.get("structure") is not None:
            structure = disc_snapshot["structure"]
            identity_set = disc_snapshot.get("identity_set")
        else:
            from ovid.cli import _disc_identity_set, _open_disc
            from ovid.disc_structure import normalize_disc_structure

            disc = _open_disc(disc_path)
            structure = normalize_disc_structure(disc)
            identity_set = _disc_identity_set(disc)
        metadata = ContributorMetadata(
            title=title,
            year=_coerce_optional_int(year),
            tmdb_id=_coerce_optional_int(tmdb_id),
            imdb_id=imdb_id or "",
            edition_name=edition_name,
            disc_number=disc_number,
            total_discs=total_discs,
            content_type=content_type or "movie",
        )
        payload = build_submit_payload(structure, metadata, identity_set=identity_set)
    except Exception as exc:  # noqa: BLE001
        logger.warning("OVID full submit failed during disc normalization: %s", exc)
        return False

    if not _is_safe_token_url(api_url):
        logger.warning(
            "Refusing to send Bearer token over insecure HTTP to %s "
            "(set OVID_ALLOW_INSECURE_HTTP=1 to override)",
            api_url,
        )
        return False

    headers = {"Authorization": f"Bearer {token}"}
    url = f"{api_url.rstrip('/')}/v1/disc"
    try:
        resp = requests.post(
            url, json=payload, headers=headers, timeout=_TIMEOUT_SECONDS
        )
    except requests.exceptions.Timeout:
        logger.warning("OVID full submit timed out after %ds", _TIMEOUT_SECONDS)
        return False
    except requests.exceptions.ConnectionError:
        logger.warning("OVID API unreachable at %s for full submit", api_url)
        return False
    except Exception as exc:  # noqa: BLE001
        logger.warning("OVID full submit unexpected error: %s", exc)
        return False

    if resp.status_code in (200, 201, 409):
        logger.info(
            "OVID full submit: %s (HTTP %d)",
            payload.get("fingerprint", "unknown"),
            resp.status_code,
        )
        return True

    logger.warning(
        "OVID full submit failed: HTTP %d — %s",
        resp.status_code,
        resp.text[:200] if resp.text else "(no body)",
    )
    return False


def save_ovid_manifest(
    result: dict[str, Any],
    *,
    state_dir: str | None = None,
    job_id: Any = None,
) -> str | None:
    """Atomically write an OVID manifest JSON file for post-rip hooks.

    Writes ``ovid_manifest_<job_id or fingerprint>.json`` into *state_dir*
    (defaulting to ``$OVID_STATE_DIR`` or ``/home/arm/ovid/state``).
    Never raises — returns the written file path on success or ``None``.
    """
    try:
        target_dir = state_dir or os.environ.get(
            "OVID_STATE_DIR", "/home/arm/ovid/state"
        )
        os.makedirs(target_dir, exist_ok=True)
        ident = job_id if job_id is not None and str(job_id) != "" else result.get("fingerprint") or "unknown"
        safe_ident = str(ident).replace("/", "_").replace("\\", "_")
        manifest_path = os.path.join(target_dir, f"ovid_manifest_{safe_ident}.json")

        manifest_data = {
            "fingerprint": result.get("fingerprint"),
            "title": result.get("title"),
            "year": result.get("year"),
            "imdb_id": result.get("imdb_id"),
            "tmdb_id": result.get("tmdb_id"),
            "content_type": result.get("content_type"),
            "arm_video_type": result.get("arm_video_type"),
            "arm_disctype": result.get("arm_disctype"),
            "edition_name": result.get("edition_name"),
            "disc_number": result.get("disc_number"),
            "total_discs": result.get("total_discs"),
            "disc_set": result.get("disc_set"),
            "episodes": result.get("episodes") or [],
            "extras": result.get("extras") or [],
        }

        fd, tmp_path = tempfile.mkstemp(
            prefix=".ovid_manifest_", suffix=".tmp", dir=target_dir
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(manifest_data, f, indent=2)
            os.replace(tmp_path, manifest_path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        return manifest_path
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to save OVID manifest: %s", exc)
        return None


# ------------------------------------------------------------------
# Standalone entry point
# ------------------------------------------------------------------

if __name__ == "__main__":
    import json

    if len(sys.argv) < 2:
        print("Usage: python -m arm.identify_ovid <disc_path> [api_url]", file=sys.stderr)
        sys.exit(1)

    path = sys.argv[1]
    url = sys.argv[2] if len(sys.argv) > 2 else "http://api:8000"
    r = lookup_ovid(path, url)
    print(json.dumps(r))
