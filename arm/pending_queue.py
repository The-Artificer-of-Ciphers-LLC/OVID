"""Local JSON queue for unknown discs encountered during unattended ARM ripping.

Stores disc structure snapshots (best-effort ``to_fingerprint_json``) alongside
ARM's OMDB/TMDB guess in ``$OVID_STATE_DIR/pending.json`` (default
``/home/arm/ovid/state/pending.json``) so contributors can review and submit
unknown discs later.

**Contract:** public functions never raise on I/O or parsing errors.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("arm.pending_queue")

_DEFAULT_STATE_DIR = "/home/arm/ovid/state"
_QUEUE_FILENAME = "pending.json"


def _queue_path(state_dir: str | None = None) -> tuple[str, str]:
    target_dir = state_dir or os.environ.get("OVID_STATE_DIR", _DEFAULT_STATE_DIR)
    return target_dir, os.path.join(target_dir, _QUEUE_FILENAME)


def _write_queue_atomic(target_dir: str, queue_path: str, entries: list[dict[str, Any]]) -> None:
    os.makedirs(target_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        prefix=".pending_", suffix=".tmp", dir=target_dir
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(entries, f, indent=2)
        os.replace(tmp_path, queue_path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _capture_fingerprint_json(disc_path: str) -> dict[str, Any] | None:
    if not disc_path:
        return None
    try:
        from ovid.cli import _disc_identity_set, _open_disc
        from ovid.disc_structure import normalize_disc_structure, to_fingerprint_json

        disc = _open_disc(disc_path)
        structure = normalize_disc_structure(disc)
        identity_set = _disc_identity_set(disc)
        return to_fingerprint_json(structure, identity_set)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not capture fingerprint JSON for %s: %s", disc_path, exc)
        return None


def load_pending_discs(state_dir: str | None = None) -> list[dict[str, Any]]:
    """Load all pending disc entries from ``pending.json``.

    Returns an empty list if the file does not exist or cannot be parsed.
    """
    _, queue_path = _queue_path(state_dir)
    try:
        with open(queue_path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        return []
    except FileNotFoundError:
        return []
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to load pending queue %s: %s", queue_path, exc)
        return []


def record_pending_disc(
    disc_path: str,
    *,
    fingerprint: str,
    fingerprint_aliases: list[str] | None = None,
    disc_format: str = "",
    disc_label: str = "",
    arm_title: str = "",
    arm_year: str = "",
    arm_imdb_id: str = "",
    arm_video_type: str = "",
    state_dir: str | None = None,
    fingerprint_json: dict[str, Any] | None = None,
) -> bool:
    """Record or update an unknown disc in the local pending queue.

    Deduplicates entries by ``fingerprint``. Never raises.
    """
    if not fingerprint:
        return False

    try:
        target_dir, queue_path = _queue_path(state_dir)
        entries = load_pending_discs(state_dir=target_dir)
        resolved_fp_json = (
            fingerprint_json
            if fingerprint_json is not None
            else _capture_fingerprint_json(disc_path)
        )

        entry: dict[str, Any] = {
            "fingerprint": fingerprint,
            "fingerprint_aliases": list(fingerprint_aliases or []),
            "disc_format": disc_format or "",
            "disc_label": disc_label or "",
            "disc_path": disc_path or "",
            "arm_title": arm_title or "",
            "arm_year": str(arm_year) if arm_year else "",
            "arm_imdb_id": arm_imdb_id or "",
            "arm_video_type": arm_video_type or "",
            "fingerprint_json": resolved_fp_json,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }

        updated = False
        for idx, existing in enumerate(entries):
            if existing.get("fingerprint") == fingerprint:
                entries[idx] = entry
                updated = True
                break
        if not updated:
            entries.append(entry)

        _write_queue_atomic(target_dir, queue_path, entries)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to record pending disc %s: %s", fingerprint, exc)
        return False


def remove_pending_disc(fingerprint: str, state_dir: str | None = None) -> bool:
    """Remove a disc entry matching *fingerprint* from the pending queue.

    Returns ``True`` if an entry was removed, ``False`` if not found or on error.
    """
    if not fingerprint:
        return False

    try:
        target_dir, queue_path = _queue_path(state_dir)
        entries = load_pending_discs(state_dir=target_dir)
        filtered = [e for e in entries if e.get("fingerprint") != fingerprint]
        if len(filtered) == len(entries):
            return False
        _write_queue_atomic(target_dir, queue_path, filtered)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to remove pending disc %s: %s", fingerprint, exc)
        return False
