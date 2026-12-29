"""FolderReader — read IFO files from a VIDEO_TS directory on the filesystem."""

from __future__ import annotations

import os
from typing import List

from ovid.readers.base import DiscReader

_MAX_IFO_BYTES = 16 * 1024 * 1024  # 16 MiB cap for IFO files


class FolderReader(DiscReader):
    """Read IFO files from a VIDEO_TS folder (or its parent directory).

    Accepts either the VIDEO_TS directory itself or a parent that contains it.
    The lookup is case-insensitive so ``video_ts`` on a case-preserving FS works.

    Raises:
        FileNotFoundError: if no VIDEO_TS directory can be located.
    """

    def __init__(self, path: str) -> None:
        self._video_ts = self._find_video_ts(path)

    # ------------------------------------------------------------------
    # DiscReader interface
    # ------------------------------------------------------------------

    def list_ifo_files(self) -> List[str]:
        """Sorted list of ``.IFO`` filenames in VIDEO_TS."""
        entries = []
        for entry in os.listdir(self._video_ts):
            if entry.upper().endswith(".IFO"):
                entries.append(entry.upper())  # normalise to uppercase
        entries.sort()
        return entries

    def read_ifo(self, name: str) -> bytes:
        """Read raw bytes of *name* from the VIDEO_TS directory.

        Performs a case-insensitive match so ``VIDEO_TS.IFO`` finds
        ``video_ts.ifo`` on case-preserving filesystems.

        Raises:
            FileNotFoundError: if the IFO file does not exist.
        """
        # Case-insensitive lookup
        target = name.upper()
        for entry in os.listdir(self._video_ts):
            if entry.upper() == target:
                full = os.path.join(self._video_ts, entry)
                with open(full, "rb") as fh:
                    data = fh.read(_MAX_IFO_BYTES + 1)
                if len(data) > _MAX_IFO_BYTES:
                    raise ValueError(f"IFO file {name} exceeds {_MAX_IFO_BYTES} byte limit")
                return data
        raise FileNotFoundError(f"IFO file not found: {name} in {self._video_ts}")

    def close(self) -> None:
        """No resources to release for folder access."""

    def volume_label(self) -> str | None:
        """Derive a disc volume label from the parent directory of VIDEO_TS.

        Returns the trimmed parent directory basename (up to 100 chars) when
        mounted under ``/Volumes/<LABEL>``, ``/media/.../<LABEL>``, or
        ``/mnt/<LABEL>``, or when the parent is a non-generic folder name
        (excluding ``VIDEO_TS`` and temporary directories).
        """
        abs_video_ts = os.path.abspath(os.path.normpath(self._video_ts))
        parent = os.path.dirname(abs_video_ts)
        if not parent:
            return None

        label = os.path.basename(parent).strip()
        if not label:
            return None

        upper = label.upper()
        if upper in {"VIDEO_TS", "AUDIO_TS", "BDMV", "VOLUMES", "MEDIA", "MNT"}:
            return None

        parts = [p for p in parent.split(os.sep) if p]
        is_mount = (
            (len(parts) >= 2 and parts[0] == "Volumes")
            or (len(parts) >= 2 and parts[0] == "mnt")
            or (len(parts) >= 2 and parts[0] == "media")
        )
        if is_mount:
            return label[:100]

        lower = label.lower()
        if parent in {"/tmp", "/var/tmp", "/private/tmp"} or lower in {"tmp", "temp"} or lower.startswith("tmp"):
            return None

        return label[:100]

    def has_audio_ts(self) -> bool:
        """Return True if a sibling AUDIO_TS directory exists and contains files."""
        parent = os.path.dirname(os.path.normpath(self._video_ts))
        if not parent or not os.path.isdir(parent):
            return False
        for entry in os.listdir(parent):
            if entry.upper() == "AUDIO_TS":
                audio_dir = os.path.join(parent, entry)
                if os.path.isdir(audio_dir):
                    return any(
                        os.path.isfile(os.path.join(audio_dir, f))
                        for f in os.listdir(audio_dir)
                    )
        return False

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    @staticmethod
    def _find_video_ts(path: str) -> str:
        """Locate the VIDEO_TS directory starting from *path*.

        If *path* itself is named VIDEO_TS (case-insensitive), return it.
        Otherwise look for a VIDEO_TS child directory.

        Raises:
            FileNotFoundError: if VIDEO_TS cannot be found.
        """
        if not os.path.isdir(path):
            raise FileNotFoundError(f"Path is not a directory: {path}")

        # Check if path itself is VIDEO_TS
        basename = os.path.basename(os.path.normpath(path))
        if basename.upper() == "VIDEO_TS":
            return path

        # Look for a VIDEO_TS child (case-insensitive)
        for entry in os.listdir(path):
            if entry.upper() == "VIDEO_TS" and os.path.isdir(
                os.path.join(path, entry)
            ):
                return os.path.join(path, entry)

        raise FileNotFoundError(
            f"No VIDEO_TS directory found in {path}"
        )
