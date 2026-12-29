"""Security regression tests for ARM integration modules."""

from __future__ import annotations

import logging
import os
import stat
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from arm import identify, identify_ovid, post_rip


# ---------------------------------------------------------------------------
# arm/identify.py — subprocess instead of os.system
# ---------------------------------------------------------------------------


class TestIdentifySubprocess:
    def test_ensure_mounted_uses_subprocess_not_os_system(self, tmp_path: Path) -> None:
        mp = tmp_path / "mnt; touch pwned"
        mp.mkdir()
        job = types.SimpleNamespace(mountpoint=str(mp))

        calls: list[list[str]] = []

        def fake_run(cmd: list[str], **kwargs) -> types.SimpleNamespace:
            calls.append(cmd)
            assert kwargs.get("check") is False
            return types.SimpleNamespace(returncode=0)

        with (
            patch("arm.identify.subprocess.run", side_effect=fake_run),
            patch("os.system", side_effect=AssertionError("os.system must not be called")),
        ):
            assert identify._ensure_mounted(job) is True

        assert calls == [["findmnt", "-M", str(mp)]]

    def test_ensure_mounted_retries_mount_with_subprocess(self, tmp_path: Path) -> None:
        mp = tmp_path / "disc_mount"
        mp.mkdir()
        job = types.SimpleNamespace(mountpoint=str(mp))

        calls: list[list[str]] = []
        # 1st findmnt -> 1 (not mounted), then mount -> 0, then findmnt -> 0
        rcs = iter([1, 0, 0])

        def fake_run(cmd: list[str], **kwargs) -> types.SimpleNamespace:
            calls.append(cmd)
            return types.SimpleNamespace(returncode=next(rcs))

        with (
            patch("arm.identify.subprocess.run", side_effect=fake_run),
            patch("os.system", side_effect=AssertionError("os.system must not be called")),
        ):
            assert identify._ensure_mounted(job, retries=2, retry_delay=0.0) is True

        assert calls == [
            ["findmnt", "-M", str(mp)],
            ["mount", str(mp)],
            ["findmnt", "-M", str(mp)],
        ]


# ---------------------------------------------------------------------------
# arm/identify_original.py — subprocess.run(["umount", ...])
# ---------------------------------------------------------------------------


