"""End-to-end tests for Phase 5 CLI scanner, config, mount, login, batch, and G-07-2."""

from __future__ import annotations

import json
import os
import stat
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from conftest import make_test_iso
from ovid.cli import _detect_and_fingerprint, main
from ovid.client import OVIDClient
from ovid.config import (
    clear_server_token,
    expiry_warning,
    resolve_server_url,
    resolve_token,
    set_server_token,
)
from ovid.errors import EXIT_BATCH_HAD_FAILURES, EXIT_UNPARSEABLE_BD, EXIT_UNREADABLE


def _fake_jwt(exp: int) -> str:
    import base64

    hdr = base64.urlsafe_b64encode(b'{"alg":"HS384"}').decode().rstrip("=")
    body = base64.urlsafe_b64encode(json.dumps({"sub": "u1", "exp": exp}).encode()).decode().rstrip("=")
    return f"{hdr}.{body}.sig"


def test_scan_generated_iso_dry_run(tmp_path: Path) -> None:
    iso_path = make_test_iso(tmp_path)
    runner = CliRunner()
    mock_client = MagicMock()
    mock_client.token = "tok"
    mock_client.lookup.return_value = None

    with patch("ovid.client.OVIDClient", return_value=mock_client):
        res = runner.invoke(main, ["scan", iso_path, "--json", "--dry-run"])

    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["status"] == "dry_run"
    assert "payload" in data
    mock_client.submit.assert_not_called()


def test_scan_generated_iso_submits_on_miss_and_known_is_idempotent(tmp_path: Path) -> None:
    iso_path = make_test_iso(tmp_path)
    runner = CliRunner()
    mock_client = MagicMock()
    mock_client.token = "tok"
    mock_client.lookup.return_value = None
    mock_client.register.return_value = {"status": "pending_identification", "fingerprint": "dvd1-x"}

    with patch("ovid.client.OVIDClient", return_value=mock_client):
        res1 = runner.invoke(main, ["scan", iso_path, "--json"])

    assert res1.exit_code == 0, res1.output
    out1 = json.loads(res1.output)
    assert out1["status"] == "miss_submitted"
    registered_payload = mock_client.register.call_args[0][0]
    assert registered_payload["fingerprint"] == out1["fingerprint"]
    assert registered_payload["format"] == "DVD"
    mock_client.submit.assert_not_called()

    # Second scan when known submits nothing
    mock_client.register.reset_mock()
    mock_client.submit.reset_mock()
    mock_client.lookup.return_value = {"fingerprint": out1["fingerprint"], "status": "verified"}
    with patch("ovid.client.OVIDClient", return_value=mock_client):
        res2 = runner.invoke(main, ["scan", iso_path, "--json"])
    assert res2.exit_code == 0
    assert json.loads(res2.output)["status"] == "known"
    mock_client.register.assert_not_called()
    mock_client.submit.assert_not_called()


