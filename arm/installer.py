"""Installer, uninstaller, and diagnostics (doctor) for OVID ARM integration."""

from __future__ import annotations

import ast
import os
import shutil
from pathlib import Path
from typing import Any

import requests

from . import pending_queue

_OVID_SHIM_MARKER = "Volume-mounted overlay for ARM's identify.py"
_DEFAULT_API_URL = "https://api.oviddb.org"
_DEFAULT_ARM_RIPPER_DIR = "/opt/arm/arm/ripper"
_DEFAULT_STATE_DIR = "/home/arm/ovid/state"
_DEFAULT_TOKEN_PATH = "/home/arm/ovid/.ovid_token"
_TIMEOUT_SECONDS = 5

_BARE_METAL_FILES = (
    "identify.py",
    "identify_ovid.py",
    "pending_queue.py",
    "post_rip.py",
)

_DOCKER_FILES = (
    "identify.py",
    "identify_ovid.py",
    "pending_queue.py",
    "post_rip.py",
    "entrypoint_wrapper.sh",
)


def _package_dir() -> Path:
    return Path(__file__).resolve().parent


def _check_identify_contract(path: str | Path) -> bool:
    """Return True if *path* parses as Python and defines ``identify`` or ``identify_dvd``."""
    try:
        source = Path(path).read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
    except (OSError, SyntaxError, ValueError):
        return False

    defined = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    return "identify" in defined or "identify_dvd" in defined


def _is_ovid_shim(path: str | Path) -> bool:
    """Return True if *path* contains the OVID shim marker string."""
    try:
        return _OVID_SHIM_MARKER in Path(path).read_text(encoding="utf-8")
    except OSError:
        return False


