"""Native libdvdread adapter for DVD Disc ID."""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from ctypes.util import find_library

_DARWIN_FALLBACK_PATHS = (
    "/opt/homebrew/lib/libdvdread.dylib",
    "/usr/local/lib/libdvdread.dylib",
)


def _find_libdvdread_library() -> str | None:
    """Locate libdvdread via ctypes, with Homebrew dylib fallbacks on macOS."""
    library_path = find_library("dvdread")
    if library_path is not None:
        return library_path
    if sys.platform == "darwin":
        for candidate in _DARWIN_FALLBACK_PATHS:
            if os.path.exists(candidate):
                return candidate
    return None


class LibdvdreadError(Exception):
    """Base class for libdvdread adapter failures."""

    code = "libdvdread_error"

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.code)


class LibdvdreadUnavailable(LibdvdreadError):
    """Raised when libdvdread cannot be loaded."""

    code = "libdvdread_unavailable"

    def __init__(self) -> None:
        super().__init__("libdvdread library not found")


class LibdvdreadOpenError(LibdvdreadError):
    """Raised when libdvdread cannot open a DVD source."""

    code = "libdvdread_open_failed"

    def __init__(self, path: str) -> None:
        super().__init__(f"libdvdread could not open DVD source: {path}")


class LibdvdreadDiscIdUnavailable(LibdvdreadError):
    """Raised when libdvdread cannot produce a Disc ID."""

    code = "libdvdread_disc_id_unavailable"

    def __init__(self) -> None:
        super().__init__("libdvdread Disc ID unavailable")


class LibdvdreadTimeout(LibdvdreadError):
    """Raised when libdvdread does not complete within the configured timeout."""

    code = "libdvdread_timeout"


DEFAULT_LIBDVDREAD_TIMEOUT = 15.0


def _read_libdvdread_disc_id_sync(path: str) -> str:
    """Return the 16-byte libdvdread Disc ID as 32 lowercase hex characters."""
    library_path = _find_libdvdread_library()
    if library_path is None:
        raise LibdvdreadUnavailable()

    lib = ctypes.CDLL(library_path)
    lib.DVDOpen.argtypes = [ctypes.c_char_p]
    lib.DVDOpen.restype = ctypes.c_void_p
    lib.DVDDiscID.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_ubyte),
    ]
    lib.DVDDiscID.restype = ctypes.c_int
    lib.DVDClose.argtypes = [ctypes.c_void_p]
    lib.DVDClose.restype = None

    dvd = lib.DVDOpen(os.fsencode(path))
    if not dvd:
        raise LibdvdreadOpenError(path)

    disc_id = (ctypes.c_ubyte * 16)()
    try:
        status = lib.DVDDiscID(dvd, disc_id)
        if status != 0:
            raise LibdvdreadDiscIdUnavailable()
        return bytes(disc_id).hex()
    finally:
        lib.DVDClose(dvd)


def read_libdvdread_disc_id(path: str, *, timeout: float = DEFAULT_LIBDVDREAD_TIMEOUT) -> str:
    """Return the 16-byte libdvdread Disc ID as 32 lowercase hex characters, bounded by *timeout*."""
    result: dict[str, object] = {}

    def _worker() -> None:
        try:
            result["value"] = _read_libdvdread_disc_id_sync(path)
        except BaseException as exc:  # pragma: no cover - re-raised on caller thread
            result["error"] = exc

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    thread.join(timeout=timeout)
    if thread.is_alive():
        raise LibdvdreadTimeout(f"libdvdread timed out after {timeout:.1f}s reading {path}")

    if "error" in result:
        raise result["error"]  # type: ignore[misc]
    return result["value"]  # type: ignore[return-value]