def test_scan_pending_login_exits_0(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.delenv("OVID_TOKEN", raising=False)
    iso_path = make_test_iso(tmp_path)
    runner = CliRunner()
    mock_client = MagicMock()
    mock_client.token = None
    mock_client.lookup.return_value = None

    with patch("ovid.client.OVIDClient", return_value=mock_client):
        res = runner.invoke(main, ["scan", iso_path, "--json"])

    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["status"] == "pending_login"
    assert "payload" in data


def test_fingerprint_json_emits_normalized_titles_for_dvd_g_07_2(tmp_path: Path) -> None:
    iso_path = make_test_iso(tmp_path)
    fp_json = _detect_and_fingerprint(iso_path)
    assert "structure" in fp_json and "vts" in fp_json["structure"]
    assert "titles" in fp_json and len(fp_json["titles"]) == 1
    assert fp_json["titles"][0]["chapter_count"] == 10
    assert fp_json["titles"][0]["duration_secs"] == 5400


def test_unparseable_bd_iso_exits_16(tmp_path: Path) -> None:
    bad_iso = tmp_path / "uhd_udf.iso"
    bad_iso.write_bytes(b"not-an-iso9660-pvd")
    runner = CliRunner()
    mock_client = MagicMock()
    mock_client.token = "tok"

    with (
        patch("ovid.client.OVIDClient", return_value=mock_client),
        patch("ovid.cli._open_disc", side_effect=ValueError("No ISO9660 Primary Volume Descriptor (pure UDF)")),
    ):
        res = runner.invoke(main, ["scan", str(bad_iso), "--json"])

    assert res.exit_code == EXIT_UNPARSEABLE_BD
    err = json.loads(res.output)
    assert err["ok"] is False
    assert err["error"]["class"] == "unparseable_bd"


def test_config_0600_precedence_and_expiry_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "ovid" / "config.toml"
    tok_soon = _fake_jwt(int(time.time()) + 2 * 86400)
    set_server_token("https://api.oviddb.org/", tok_soon, username="alice", path=cfg)

    mode = stat.S_IMODE(os.stat(cfg).st_mode)
    assert mode == 0o600
    assert resolve_server_url(path=cfg) == "https://api.oviddb.org"
    assert resolve_token("https://api.oviddb.org", path=cfg) == tok_soon
    assert "expires" in (expiry_warning(tok_soon) or "").lower()

    monkeypatch.setenv("OVID_API_URL", "https://staging-api.oviddb.org")
    assert resolve_server_url(path=cfg) == "https://staging-api.oviddb.org"
    assert resolve_server_url("http://override:8000", path=cfg) == "http://override:8000"

    assert clear_server_token("https://api.oviddb.org", path=cfg) is True
    assert resolve_token("https://api.oviddb.org", path=cfg) is None


def test_client_submit_accepts_200_and_retries_429() -> None:
    client = OVIDClient(base_url="https://api.oviddb.org", token="tok")
    resp_429 = MagicMock(status_code=429, headers={"Retry-After": "1"})
    resp_200 = MagicMock(status_code=200)
    resp_200.json.return_value = {"status": "verified"}

    with (
        patch.object(client._session, "post", side_effect=[resp_429, resp_200]) as mock_post,
        patch("ovid.client.time.sleep") as mock_sleep,
    ):
        out = client.submit({"fingerprint": "dvd1-abc"})

    assert out["status"] == "verified"
    assert mock_post.call_count == 2
    mock_sleep.assert_called_once_with(1.0)


def test_batch_always_finishes_dedupes_and_exits_20_on_failure(tmp_path: Path) -> None:
    d1 = tmp_path / "a.iso"
    d2 = tmp_path / "b.iso"
    bad = tmp_path / "c_bad.iso"
    make_test_iso(tmp_path, "a.iso")
    make_test_iso(tmp_path, "b.iso")
    bad.write_bytes(b"corrupt")

    runner = CliRunner()
    mock_client = MagicMock()
    mock_client.token = "tok"
    mock_client.lookup.return_value = None
    mock_client.submit.return_value = {"status": "unverified"}
    mock_client.register.return_value = {"status": "pending_identification"}

    with patch("ovid.client.OVIDClient", return_value=mock_client):
        res = runner.invoke(main, ["scan", "--batch", str(tmp_path), "--json"])

    assert res.exit_code == EXIT_BATCH_HAD_FAILURES
    data = json.loads(res.output)
    assert data["total"] == 3
    assert data["submitted"] == 1
    assert data["deduped"] == 1
    assert data["failed"] == 1


def test_scan_emits_progress_when_not_json(tmp_path: Path) -> None:
    iso_path = make_test_iso(tmp_path)
    runner = CliRunner()
    mock_client = MagicMock()
    mock_client.token = "tok"
    mock_client.lookup.return_value = None
    mock_client.register.return_value = {"status": "pending_identification", "fingerprint": "dvd1-x"}

    with patch("ovid.client.OVIDClient", return_value=mock_client):
        res = runner.invoke(main, ["scan", iso_path])

    assert res.exit_code == 0, res.output
    assert "Reading disc structure from" in res.output
    assert "Looking up fingerprint" in res.output


def test_mount_discover_drives_timeout_raises_drive_busy(monkeypatch) -> None:
    import subprocess
    from ovid import mount
    from ovid.errors import DriveBusyError

    monkeypatch.setattr(mount.platform, "system", lambda: "Darwin")

    def _timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=args[0], timeout=15)

    monkeypatch.setattr(mount.subprocess, "run", _timeout)
    with pytest.raises(DriveBusyError):
        mount.discover_drives()


