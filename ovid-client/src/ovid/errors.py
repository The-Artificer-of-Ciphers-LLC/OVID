"""Frozen exit-code constants, ScanError classes, and JSON error envelope (Phase 5)."""

from __future__ import annotations

EXIT_OK = 0
EXIT_NO_DISC = 10
EXIT_UNREADABLE = 11
EXIT_DATA_DISC = 12
EXIT_MOUNT_REFUSED = 13
EXIT_DRIVE_BUSY = 14
EXIT_AMBIGUOUS_DRIVE = 15
EXIT_UNPARSEABLE_BD = 16
EXIT_BATCH_HAD_FAILURES = 20


class ScanError(Exception):
    """Structured scan failure carrying a frozen exit code and remediation hint."""

    def __init__(
        self,
        error_class: str,
        message: str,
        fix: str = "",
        exit_code: int = EXIT_UNREADABLE,
    ) -> None:
        super().__init__(message)
        self.error_class = error_class
        self.message = message
        self.fix = fix
        self.exit_code = exit_code


class NoDiscError(ScanError):
    def __init__(self, message: str = "No disc detected in drive.", fix: str = "Insert a disc or pass --wait.") -> None:
        super().__init__("no_disc", message, fix, EXIT_NO_DISC)


class UnreadableDiscError(ScanError):
    def __init__(self, message: str, fix: str = "Verify the disc/ISO is readable.") -> None:
        super().__init__("unreadable_disc", message, fix, EXIT_UNREADABLE)


class DataDiscError(ScanError):
    def __init__(self, message: str = "Source does not contain VIDEO_TS or BDMV structure.", fix: str = "Provide a video DVD, Blu-ray, or UHD disc.") -> None:
        super().__init__("data_disc", message, fix, EXIT_DATA_DISC)


class MountRefusedError(ScanError):
    def __init__(self, message: str, fix: str = "") -> None:
        super().__init__("mount_refused", message, fix, EXIT_MOUNT_REFUSED)


class DriveBusyError(ScanError):
    def __init__(self, message: str, fix: str = "Close other applications using the optical drive and retry.") -> None:
        super().__init__("drive_busy", message, fix, EXIT_DRIVE_BUSY)


class AmbiguousDriveError(ScanError):
    def __init__(self, message: str, fix: str = "Specify the target device with --drive.") -> None:
        super().__init__("ambiguous_drive", message, fix, EXIT_AMBIGUOUS_DRIVE)


class UnparseableBDError(ScanError):
    def __init__(
        self,
        message: str = "Pure-UDF Blu-ray/UHD ISO cannot be parsed mount-free.",
        fix: str = "Mount the ISO or pass an extracted BDMV/ folder.",
    ) -> None:
        super().__init__("unparseable_bd", message, fix, EXIT_UNPARSEABLE_BD)


def error_envelope(error_class: str, message: str, fix: str = "") -> dict[str, object]:
    """Build the frozen ``--json`` failure envelope."""
    return {
        "ok": False,
        "error": {
            "class": error_class,
            "message": message,
            "fix": fix,
        },
    }
