"""Optical drive discovery, mounting, unmounting, and eject seam (Phase 5 Wave 2)."""

from __future__ import annotations

import os
import platform
import stat
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from ovid.errors import (
    AmbiguousDriveError,
    DriveBusyError,
    MountRefusedError,
    NoDiscError,
    UnreadableDiscError,
)


@dataclass(frozen=True)
class MountHandle:
    """Represents a disc source ready for reading, plus optional cleanup target."""

    read_path: str
    mounted_by_us: bool = False
    mount_point: str | None = None
    device: str | None = None


def is_block_device(path: str) -> bool:
    try:
        return stat.S_ISBLK(os.stat(path).st_mode)
    except OSError:
        return False


def discover_drives() -> list[str]:
    """Return candidate optical drive device paths on Linux or macOS."""
    system = platform.system()
    if system == "Linux":
        drives = sorted(str(p) for p in Path("/dev").glob("sr[0-9]*"))
        if drives:
            return drives
        cdrom = Path("/dev/cdrom")
        return [str(cdrom)] if cdrom.exists() else []
    if system == "Darwin":
        try:
            proc = subprocess.run(
                ["diskutil", "list", "-plist"],
                capture_output=True,
                text=False,
                timeout=15,
            )
        except subprocess.TimeoutExpired as exc:
            raise DriveBusyError("Timed out listing drives via diskutil (15s).") from exc
        if proc.returncode != 0:
            return []
        import plistlib

        try:
            plist = plistlib.loads(proc.stdout)
        except Exception:
            return []
        found: list[str] = []
        for disk in plist.get("AllDisksAndPartitions", []):
            dev = disk.get("DeviceIdentifier")
            if dev and ("Optical" in str(disk.get("Content", "")) or _darwin_is_optical(dev)):
                found.append(f"/dev/{dev}")
        return found
    return []