def test_macos_removable_volume_eperm_shows_tcc_fix_hint(monkeypatch) -> None:
    monkeypatch.setattr("ovid.scan.platform.system", lambda: "Darwin")
    runner = CliRunner()
    mock_client = MagicMock()
    mock_client.token = "tok"

    with (
        patch("ovid.client.OVIDClient", return_value=mock_client),
        patch("ovid.cli._open_disc", side_effect=PermissionError(1, "Operation not permitted", "/Volumes/DISC")),
    ):
        res = runner.invoke(main, ["scan", "/Volumes/DISC", "--json"])

    assert res.exit_code == EXIT_UNREADABLE
    data = json.loads(res.output)
    assert data["ok"] is False
    assert "Removable Volumes" in data["error"]["fix"]
    assert "Privacy & Security" in data["error"]["fix"]


def test_non_volume_eperm_keeps_default_fix_hint(monkeypatch) -> None:
    monkeypatch.setattr("ovid.scan.platform.system", lambda: "Linux")
    runner = CliRunner()
    mock_client = MagicMock()
    mock_client.token = "tok"

    with (
        patch("ovid.client.OVIDClient", return_value=mock_client),
        patch("ovid.cli._open_disc", side_effect=PermissionError(1, "Operation not permitted", "/tmp/disc")),
    ):
        res = runner.invoke(main, ["scan", "/tmp/disc", "--json"])

    assert res.exit_code == EXIT_UNREADABLE
    data = json.loads(res.output)
    assert data["error"]["fix"] == "Verify the disc/ISO is readable."


def test_run_wizard_brand_new_multidisc_relies_on_implicit_set(tmp_path: Path, monkeypatch) -> None:
    from io import StringIO
    from rich.console import Console
    from ovid.cli import _open_disc
    from ovid.scan import run_wizard

    iso_path = make_test_iso(tmp_path)
    disc = _open_disc(iso_path)
    mock_client = MagicMock()
    mock_client.search_sets.return_value = {"results": []}
    mock_client.submit.return_value = {"status": "unverified", "fingerprint": disc.fingerprint}

    monkeypatch.setattr(
        "ovid.cli._tmdb_search_flow",
        lambda con, search_fn: {"id": 12155, "title": "Alice in Wonderland", "year": "2010"},
    )
    monkeypatch.setattr("ovid.tmdb.get_movie", lambda tmdb_id: {"imdb_id": "tt1014759"})
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: "Blu-Ray DVD and Digital Copy")
    int_answers = iter([1, 3])
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: next(int_answers))

    confirm_answers = iter([True, True])
    monkeypatch.setattr("click.confirm", lambda *args, **kwargs: next(confirm_answers))
    monkeypatch.setattr("click.prompt", lambda *args, **kwargs: "Alice in Wonderland")

    buf = StringIO()
    con = Console(file=buf, force_terminal=False)
    out = run_wizard(disc, mock_client, console=con)

    assert out["status"] == "unverified"
    output_text = buf.getvalue()
    assert "No release found" not in output_text
    assert "created automatically when this disc is submitted" in output_text
    submitted_payload = mock_client.submit.call_args[0][0]
    assert submitted_payload["total_discs"] == 3
    assert "disc_set_id" not in submitted_payload


def test_macos_partitioned_disc_mount_refused_hint(monkeypatch) -> None:
    from types import SimpleNamespace
    from ovid import mount
    from ovid.errors import MountRefusedError

    monkeypatch.setattr(mount.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(
        mount.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=1,
            stderr='Volume on disk20 failed to mount\nIf it has a partitioning scheme, use "diskutil mountDisk"',
            stdout="",
        ),
    )

    with pytest.raises(MountRefusedError) as exc_info:
        mount.mount_device("/dev/disk20")

    assert "hybrid/data disc" in exc_info.value.fix
    assert "VIDEO_TS or BDMV" in exc_info.value.fix


