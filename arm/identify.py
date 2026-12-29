# Volume-mounted overlay for ARM's identify.py — adds OVID fingerprint lookup
# before ARM's standard metadata lookup (OMDB/TMDB).
#
# This file is bind-mounted into the ARM container at:
#   /opt/arm/arm/ripper/identify.py
#
# It imports the OVID lookup wrapper (identify_ovid.py, mounted alongside it),
# runs the OVID check, and if it gets a high/medium-confidence hit, populates
# the ARM job directly.  Otherwise, it delegates to the original ARM identify
# functions via a backup-path import.
#
# The original identify.py is renamed to identify_original.py by the entrypoint
# wrapper so this shim can import it without circular conflicts.
#
# CRITICAL: ARM's main.py (line ~94) calls `identify.identify(job)`.
# This module MUST export `identify(job)` as its main entry point.

from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import subprocess
import sys
from typing import Any

logger = logging.getLogger("arm.identify")

# ---------------------------------------------------------------------------
# Import the OVID lookup helper (mounted alongside this file)
# ---------------------------------------------------------------------------

try:
    from arm.ripper.identify_ovid import (
        capture_disc_snapshot,
        lookup_ovid,
        fingerprint_disc,
        fingerprint_disc_with_identity,
        submit_to_ovid,
        submit_full_to_ovid,
        save_ovid_manifest,
    )
except ImportError:
    try:
        from arm.identify_ovid import (  # type: ignore[no-redef]
            capture_disc_snapshot,
            lookup_ovid,
            fingerprint_disc,
            fingerprint_disc_with_identity,
            submit_to_ovid,
            submit_full_to_ovid,
            save_ovid_manifest,
        )
    except ImportError:
        try:
            from ovid_arm.identify_ovid import (  # type: ignore[no-redef]
                capture_disc_snapshot,
                lookup_ovid,
                fingerprint_disc,
                fingerprint_disc_with_identity,
                submit_to_ovid,
                submit_full_to_ovid,
                save_ovid_manifest,
            )
        except ImportError:
            try:
                from identify_ovid import (  # type: ignore[no-redef]
                    capture_disc_snapshot,
                    lookup_ovid,
                    fingerprint_disc,
                    fingerprint_disc_with_identity,
                    submit_to_ovid,
                    submit_full_to_ovid,
                    save_ovid_manifest,
                )
            except ImportError:
                logger.warning("identify_ovid module not found — OVID lookup disabled")
                capture_disc_snapshot = None  # type: ignore[assignment]
                lookup_ovid = None  # type: ignore[assignment]
                fingerprint_disc = None  # type: ignore[assignment]
                fingerprint_disc_with_identity = None  # type: ignore[assignment]
                submit_to_ovid = None  # type: ignore[assignment]
                submit_full_to_ovid = None  # type: ignore[assignment]
                save_ovid_manifest = None  # type: ignore[assignment]

try:
    from arm.ripper.pending_queue import record_pending_disc
except ImportError:
    try:
        from arm.pending_queue import record_pending_disc  # type: ignore[no-redef]
    except ImportError:
        try:
            from ovid_arm.pending_queue import record_pending_disc  # type: ignore[no-redef]
        except ImportError:
            try:
                from pending_queue import record_pending_disc  # type: ignore[no-redef]
            except ImportError:
                record_pending_disc = None  # type: ignore[assignment]

# ---------------------------------------------------------------------------
# Import original ARM identify module from the backup copy
# ---------------------------------------------------------------------------

_original_module = None


def _load_original() -> Any:
    """Lazily load the original ARM identify module (identify_original.py)."""
    global _original_module
    if _original_module is not None:
        return _original_module

    # The entrypoint wrapper copies the original identify.py to
    # identify_original.py before this overlay is activated.
    original_path = os.path.join(os.path.dirname(__file__), "identify_original.py")

    if os.path.isfile(original_path):
        spec = importlib.util.spec_from_file_location(
            "arm.ripper.identify_original", original_path
        )
        if spec and spec.loader:
            mod = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(mod)
            except Exception as exc:  # noqa: BLE001
                # identify_original.py imports ARM-only runtime dependencies
                # (pydvdid, arm.config, arm.ripper.utils, arm.ui) that are
                # only present inside the actual ARM container — not in this
                # repo's local/test/CI environment. Degrade gracefully rather
                # than crashing this module's own import at load time; the
                # existing `if original and hasattr(...)` guard in identify()
                # already handles a None original by logging and continuing
                # with the ARM job unmodified.
                logger.warning(
                    "Original identify.py at %s failed to load: %s — "
                    "delegation will fall back to the unmodified job",
                    original_path,
                    exc,
                )
                return None
            _original_module = mod
            return mod

    logger.warning(
        "Original identify.py not found at %s — delegation will fail", original_path
    )
    return None