def _darwin_is_optical(dev_id: str) -> bool:
    try:
        proc = subprocess.run(
            ["diskutil", "info", dev_id],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except subprocess.TimeoutExpired:
        return False
    return "Optical" in proc.stdout or "DVD" in proc.stdout or "BD" in proc.stdout


def _darwin_mount_point(device: str) -> str | None:
    """Return the existing macOS Mount Point for ``device`` via ``diskutil info``."""
    try:
        proc = subprocess.run(
            ["diskutil", "info", device],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return None
    if proc.returncode != 0:
        return None
    for line in proc.stdout.splitlines():
        if "Mount Point:" in line:
            mp = line.split("Mount Point:", 1)[1].strip()
            if mp:
                return mp
    return None


def _darwin_drive_has_media(device: str) -> bool:
    """Return True if ``diskutil info`` reports loaded media on ``device``."""
    try:
        proc = subprocess.run(
            ["diskutil", "info", device],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False
    if proc.returncode != 0 or not proc.stdout.strip():
        return False
    return "no media" not in proc.stdout.lower()


def _linux_drive_has_media(device: str) -> bool:
    """Return True if udev reports loaded media on *device* (fail-open if udevadm missing)."""
    try:
        proc = subprocess.run(
            ["udevadm", "info", "--query=property", f"--name={device}"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except FileNotFoundError:
        return True
    except subprocess.TimeoutExpired:
        return False
    if proc.returncode != 0:
        return False
    for line in proc.stdout.splitlines():
        if line.startswith("ID_CDROM_MEDIA="):
            return line.split("=", 1)[1].strip() == "1"
    return False


def select_drive(explicit_drive: str | None = None, wait: bool = False, poll_secs: float = 1.0, max_wait: float = 60.0) -> str:
    """Resolve a single optical drive path, optionally waiting for disc insertion."""
    if explicit_drive:
        if not wait:
            if not os.path.exists(explicit_drive):
                raise NoDiscError(f"Drive {explicit_drive} not found.")
            return explicit_drive

        deadline = time.monotonic() + max(0.0, max_wait)
        system = platform.system()
        while True:
            ready = os.path.exists(explicit_drive)
            if ready and system == "Darwin":
                ready = _darwin_drive_has_media(explicit_drive)
            elif ready and system == "Linux":
                ready = _linux_drive_has_media(explicit_drive)
            if ready:
                return explicit_drive
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise NoDiscError(f"Drive {explicit_drive} not found or no disc inserted.")
            time.sleep(min(poll_secs, remaining))

    deadline = time.monotonic() + (max_wait if wait else 0.0)
    while True:
        drives = discover_drives()
        if len(drives) == 1:
            return drives[0]
        if len(drives) > 1:
            raise AmbiguousDriveError(
                f"Multiple optical drives detected: {', '.join(drives)}",
            )
        if time.monotonic() >= deadline:
            raise NoDiscError("No optical drive with media detected.")
        time.sleep(poll_secs)


def mount_device(
    device: str,
    *,
    retry_timeout: float = 15.0,
    retry_poll: float = 1.5,
) -> MountHandle:
    """Mount an optical block device cleanly (list-argv only, no sudo mount)."""
    system = platform.system()
    if system == "Linux":
        try:
            proc = subprocess.run(
                ["udisksctl", "mount", "-b", device, "--no-user-interaction"],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except subprocess.TimeoutExpired as exc:
            raise MountRefusedError(f"Timed out mounting {device} after 30s.") from exc
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip()
            if "busy" in err.lower() or "already mounted" in err.lower():
                raise DriveBusyError(f"Drive {device} is busy: {err}")
            if "no medium" in err.lower():
                raise NoDiscError(f"No disc in {device}.")
            raise MountRefusedError(
                f"Failed to mount {device}: {err}",
                fix="Install udisks2 or mount manually (`sudo mount -t udf -o ro ...`) and pass the mount path.",
            )
        # udisksctl outputs: "Mounted /dev/sr0 at /media/user/DISC."
        for token in proc.stdout.split():
            if token.startswith("/"):
                candidate = token.rstrip(".")
                if os.path.isdir(candidate):
                    return MountHandle(read_path=candidate, mounted_by_us=True, mount_point=candidate, device=device)
        raise UnreadableDiscError(f"Mounted {device} but could not parse mount point from udisksctl output.")

    if system == "Darwin":
        deadline = time.monotonic() + max(0.0, retry_timeout)
        while True:
            existing_mp = _darwin_mount_point(device)
            if existing_mp:
                return MountHandle(
                    read_path=existing_mp,
                    mounted_by_us=False,
                    mount_point=existing_mp,
                    device=device,
                )

            try:
                proc = subprocess.run(
                    ["diskutil", "mount", "readOnly", device],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
            except subprocess.TimeoutExpired as exc:
                raise MountRefusedError(f"Timed out mounting {device} after 30s.") from exc

            if proc.returncode == 0:
                try:
                    info = subprocess.run(
                        ["diskutil", "info", device],
                        capture_output=True,
                        text=True,
                        timeout=15,
                    )
                except subprocess.TimeoutExpired as exc:
                    raise UnreadableDiscError(
                        f"Timed out reading mount point for {device} on macOS after 15s."
                    ) from exc
                for line in info.stdout.splitlines():
                    if "Mount Point:" in line:
                        mp = line.split("Mount Point:", 1)[1].strip()
                        if mp:
                            return MountHandle(read_path=mp, mounted_by_us=True, mount_point=mp, device=device)

                remaining = deadline - time.monotonic()
                if remaining > 0:
                    time.sleep(min(retry_poll, remaining))
                    continue
                raise UnreadableDiscError(f"Mounted {device} on macOS but could not determine Mount Point.")

            err = (proc.stderr or proc.stdout).strip()
            low_err = err.lower()
            if "partitioning scheme" in low_err or "mountdisk" in low_err:
                raise MountRefusedError(
                    f"macOS could not mount {device}: {err}",
                    fix=(
                        "This appears to be a partitioned hybrid/data disc (such as a Digital Copy or "
                        "bonus ROM disc) rather than a video DVD/Blu-ray. OVID only scans optical video "
                        "discs (VIDEO_TS or BDMV). If it does contain video files, mount it in Finder "
                        "and pass the /Volumes/... path directly."
                    ),
                )

            existing_mp = _darwin_mount_point(device)
            if existing_mp:
                return MountHandle(
                    read_path=existing_mp,
                    mounted_by_us=False,
                    mount_point=existing_mp,
                    device=device,
                )

            remaining = deadline - time.monotonic()
            if remaining > 0:
                time.sleep(min(retry_poll, remaining))
                continue

            raise MountRefusedError(
                f"macOS could not mount {device}: {err}",
                fix=(
                    "macOS lacks built-in UDF 2.50 mounting for Blu-ray/UHD discs (R-D5). "
                    "Scan on Linux/ARM or pass an extracted BDMV/ folder."
                ),
            )

    raise MountRefusedError(f"Automatic mounting is not supported on {system}.")


def eject_device(device: str | None = None) -> bool:
    """Eject an optical drive cleanly (falls back to ``drutil eject`` on macOS)."""
    system = platform.system()
    try:
        if system == "Darwin":
            if device:
                proc = subprocess.run(["diskutil", "eject", device], capture_output=True, timeout=30)
                if proc.returncode == 0:
                    return True
            proc = subprocess.run(["drutil", "eject"], capture_output=True, timeout=30)
            return proc.returncode == 0
        if system == "Linux":
            cmd = ["eject", device] if device else ["eject"]
            proc = subprocess.run(cmd, capture_output=True, timeout=30)
            return proc.returncode == 0
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False
    return False


def unmount_and_eject(handle: MountHandle, eject: bool = False) -> None:
    """Unmount (if mounted by us) and optionally eject the drive."""
    system = platform.system()
    if handle.mounted_by_us and handle.device:
        try:
            if system == "Linux":
                subprocess.run(
                    ["udisksctl", "unmount", "-b", handle.device, "--no-user-interaction"],
                    capture_output=True,
                    timeout=30,
                )
            elif system == "Darwin":
                subprocess.run(
                    ["diskutil", "unmount", handle.device],
                    capture_output=True,
                    timeout=30,
                )
        except subprocess.TimeoutExpired:
            pass

    if eject:
        eject_device(handle.device)
