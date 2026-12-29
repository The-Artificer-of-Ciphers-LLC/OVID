"""Atomic 0600 TOML config & per-server token store (D-14, D-19, D-25, D-27)."""

from __future__ import annotations

import base64
import json
import os
import time
try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback
    import tomli as tomllib  # type: ignore[no-redef]
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]

DEFAULT_API_URL = "https://api.oviddb.org"
DEFAULT_WEB_URL = "https://oviddb.org"


def config_path() -> Path:
    """Return ``~/.config/ovid/config.toml`` (honoring ``XDG_CONFIG_HOME``)."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "ovid" / "config.toml"


@contextmanager
def _locked_config(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    lock_path = path.with_suffix(".lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def load_config(path: Path | None = None) -> dict[str, Any]:
    target = path or config_path()
    if not target.exists():
        return {}
    with target.open("rb") as fh:
        return tomllib.load(fh)


def _toml_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def save_config(data: dict[str, Any], path: Path | None = None) -> Path:
    """Atomically write ``config.toml`` with 0600 permissions and file lock."""
    target = path or config_path()
    lines: list[str] = []
    if data.get("default_server"):
        lines.append(f'default_server = "{_toml_escape(str(data["default_server"]))}"')
    servers = data.get("servers", {})
    if isinstance(servers, dict):
        for url, entry in servers.items():
            if not isinstance(entry, dict):
                continue
            lines.append("")
            lines.append(f'[servers."{_toml_escape(str(url))}"]')
            for k, v in entry.items():
                if v is None:
                    continue
                if isinstance(v, bool):
                    lines.append(f"{k} = {'true' if v else 'false'}")
                elif isinstance(v, int):
                    lines.append(f"{k} = {v}")
                else:
                    lines.append(f'{k} = "{_toml_escape(str(v))}"')

    content = "\n".join(lines).lstrip("\n") + "\n"
    with _locked_config(target):
        tmp = target.with_suffix(".toml.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, content.encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, target)
        os.chmod(target, 0o600)
    return target


def resolve_server_url(cli_api_url: str | None = None, path: Path | None = None) -> str:
    """Resolve API URL: flag > OVID_API_URL > config default_server > DEFAULT_API_URL."""
    if cli_api_url:
        return cli_api_url.rstrip("/")
    env_url = os.environ.get("OVID_API_URL")
    if env_url:
        return env_url.rstrip("/")
    cfg = load_config(path)
    cfg_url = cfg.get("default_server")
    if isinstance(cfg_url, str) and cfg_url.strip():
        return cfg_url.rstrip("/")
    return DEFAULT_API_URL


def resolve_token(server_url: str, cli_token: str | None = None, path: Path | None = None) -> str | None:
    """Resolve token: flag > OVID_TOKEN > config[servers.<url>].token."""
    if cli_token:
        return cli_token
    env_tok = os.environ.get("OVID_TOKEN")
    if env_tok:
        return env_tok
    cfg = load_config(path)
    servers = cfg.get("servers", {})
    entry = servers.get(server_url.rstrip("/")) if isinstance(servers, dict) else None
    if isinstance(entry, dict):
        tok = entry.get("token")
        return str(tok) if tok else None
    return None


def set_server_token(
    server_url: str,
    token: str,
    username: str | None = None,
    path: Path | None = None,
) -> Path:
    url = server_url.rstrip("/")
    cfg = load_config(path)
    cfg.setdefault("default_server", url)
    servers = cfg.setdefault("servers", {})
    entry: dict[str, Any] = {"token": token}
    if username:
        entry["username"] = username
    exp = jwt_exp(token)
    if exp is not None:
        entry["exp"] = exp
    servers[url] = entry
    return save_config(cfg, path)


def clear_server_token(server_url: str, path: Path | None = None) -> bool:
    url = server_url.rstrip("/")
    cfg = load_config(path)
    servers = cfg.get("servers", {})
    if isinstance(servers, dict) and url in servers:
        del servers[url]
        save_config(cfg, path)
        return True
    return False


def jwt_exp(token: str) -> int | None:
    """Decode JWT payload ``exp`` purely for local display/warning (D-25)."""
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return None
        b64 = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8"))
        exp = payload.get("exp")
        return int(exp) if isinstance(exp, (int, float)) else None
    except Exception:
        return None


def expiry_warning(token: str, now: float | None = None) -> str | None:
    """Return a human warning if JWT expires within 7 days (or already expired)."""
    exp = jwt_exp(token)
    if exp is None:
        return None
    cur = time.time() if now is None else now
    remaining = exp - cur
    if remaining <= 0:
        return "Token has expired. Run `ovid login` to re-authenticate."
    if remaining < 7 * 86400:
        days = max(1, int(remaining // 86400))
        return f"Token expires in ~{days} day(s). Run `ovid login` soon to refresh."
    return None