# ---------------------------------------------------------------------------
# OVID hook
# ---------------------------------------------------------------------------


def _try_ovid(job: Any, disc_path: str) -> tuple[bool, str | None, list[str]]:
    """Attempt an OVID fingerprint lookup for the disc at *disc_path*.

    On a high/medium-confidence hit, populates ``job.title``, ``job.year``,
    ``job.video_type``, sets ``job.hasnicetitle = True``, and returns
    ``(True, fingerprint, [])``.

    On miss, returns ``(False, fingerprint, aliases)`` so the caller can
    submit — with every known Disc Identity string for this physical disc,
    not just the primary — after ARM fills in OMDB metadata.

    On fingerprint failure, returns ``(False, None, [])``.
    """
    if lookup_ovid is None:
        return False, None, []

    api_url = os.environ.get("OVID_API_URL", "http://api:8000")

    try:
        result = lookup_ovid(disc_path, api_url=api_url)
    except Exception:  # noqa: BLE001
        logger.warning("OVID lookup raised unexpectedly — falling back to OMDB")
        return False, None, []

    if result is None:
        # Miss — but we still want the fingerprint (and any known alias
        # Disc Identity strings) for post-identify submit. lookup_ovid
        # returns None on miss, but it logged the fingerprint.
        # Re-fingerprint to capture the values (fast — already parsed).
        fp, aliases = None, []
        if fingerprint_disc_with_identity is not None:
            try:
                fp, aliases = fingerprint_disc_with_identity(disc_path)
            except Exception:  # noqa: BLE001
                pass
        logger.info("OVID miss, falling back to OMDB")
        return False, fp, aliases

    confidence = result.get("confidence")
    if confidence not in ("high", "medium"):
        logger.info(
            "OVID match confidence too low (%s), falling back to OMDB", confidence
        )
        return False, result.get("fingerprint"), []

    # Populate the ARM job from OVID data
    if result.get("title"):
        job.title = result["title"]
        job.title_auto = result["title"]
    if result.get("year"):
        year_str = str(result["year"])
        job.year = year_str
        job.year_auto = year_str

    arm_video_type = result.get("arm_video_type")
    if not arm_video_type:
        if result.get("video_type") in ("movie", "series"):
            arm_video_type = result["video_type"]
        else:
            arm_video_type = "series" if result.get("episodes") else "movie"
    job.video_type = arm_video_type
    job.video_type_auto = arm_video_type

    if result.get("imdb_id"):
        job.imdb_id = result["imdb_id"]
        job.imdb_id_auto = result["imdb_id"]

    if not getattr(job, "disctype", None) or getattr(job, "disctype", None) == "unknown":
        job.disctype = result.get("arm_disctype", "dvd")

    # Tell ARM the disc has a nice title so it skips fuzzy matching
    job.hasnicetitle = True

    if save_ovid_manifest is not None:
        try:
            save_ovid_manifest(result, job_id=getattr(job, "job_id", None))
        except Exception:  # noqa: BLE001
            pass

    try:
        from arm.ui import db  # type: ignore[import-not-found]

        db.session.commit()
    except Exception:  # noqa: BLE001
        pass

    logger.info("OVID lookup: %s", result.get("fingerprint", "unknown"))
    return True, result.get("fingerprint"), []


# ---------------------------------------------------------------------------
# Public API — identify(job) is what ARM's main.py calls
# ---------------------------------------------------------------------------