def test_macos_udf_mount_refused_keeps_bluray_hint(monkeypatch) -> None:
    from types import SimpleNamespace
    from ovid import mount
    from ovid.errors import MountRefusedError

    monkeypatch.setattr(mount.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(
        mount.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=1,
            stderr="Volume on disk20 failed to mount",
            stdout="",
        ),
    )

    with pytest.raises(MountRefusedError) as exc_info:
        mount.mount_device("/dev/disk20", retry_timeout=0)

    assert "UDF 2.50" in exc_info.value.fix


def test_macos_mount_uses_existing_mount_point_without_calling_mount(monkeypatch) -> None:
    from types import SimpleNamespace
    from ovid import mount

    monkeypatch.setattr(mount.platform, "system", lambda: "Darwin")
    calls: list[list[str]] = []

    def fake_run(cmd, *args, **kwargs):
        calls.append(list(cmd))
        if cmd[:2] == ["diskutil", "info"]:
            return SimpleNamespace(returncode=0, stdout="   Mount Point:               /Volumes/MY_DVD\n", stderr="")
        raise AssertionError(f"Unexpected command: {cmd}")

    monkeypatch.setattr(mount.subprocess, "run", fake_run)
    handle = mount.mount_device("/dev/disk20")

    assert handle == mount.MountHandle(
        read_path="/Volumes/MY_DVD",
        mounted_by_us=False,
        mount_point="/Volumes/MY_DVD",
        device="/dev/disk20",
    )
    assert calls == [["diskutil", "info", "/dev/disk20"]]