class TestIdentifyOriginalSubprocess:
    def test_identify_unmounts_via_subprocess_not_os_system(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Stub ARM container-only dependencies so identify_original can be imported in unit tests
        fake_cfg = types.ModuleType("arm.config.config")
        fake_cfg.arm_config = {"GET_VIDEO_TITLE": False}
        fake_models = types.ModuleType("arm.models")
        fake_models.Job = object
        fake_utils = types.ModuleType("arm.ripper.utils")
        fake_utils.find_file = lambda *a, **kw: None
        fake_ph = types.ModuleType("arm.ripper.ProcessHandler")
        fake_ph.arm_subprocess = lambda *a, **kw: None
        fake_ui = types.ModuleType("arm.ui")
        fake_ui.db = types.SimpleNamespace(session=types.SimpleNamespace(commit=lambda: None))
        fake_ui.utils = types.ModuleType("arm.ui.utils")
        fake_pydvdid = types.ModuleType("pydvdid")
        fake_xmltodict = types.ModuleType("xmltodict")

        stubs = {
            "pydvdid": fake_pydvdid,
            "xmltodict": fake_xmltodict,
            "arm.config": types.ModuleType("arm.config"),
            "arm.config.config": fake_cfg,
            "arm.models": fake_models,
            "arm.ripper": types.ModuleType("arm.ripper"),
            "arm.ripper.utils": fake_utils,
            "arm.ripper.ProcessHandler": fake_ph,
            "arm.ui": fake_ui,
            "arm.ui.utils": fake_ui.utils,
        }
        for name, mod in stubs.items():
            monkeypatch.setitem(sys.modules, name, mod)
        monkeypatch.delitem(sys.modules, "arm.identify_original", raising=False)

        import arm.identify_original as identify_original

        job = types.SimpleNamespace(
            devpath="/dev/sr0; rm -rf /",
            mountpoint="/mnt/sr0",
            disctype="data",
            get_disc_type=lambda *a: None,
        )

        umount_calls: list[list[str]] = []

        def fake_run(cmd: list[str], **kwargs) -> types.SimpleNamespace:
            umount_calls.append(cmd)
            assert kwargs.get("check") is False
            return types.SimpleNamespace(returncode=0)

        with (
            patch.object(identify_original, "check_mount", return_value=False),
            patch.object(identify_original.subprocess, "run", side_effect=fake_run),
            patch("os.system", side_effect=AssertionError("os.system must not be called")),
        ):
            identify_original.identify(job)

        assert umount_calls == [["umount", "/dev/sr0; rm -rf /"]]


# ---------------------------------------------------------------------------
# arm/post_rip.py — path traversal & symlink protection
# ---------------------------------------------------------------------------


class TestPostRipSecurity:
    def test_sanitizes_episode_code(self, tmp_path: Path) -> None:
        (tmp_path / "title_t00.mkv").write_bytes(b"video")
        manifest = {
            "title": "Test Show",
            "episodes": [
                {
                    "title_index": 0,
                    "season_number": 1,
                    "episode_number": 1,
                    "episode_code": "S01E01:Part*1?",
                    "episode_name": "Pilot",
                }
            ],
        }
        plan = post_rip.plan_renames(tmp_path, manifest)
        assert len(plan) == 1
        assert plan[0].destination.name == "Test Show - S01E01Part1 - Pilot.mkv"

    @pytest.mark.parametrize("bad_code", ["../escape", "a/b", "a\\b", ".."])
    def test_rejects_traversal_in_episode_code(self, tmp_path: Path, bad_code: str) -> None:
        (tmp_path / "title_t00.mkv").write_bytes(b"video")
        manifest = {
            "title": "Test Show",
            "episodes": [
                {
                    "title_index": 0,
                    "season_number": 1,
                    "episode_number": 1,
                    "episode_code": bad_code,
                }
            ],
        }
        with pytest.raises(ValueError, match="Unsafe episode_code"):
            post_rip.plan_renames(tmp_path, manifest)

    @pytest.mark.parametrize("bad_season", ["../1", "1/2", "1\\2", ".."])
    def test_rejects_traversal_in_season(self, tmp_path: Path, bad_season: str) -> None:
        (tmp_path / "title_t00.mkv").write_bytes(b"video")
        manifest = {
            "title": "Test Show",
            "episodes": [
                {
                    "title_index": 0,
                    "season_number": bad_season,
                    "episode_number": 1,
                }
            ],
        }
        with pytest.raises(ValueError, match="Unsafe season_number"):
            post_rip.plan_renames(tmp_path, manifest)

    def test_skips_symlink_source_files_and_symlink_rip_dir(self, tmp_path: Path) -> None:
        outside = tmp_path / "outside.mkv"
        outside.write_bytes(b"secret")
        rip_dir = tmp_path / "rip"
        rip_dir.mkdir()
        (rip_dir / "title_t00.mkv").symlink_to(outside)

        manifest = {
            "title": "Test Show",
            "episodes": [{"title_index": 0, "season_number": 1, "episode_number": 1}],
        }
        assert post_rip.plan_renames(rip_dir, manifest) == []
        assert post_rip.rename_rip_dir(rip_dir, manifest) == []

        sym_dir = tmp_path / "sym_rip"
        sym_dir.symlink_to(rip_dir)
        assert post_rip.plan_renames(sym_dir, manifest) == []
        assert post_rip.rename_rip_dir(sym_dir, manifest) == []

    def test_blocks_symlinked_season_dir_escape(self, tmp_path: Path) -> None:
        outside_dir = tmp_path / "outside"
        outside_dir.mkdir()
        rip_dir = tmp_path / "rip"
        rip_dir.mkdir()
        (rip_dir / "title_t00.mkv").write_bytes(b"video")
        (rip_dir / "Season 01").symlink_to(outside_dir)

        manifest = {
            "title": "Test Show",
            "episodes": [{"title_index": 0, "season_number": 1, "episode_number": 1}],
        }
        with pytest.raises(ValueError, match="escapes rip_dir"):
            post_rip.plan_renames(rip_dir, manifest)
        with pytest.raises(ValueError, match="escapes rip_dir"):
            post_rip.rename_rip_dir(rip_dir, manifest)


# ---------------------------------------------------------------------------
# arm/identify_ovid.py — URL encoding, token perms warning, HTTPS enforcement
# ---------------------------------------------------------------------------


class TestIdentifyOvidSecurity:
    def test_lookup_api_url_encodes_fingerprint(self) -> None:
        fake_resp = types.SimpleNamespace(status_code=404, json=lambda: {})
        with patch("arm.identify_ovid.requests.get", return_value=fake_resp) as mock_get:
            identify_ovid._lookup_api("../../etc/passwd?x=1#frag", "https://api.oviddb.org")

        called_url = mock_get.call_args.args[0]
        assert called_url == "https://api.oviddb.org/v1/disc/..%2F..%2Fetc%2Fpasswd%3Fx%3D1%23frag"

    def test_get_api_token_warns_on_permissive_mode(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, tmp_path: Path
    ) -> None:
        monkeypatch.delenv("OVID_API_TOKEN", raising=False)
        token_file = tmp_path / ".ovid_token"
        token_file.write_text("tok-secret\n")
        os.chmod(token_file, 0o644)

        orig_open = open

        def fake_open(path, *args, **kwargs):
            if path == "/home/arm/ovid/.ovid_token":
                return orig_open(token_file, *args, **kwargs)
            return orig_open(path, *args, **kwargs)

        with (
            patch("arm.identify_ovid.os.stat", return_value=os.stat(token_file)),
            patch("builtins.open", side_effect=fake_open),
            caplog.at_level(logging.WARNING, logger="arm.identify_ovid"),
        ):
            tok = identify_ovid._get_api_token()

        assert tok == "tok-secret"
        assert any("overly permissive mode" in r.message for r in caplog.records)

    def test_get_api_token_no_warning_on_0600(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, tmp_path: Path
    ) -> None:
        monkeypatch.delenv("OVID_API_TOKEN", raising=False)
        token_file = tmp_path / ".ovid_token"
        token_file.write_text("tok-secret\n")
        os.chmod(token_file, 0o600)

        orig_open = open

        def fake_open(path, *args, **kwargs):
            if path == "/home/arm/ovid/.ovid_token":
                return orig_open(token_file, *args, **kwargs)
            return orig_open(path, *args, **kwargs)

        with (
            patch("arm.identify_ovid.os.stat", return_value=os.stat(token_file)),
            patch("builtins.open", side_effect=fake_open),
            caplog.at_level(logging.WARNING, logger="arm.identify_ovid"),
        ):
            tok = identify_ovid._get_api_token()

        assert tok == "tok-secret"
        assert not any("overly permissive mode" in r.message for r in caplog.records)

    def test_submit_to_ovid_blocks_external_http(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("OVID_API_TOKEN", "secret-jwt")
        monkeypatch.delenv("OVID_ALLOW_INSECURE_HTTP", raising=False)

        with patch("arm.identify_ovid.requests.post") as mock_post:
            ok = identify_ovid.submit_to_ovid(
                "sha256:abc",
                "dvd",
                api_url="http://api.example.com:8000",
            )
        assert ok is False
        mock_post.assert_not_called()

    def test_submit_to_ovid_allows_insecure_http_with_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("OVID_API_TOKEN", "secret-jwt")
        monkeypatch.setenv("OVID_ALLOW_INSECURE_HTTP", "1")
        fake_resp = types.SimpleNamespace(status_code=201, text="")

        with patch("arm.identify_ovid.requests.post", return_value=fake_resp) as mock_post:
            ok = identify_ovid.submit_to_ovid(
                "sha256:abc",
                "dvd",
                api_url="http://api.example.com:8000",
            )
        assert ok is True
        mock_post.assert_called_once()

    def test_submit_full_to_ovid_blocks_external_http(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("OVID_API_TOKEN", "secret-jwt")
        monkeypatch.delenv("OVID_ALLOW_INSECURE_HTTP", raising=False)

        with patch("arm.identify_ovid.requests.post") as mock_post:
            ok = identify_ovid.submit_full_to_ovid(
                "/mnt/sr0",
                title="Test",
                year=2020,
                api_url="http://api.example.com:8000",
                disc_snapshot={"structure": MagicMock(), "identity_set": None},
            )
        assert ok is False
        mock_post.assert_not_called()