def _ensure_mounted(job: Any, retries: int = 6, retry_delay: float = 2.0) -> bool:
    """Mount the disc at job.mountpoint if not already mounted.

    ARM's original identify() does this too, but we need the disc
    filesystem visible *before* OVID fingerprinting so we can read
    VIDEO_TS (DVD) or BDMV (Blu-ray) structures.

    Optical drives take several seconds to spin up after disc insertion.
    We retry the mount + findmnt verification up to *retries* times with
    *retry_delay* seconds between attempts.  ARM's identify code explicitly
    documents that ``mount`` can return 0 yet fail to mount the drive —
    so we always verify with ``findmnt -M`` as ARM does.

    Returns True if the disc is confirmed mounted after this call.
    """
    import time

    mountpoint = getattr(job, "mountpoint", "")
    if not mountpoint:
        return False

    # Already mounted? Verify with findmnt (not just os.path.ismount —
    # that checks filesystem device IDs, which can be unreliable here).
    if subprocess.run(["findmnt", "-M", mountpoint], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0:
        logger.info("OVID: disc already mounted at %s", mountpoint)
        return True

    # Create mountpoint directory if needed
    if not os.path.exists(mountpoint):
        try:
            os.makedirs(mountpoint)
        except OSError as exc:
            logger.warning("OVID: could not create mountpoint %s: %s", mountpoint, exc)
            return False

    for attempt in range(1, retries + 1):
        mount_rc = subprocess.run(["mount", mountpoint], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode
        findmnt_rc = subprocess.run(["findmnt", "-M", mountpoint], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode

        if findmnt_rc == 0:
            logger.info(
                "OVID: pre-mount of %s succeeded (attempt %d/%d)",
                mountpoint,
                attempt,
                retries,
            )
            return True

        logger.info(
            "OVID: pre-mount attempt %d/%d failed (mount_rc=%d, findmnt_rc=%d) — "
            "disc may still be spinning up, retrying in %.0fs",
            attempt,
            retries,
            mount_rc,
            findmnt_rc,
            retry_delay,
        )
        time.sleep(retry_delay)

    logger.warning(
        "OVID: pre-mount of %s failed after %d attempts — skipping OVID fingerprint",
        mountpoint,
        retries,
    )
    return False


def identify(job: Any) -> Any:
    """Identify a disc, trying OVID first then falling back to ARM's original.

    This is the main entry point. ARM's main.py calls ``identify.identify(job)``
    at line ~94. The job object carries all disc metadata ARM needs.

    Strategy:
    1. Mount the disc so OVID can read VIDEO_TS / BDMV.
    2. Fingerprint and look up in OVID API.
    3. On hit: populate the job and return (skip OMDB entirely).
    4. On miss: delegate to ARM's original identify (OMDB fills title/year).
    5. After ARM identify: submit fingerprint + OMDB metadata to OVID API
       so the *next* insert of the same disc gets a hit.
    """
    # ── Guard: OVID can be disabled via environment variable ──────────
    ovid_enabled = os.environ.get("OVID_ENABLED", "true").lower() != "false"
    ovid_fingerprint = None
    ovid_fingerprint_aliases: list[str] = []
    disc_snapshot: dict[str, Any] | None = None

    if ovid_enabled:
        # ARM mounts discs at job.mountpoint (e.g. /mnt/dev/sr0)
        disc_path = getattr(job, "mountpoint", "") or getattr(job, "devpath", "")
        if disc_path:
            # Ensure disc is mounted so OVID can read VIDEO_TS / BDMV.
            # Only attempt fingerprinting if mount succeeds — avoids
            # wasting time on an empty directory (which produces misleading
            # "No VIDEO_TS directory found" errors instead of the real cause).
            if _ensure_mounted(job):
                hit, ovid_fingerprint, ovid_fingerprint_aliases = _try_ovid(
                    job, disc_path
                )
                if hit:
                    # OVID populated the job — skip OMDB entirely
                    return job
                if ovid_fingerprint and capture_disc_snapshot is not None:
                    # Capture disc structure before original.identify() unmounts the drive.
                    try:
                        disc_snapshot = capture_disc_snapshot(disc_path)
                    except Exception:  # noqa: BLE001
                        logger.warning(
                            "OVID disc snapshot capture raised unexpectedly — ignoring"
                        )

    # ── Delegate to original ARM identify ─────────────────────────────
    original = _load_original()
    if original and hasattr(original, "identify"):
        result = original.identify(job)
    else:
        logger.error(
            "Cannot delegate to original identify — ARM's original module "
            "is not available.  Job will continue with whatever metadata is set."
        )
        result = job

    # ── Post-identify: submit or queue fingerprint on miss ─────────
    if ovid_enabled and ovid_fingerprint:
        disc_path = getattr(job, "mountpoint", "") or getattr(job, "devpath", "")
        disc_format = getattr(job, "disctype", "") or ""
        disc_label = getattr(job, "label", "") or ""
        submit_mode = (
            os.environ.get("OVID_SUBMIT_MODE", "register").strip().lower()
            or "register"
        )
        api_url = os.environ.get("OVID_API_URL", "http://ovid-prod-api:8000")

        full_ok = False
        if submit_mode == "off":
            pass
        elif submit_mode == "auto":
            if (
                submit_full_to_ovid is not None
                and getattr(job, "hasnicetitle", False)
                and getattr(job, "title", None)
                and getattr(job, "imdb_id", None)
            ):
                try:
                    content_type = (
                        "tv_series"
                        if getattr(job, "video_type", "") == "series"
                        else "movie"
                    )
                    full_kwargs: dict[str, Any] = {
                        "title": job.title,
                        "year": getattr(job, "year", None),
                        "imdb_id": job.imdb_id,
                        "content_type": content_type,
                        "api_url": api_url,
                    }
                    if disc_snapshot is not None:
                        full_kwargs["disc_snapshot"] = disc_snapshot
                    full_ok = bool(submit_full_to_ovid(disc_path, **full_kwargs))
                except Exception:  # noqa: BLE001
                    logger.warning(
                        "OVID full submit raised unexpectedly — falling back to register"
                    )
            if not full_ok and submit_to_ovid is not None:
                try:
                    submit_to_ovid(
                        fingerprint=ovid_fingerprint,
                        disc_format=disc_format,
                        disc_label=disc_label,
                        fingerprint_aliases=ovid_fingerprint_aliases,
                        api_url=api_url,
                    )
                except Exception:  # noqa: BLE001
                    logger.warning("OVID auto-register raised unexpectedly — ignoring")
        else:
            # Default "register" mode
            if submit_to_ovid is not None:
                try:
                    submit_to_ovid(
                        fingerprint=ovid_fingerprint,
                        disc_format=disc_format,
                        disc_label=disc_label,
                        fingerprint_aliases=ovid_fingerprint_aliases,
                        api_url=api_url,
                    )
                except Exception:  # noqa: BLE001
                    logger.warning("OVID auto-register raised unexpectedly — ignoring")

        should_record_pending = (
            submit_mode in ("register", "off")
            or (submit_mode == "auto" and not full_ok)
        )
        if (
            should_record_pending
            and os.environ.get("OVID_STATE_DIR")
            and record_pending_disc is not None
        ):
            try:
                pending_kwargs: dict[str, Any] = {
                    "fingerprint": ovid_fingerprint,
                    "fingerprint_aliases": ovid_fingerprint_aliases,
                    "disc_format": disc_format,
                    "disc_label": disc_label,
                    "arm_title": getattr(job, "title", "") or "",
                    "arm_year": str(getattr(job, "year", "") or ""),
                    "arm_imdb_id": getattr(job, "imdb_id", "") or "",
                    "arm_video_type": getattr(job, "video_type", "") or "",
                }
                if (
                    disc_snapshot is not None
                    and disc_snapshot.get("fingerprint_json") is not None
                ):
                    pending_kwargs["fingerprint_json"] = disc_snapshot[
                        "fingerprint_json"
                    ]
                record_pending_disc(disc_path, **pending_kwargs)
            except Exception:  # noqa: BLE001
                logger.warning("OVID pending queue record raised unexpectedly — ignoring")

    return result


def identify_disc(
    job: Any,
    dvd_info: Any = None,
    dvd_title: str = "",
    year: str = "",
    api: Any = None,
) -> Any:
    """Backward-compat alias — delegates to identify(job).

    The old S01 shim exported this, but ARM's main.py actually calls
    identify(job). Kept for safety in case any secondary code path calls it.
    """
    return identify(job)


# ---------------------------------------------------------------------------
# Re-export all original ARM symbols so other imports still work
# ---------------------------------------------------------------------------
# ARM code elsewhere may do:
#   from arm.ripper.identify import identify_dvd, identify_bluray, etc.
# We re-export everything from the original module.

_orig = _load_original()
if _orig:
    for _name in dir(_orig):
        if not _name.startswith("_") and _name not in ("identify", "identify_disc"):
            globals()[_name] = getattr(_orig, _name)