def install_bare_metal(
    arm_ripper_dir: str,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Install the OVID shim directly into an ARM ``ripper`` directory.

    Backs up ARM's original ``identify.py`` to ``identify_original.py`` only when
    the current ``identify.py`` is not already the OVID shim and passes the
    ``identify``/``identify_dvd`` AST contract check.
    """
    target_dir = Path(arm_ripper_dir)
    if not target_dir.is_dir():
        raise FileNotFoundError(f"ARM ripper directory not found: {target_dir}")

    target_identify = target_dir / "identify.py"
    if not target_identify.is_file():
        raise FileNotFoundError(f"ARM identify.py not found in: {target_dir}")

    backup_path = target_dir / "identify_original.py"
    backup_created = False
    should_backup = (not backup_path.exists()) or force
    if should_backup and (not _is_ovid_shim(target_identify)) and _check_identify_contract(target_identify):
        shutil.copy2(target_identify, backup_path)
        backup_created = True

    src_dir = _package_dir()
    copied_files: list[str] = []
    for filename in _BARE_METAL_FILES:
        src = src_dir / filename
        dst = target_dir / filename
        shutil.copy2(src, dst)
        copied_files.append(filename)

    return {
        "mode": "bare-metal",
        "target": str(target_dir),
        "backup_created": backup_created,
        "copied_files": copied_files,
    }


def uninstall_bare_metal(arm_ripper_dir: str) -> dict[str, Any]:
    """Restore ``identify_original.py`` -> ``identify.py`` and remove OVID files."""
    target_dir = Path(arm_ripper_dir)
    if not target_dir.is_dir():
        raise FileNotFoundError(f"ARM ripper directory not found: {target_dir}")

    backup_path = target_dir / "identify_original.py"
    target_identify = target_dir / "identify.py"
    restored = False
    if backup_path.is_file():
        shutil.copy2(backup_path, target_identify)
        restored = True

    removed_files: list[str] = []
    for filename in ("identify_ovid.py", "pending_queue.py", "post_rip.py", "identify_original.py"):
        candidate = target_dir / filename
        if candidate.exists():
            candidate.unlink()
            removed_files.append(filename)

    return {
        "mode": "bare-metal",
        "target": str(target_dir),
        "restored": restored,
        "removed_files": removed_files,
    }


def stage_docker_dir(target_dir: str) -> dict[str, Any]:
    """Stage OVID integration files and ``state/`` into *target_dir* for Docker."""
    target_path = Path(target_dir)
    state_path = target_path / "state"
    target_path.mkdir(parents=True, exist_ok=True)
    state_path.mkdir(parents=True, exist_ok=True)

    src_dir = _package_dir()
    copied_files: list[str] = []
    for filename in _DOCKER_FILES:
        src = src_dir / filename
        dst = target_path / filename
        shutil.copy2(src, dst)
        if filename == "entrypoint_wrapper.sh":
            os.chmod(dst, 0o755)
        copied_files.append(filename)

    return {
        "mode": "docker",
        "target": str(target_path),
        "state_dir": str(state_path),
        "copied_files": copied_files,
    }


def resolve_api_token(token: str | None = None) -> str:
    """Resolve an OVID API bearer token from argument, env, or ``.ovid_token``."""
    if token:
        return token.strip()
    env_token = os.environ.get("OVID_API_TOKEN", "").strip()
    if env_token:
        return env_token
    try:
        return Path(_DEFAULT_TOKEN_PATH).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def run_doctor(
    *,
    api_url: str | None = None,
    token: str | None = None,
    arm_ripper_dir: str = _DEFAULT_ARM_RIPPER_DIR,
    state_dir: str | None = None,
) -> list[dict[str, Any]]:
    """Run diagnostic checks for OVID ARM integration."""
    checks: list[dict[str, Any]] = []
    resolved_api_url = (
        api_url or os.environ.get("OVID_API_URL") or _DEFAULT_API_URL
    ).rstrip("/")
    resolved_state_dir = state_dir or os.environ.get("OVID_STATE_DIR") or _DEFAULT_STATE_DIR

    # 1. ovid_client
    try:
        import ovid

        version = getattr(ovid, "__version__", "unknown")
        checks.append(
            {
                "name": "ovid_client",
                "status": "pass",
                "detail": f"ovid-client {version} installed",
            }
        )
    except ImportError as exc:
        checks.append(
            {
                "name": "ovid_client",
                "status": "fail",
                "detail": f"ovid-client not importable: {exc}",
            }
        )

    # 2. libdvdread
    try:
        from ovid import dvdread_adapter

        finder = getattr(dvdread_adapter, "_find_libdvdread_library", None)
        lib_path = finder() if callable(finder) else None
        if lib_path:
            checks.append(
                {
                    "name": "libdvdread",
                    "status": "pass",
                    "detail": f"libdvdread found at {lib_path}",
                }
            )
        else:
            checks.append(
                {
                    "name": "libdvdread",
                    "status": "warn",
                    "detail": "libdvdread not found; DVD fingerprinting will use dvd1-* fallback",
                }
            )
    except Exception as exc:  # noqa: BLE001
        checks.append(
            {
                "name": "libdvdread",
                "status": "warn",
                "detail": f"libdvdread unavailable ({exc}); DVD fingerprinting will use dvd1-* fallback",
            }
        )

    # 3. api_health
    try:
        resp = requests.get(f"{resolved_api_url}/health", timeout=_TIMEOUT_SECONDS)
        if resp.status_code == 200:
            checks.append(
                {
                    "name": "api_health",
                    "status": "pass",
                    "detail": f"{resolved_api_url}/health returned 200",
                }
            )
        else:
            checks.append(
                {
                    "name": "api_health",
                    "status": "fail",
                    "detail": f"{resolved_api_url}/health returned HTTP {resp.status_code}",
                }
            )
    except Exception as exc:  # noqa: BLE001
        checks.append(
            {
                "name": "api_health",
                "status": "fail",
                "detail": f"API health check failed for {resolved_api_url}: {exc}",
            }
        )

    # 4. api_token
    resolved_token = resolve_api_token(token)
    if not resolved_token:
        checks.append(
            {
                "name": "api_token",
                "status": "warn",
                "detail": "No OVID_API_TOKEN or .ovid_token configured (read-only lookup mode)",
            }
        )
    else:
        try:
            resp = requests.get(
                f"{resolved_api_url}/v1/auth/me",
                headers={"Authorization": f"Bearer {resolved_token}"},
                timeout=_TIMEOUT_SECONDS,
            )
            if resp.status_code == 200:
                checks.append(
                    {
                        "name": "api_token",
                        "status": "pass",
                        "detail": "API token verified via /v1/auth/me",
                    }
                )
            else:
                checks.append(
                    {
                        "name": "api_token",
                        "status": "fail",
                        "detail": f"/v1/auth/me returned HTTP {resp.status_code}",
                    }
                )
        except Exception as exc:  # noqa: BLE001
            checks.append(
                {
                    "name": "api_token",
                    "status": "fail",
                    "detail": f"API token check failed: {exc}",
                }
            )

    # 5. arm_hook
    ripper_path = Path(arm_ripper_dir)
    if not ripper_path.is_dir():
        checks.append(
            {
                "name": "arm_hook",
                "status": "warn",
                "detail": f"{arm_ripper_dir} not found (not inside ARM container)",
            }
        )
    else:
        backup_path = ripper_path / "identify_original.py"
        if not backup_path.is_file():
            checks.append(
                {
                    "name": "arm_hook",
                    "status": "fail",
                    "detail": f"Missing {backup_path}",
                }
            )
        elif not _check_identify_contract(backup_path):
            checks.append(
                {
                    "name": "arm_hook",
                    "status": "fail",
                    "detail": f"{backup_path} failed identify/identify_dvd contract check",
                }
            )
        else:
            checks.append(
                {
                    "name": "arm_hook",
                    "status": "pass",
                    "detail": f"ARM hook ready ({backup_path} verified)",
                }
            )

    # 6. state_dir
    state_path = Path(resolved_state_dir)
    pending_count = len(pending_queue.load_pending_discs(state_dir=resolved_state_dir))
    if state_path.is_dir() and os.access(state_path, os.W_OK):
        checks.append(
            {
                "name": "state_dir",
                "status": "pass",
                "detail": f"{resolved_state_dir} writable ({pending_count} pending disc(s))",
            }
        )
    else:
        checks.append(
            {
                "name": "state_dir",
                "status": "warn",
                "detail": f"{resolved_state_dir} missing or not writable ({pending_count} pending disc(s))",
            }
        )

    return checks