def test_macos_mount_retries_transient_spinup_failure_then_succeeds(monkeypatch) -> None:
    from types import SimpleNamespace
    from ovid import mount

    monkeypatch.setattr(mount.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(mount.time, "sleep", lambda _secs: None)

    mount_attempts = 0

    def fake_run(cmd, *args, **kwargs):
        nonlocal mount_attempts
        if cmd[:2] == ["diskutil", "info"]:
            if mount_attempts >= 3:
                return SimpleNamespace(returncode=0, stdout="   Mount Point:               /Volumes/SPUN_UP\n", stderr="")
            return SimpleNamespace(returncode=0, stdout="   Mount Point:\n", stderr="")
        if cmd[:2] == ["diskutil", "mount"]:
            mount_attempts += 1
            if mount_attempts < 3:
                return SimpleNamespace(returncode=1, stdout="", stderr="Volume on disk20 failed to mount")
            return SimpleNamespace(returncode=0, stdout="Volume on disk20 mounted", stderr="")
        raise AssertionError(f"Unexpected command: {cmd}")

    monkeypatch.setattr(mount.subprocess, "run", fake_run)
    handle = mount.mount_device("/dev/disk20", retry_timeout=5.0, retry_poll=0.01)

    assert mount_attempts == 3
    assert handle == mount.MountHandle(
        read_path="/Volumes/SPUN_UP",
        mounted_by_us=True,
        mount_point="/Volumes/SPUN_UP",
        device="/dev/disk20",
    )


def test_macos_mount_fails_fast_on_partitioning_scheme_without_retrying(monkeypatch) -> None:
    from types import SimpleNamespace
    from ovid import mount
    from ovid.errors import MountRefusedError

    monkeypatch.setattr(mount.platform, "system", lambda: "Darwin")
    sleeps: list[float] = []
    monkeypatch.setattr(mount.time, "sleep", lambda s: sleeps.append(s))

    mount_attempts = 0

    def fake_run(cmd, *args, **kwargs):
        nonlocal mount_attempts
        if cmd[:2] == ["diskutil", "info"]:
            return SimpleNamespace(returncode=0, stdout="   Mount Point:\n", stderr="")
        if cmd[:2] == ["diskutil", "mount"]:
            mount_attempts += 1
            return SimpleNamespace(
                returncode=1,
                stdout="",
                stderr='Volume on disk20 failed to mount\nIf it has a partitioning scheme, use "diskutil mountDisk"',
            )
        raise AssertionError(f"Unexpected command: {cmd}")

    monkeypatch.setattr(mount.subprocess, "run", fake_run)
    with pytest.raises(MountRefusedError) as exc_info:
        mount.mount_device("/dev/disk20", retry_timeout=15.0, retry_poll=1.5)

    assert mount_attempts == 1
    assert sleeps == []
    assert "hybrid/data disc" in exc_info.value.fix


def test_select_drive_honors_wait_with_explicit_drive(monkeypatch) -> None:
    from types import SimpleNamespace
    from ovid import mount
    from ovid.errors import NoDiscError

    monkeypatch.setattr(mount.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(mount.time, "sleep", lambda _secs: None)

    checks = 0

    def fake_exists(path: str) -> bool:
        nonlocal checks
        checks += 1
        return checks >= 2

    info_calls = 0

    def fake_run(cmd, *args, **kwargs):
        nonlocal info_calls
        info_calls += 1
        if info_calls == 1:
            return SimpleNamespace(returncode=0, stdout="   Device / Media Name:     No Media\n", stderr="")
        return SimpleNamespace(returncode=0, stdout="   Device / Media Name:     DVD-ROM\n", stderr="")

    monkeypatch.setattr(mount.os.path, "exists", fake_exists)
    monkeypatch.setattr(mount.subprocess, "run", fake_run)

    selected = mount.select_drive(explicit_drive="/dev/disk20", wait=True, poll_secs=0.01, max_wait=5.0)
    assert selected == "/dev/disk20"
    assert checks == 3
    assert info_calls == 2

    # Timeout when drive never becomes ready
    monkeypatch.setattr(mount.os.path, "exists", lambda _path: False)
    with pytest.raises(NoDiscError, match="not found or no disc inserted"):
        mount.select_drive(explicit_drive="/dev/disk20", wait=True, poll_secs=0.01, max_wait=0.0)


def test_multidisc_wizard_followup_imports_second_disc(tmp_path: Path, monkeypatch) -> None:
    from io import StringIO
    from rich.console import Console
    from ovid.cli import _open_disc
    from ovid.mount import MountHandle
    from ovid.scan import ScanOutcome, WizardSessionContext, run_multidisc_wizard_followup
    from ovid.submission import ContributorMetadata

    iso2 = make_test_iso(tmp_path, "disc2.iso")
    disc2 = _open_disc(iso2)
    mock_client = MagicMock()
    mock_client.lookup.side_effect = [
        {"fingerprint": "bd2-disc1", "disc_set": {"id": "set-uuid-99"}},
        None,
    ]
    mock_client.submit.return_value = {"status": "unverified", "fingerprint": disc2.fingerprint}

    first_outcome = ScanOutcome(
        status="miss_submitted",
        fingerprint="bd2-disc1",
        format="Blu-ray",
        url="https://oviddb.org/disc/bd2-disc1",
    )
    ctx = WizardSessionContext(
        metadata=ContributorMetadata(
            title="Alice in Wonderland",
            year=2010,
            tmdb_id=12155,
            imdb_id="tt1014759",
            edition_name="Blu-Ray + DVD",
            disc_number=1,
            total_discs=2,
        ),
        disc_set_id=None,
    )
    first_handle = MountHandle(read_path="/Volumes/DISC1", mounted_by_us=True, mount_point="/Volumes/DISC1", device="/dev/disk20")
    second_handle = MountHandle(read_path=iso2, mounted_by_us=True, mount_point=iso2, device="/dev/disk20")

    unmount_calls: list[bool] = []
    monkeypatch.setattr("ovid.scan.unmount_and_eject", lambda h, eject=False: unmount_calls.append(eject))
    monkeypatch.setattr("ovid.scan.select_drive", lambda **kwargs: "/dev/disk20")
    monkeypatch.setattr("ovid.scan.mount_device", lambda dev: second_handle)
    monkeypatch.setattr("ovid.scan._open_disc_for_scan", lambda p: disc2)

    prompts = iter(["", "y"])
    monkeypatch.setattr("click.prompt", lambda *args, **kwargs: next(prompts))

    buf = StringIO()
    con = Console(file=buf, force_terminal=False)
    outcomes = run_multidisc_wizard_followup(
        first_outcome,
        ctx,
        mock_client,
        first_handle=first_handle,
        drive="/dev/disk20",
        console=con,
    )

    assert len(outcomes) == 2
    assert unmount_calls[0] is True  # ejected after Disc 1
    submitted_payload = mock_client.submit.call_args[0][0]
    assert submitted_payload["disc_number"] == 2
    assert submitted_payload["total_discs"] == 2
    assert submitted_payload["disc_set_id"] == "set-uuid-99"
    text = buf.getvalue()
    assert "1 of 2 imported" in text
    assert "2 of 2 discs imported" in text


def test_multidisc_prompt_slot_allows_number_override() -> None:
    from io import StringIO
    from rich.console import Console
    from ovid.scan import _prompt_disc_slot

    with patch("click.prompt", return_value="3"):
        slot = _prompt_disc_slot(2, 3, {1}, Console(file=StringIO(), force_terminal=False))
    assert slot == 3


def test_multidisc_wizard_followup_skips_unreadable_disc_and_ejects(monkeypatch) -> None:
    from io import StringIO
    from rich.console import Console
    from ovid.errors import MountRefusedError
    from ovid.mount import MountHandle
    from ovid.scan import ScanOutcome, WizardSessionContext, run_multidisc_wizard_followup
    from ovid.submission import ContributorMetadata

    mock_client = MagicMock()
    first_outcome = ScanOutcome(status="miss_submitted", fingerprint="bd2-disc1", format="Blu-ray")
    ctx = WizardSessionContext(
        metadata=ContributorMetadata(
            title="Alice",
            year=2010,
            tmdb_id=None,
            imdb_id="",
            edition_name=None,
            disc_number=1,
            total_discs=2,
        ),
        disc_set_id="set-1",
    )
    first_handle = MountHandle(read_path="/Volumes/DISC1", mounted_by_us=True, mount_point="/Volumes/DISC1", device="/dev/disk20")

    ejected: list[str | None] = []
    monkeypatch.setattr("ovid.scan.unmount_and_eject", lambda h, eject=False: ejected.append(h.device if eject else None))
    monkeypatch.setattr("ovid.scan.eject_device", lambda dev=None: (ejected.append(dev), True)[1])
    monkeypatch.setattr("ovid.scan.select_drive", lambda **kwargs: "/dev/disk20")
    monkeypatch.setattr("ovid.scan.mount_device", MagicMock(side_effect=MountRefusedError("partitioned", fix="hybrid/data")))

    prompts = iter(["", "s", "q"])
    monkeypatch.setattr("click.prompt", lambda *args, **kwargs: next(prompts))

    outcomes = run_multidisc_wizard_followup(
        first_outcome,
        ctx,
        mock_client,
        first_handle=first_handle,
        console=Console(file=StringIO(), force_terminal=False),
    )

    assert len(outcomes) == 1
    assert ejected == ["/dev/disk20", "/dev/disk20"]


def test_cli_eject_command(monkeypatch) -> None:
    runner = CliRunner()
    with patch("ovid.mount.eject_device", return_value=True) as mock_eject:
        res = runner.invoke(main, ["eject", "--drive", "/dev/disk20"])
    assert res.exit_code == 0
    assert "Ejected optical drive." in res.output
    mock_eject.assert_called_once_with("/dev/disk20")


def test_audio_ts_only_folder_raises_helpful_data_disc_error(tmp_path: Path) -> None:
    from ovid.errors import DataDiscError
    from ovid.scan import _open_disc_for_scan

    audio_dir = tmp_path / "AUDIO_TS"
    audio_dir.mkdir()
    (audio_dir / "AUDIO_TS.IFO").write_bytes(b"DVDAUDIO-AMG")

    with pytest.raises(DataDiscError, match="AUDIO_TS-only") as exc_info:
        _open_disc_for_scan(str(tmp_path))

    assert "MusicBrainz/Discogs" in (exc_info.value.fix or "")
