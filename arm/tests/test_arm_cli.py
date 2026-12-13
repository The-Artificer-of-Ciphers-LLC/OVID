"""Unit tests for ovid-arm package metadata, installer, doctor, and CLI."""

from __future__ import annotations

import json
import os
import stat
import tomllib
from pathlib import Path
from unittest.mock import MagicMock, patch

from click.testing import CliRunner

from arm import __version__, cli, installer, pending_queue


class TestPyprojectMetadata:
    def test_pyproject_toml_valid_and_complete(self) -> None:
        pyproject_path = Path(__file__).resolve().parent.parent / "pyproject.toml"
        data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

        project = data["project"]
        assert project["name"] == "ovid-arm"
        assert project["version"] == __version__ == "0.5.0"
        assert project["readme"] == "README.md"
        assert project["license"] == "AGPL-3.0-or-later"
        assert project["requires-python"] == ">=3.11"
        assert set(project["dependencies"]) == {
            "ovid-client>=0.5.0",
            "click>=8.0",
            "requests>=2.28",
            "rich>=13.0",
        }
        assert project["scripts"]["ovid-arm"] == "ovid_arm.cli:main"
        assert project["urls"]["Homepage"] == "https://oviddb.org"
        assert (
            project["urls"]["Documentation"]
            == "https://the-artificer-of-ciphers-llc.github.io/OVID/arm-integration/"
        )
        assert (
            project["urls"]["Repository"]
            == "https://github.com/The-Artificer-of-Ciphers-LLC/OVID"
        )
        assert project["urls"]["Funding"] == "https://github.com/sponsors/trek-e"
        assert data["tool"]["setuptools"]["packages"] == ["ovid_arm"]
        assert data["tool"]["setuptools"]["package-dir"] == {"ovid_arm": "."}


class TestInstaller:
    def test_bare_metal_install_idempotent_and_uninstall(self, tmp_path: Path) -> None:
        ripper_dir = tmp_path / "ripper"
        ripper_dir.mkdir()
        original_src = 'def identify(job):\n    return "native"\n'
        (ripper_dir / "identify.py").write_text(original_src, encoding="utf-8")

        res1 = installer.install_bare_metal(str(ripper_dir))
        assert res1["mode"] == "bare-metal"
        assert res1["backup_created"] is True
        assert (ripper_dir / "identify_original.py").read_text(encoding="utf-8") == original_src
        assert installer._OVID_SHIM_MARKER in (ripper_dir / "identify.py").read_text(
            encoding="utf-8"
        )
        for name in ("identify.py", "identify_ovid.py", "pending_queue.py", "post_rip.py"):
            assert (ripper_dir / name).is_file()

        # Re-installing even with force=True must NOT overwrite identify_original.py
        # with the OVID shim.
        res2 = installer.install_bare_metal(str(ripper_dir), force=True)
        assert res2["backup_created"] is False
        assert (ripper_dir / "identify_original.py").read_text(encoding="utf-8") == original_src

        un = installer.uninstall_bare_metal(str(ripper_dir))
        assert un["restored"] is True
        assert (ripper_dir / "identify.py").read_text(encoding="utf-8") == original_src
        for name in (
            "identify_ovid.py",
            "pending_queue.py",
            "post_rip.py",
            "identify_original.py",
        ):
            assert not (ripper_dir / name).exists()

    def test_check_identify_contract(self, tmp_path: Path) -> None:
        good_dvd = tmp_path / "good_dvd.py"
        good_dvd.write_text("def identify_dvd(job):\n    pass\n", encoding="utf-8")
        assert installer._check_identify_contract(good_dvd) is True

        bad = tmp_path / "bad.py"
        bad.write_text("def something_else():\n    pass\n", encoding="utf-8")
        assert installer._check_identify_contract(bad) is False

        broken = tmp_path / "broken.py"
        broken.write_text("def broken(:\n", encoding="utf-8")
        assert installer._check_identify_contract(broken) is False

    def test_stage_docker_dir(self, tmp_path: Path) -> None:
        target = tmp_path / "ovid-stage"
        res = installer.stage_docker_dir(str(target))
        assert res["mode"] == "docker"
        assert (target / "state").is_dir()
        for name in (
            "identify.py",
            "identify_ovid.py",
            "pending_queue.py",
            "post_rip.py",
            "entrypoint_wrapper.sh",
        ):
            assert (target / name).is_file()
        mode = stat.S_IMODE(os.stat(target / "entrypoint_wrapper.sh").st_mode)
        assert mode & 0o111 == 0o111


class TestDoctor:
    def test_run_doctor_pass_and_cli(self, tmp_path: Path) -> None:
        ripper_dir = tmp_path / "ripper"
        ripper_dir.mkdir()
        (ripper_dir / "identify_original.py").write_text(
            "def identify(job):\n    pass\n", encoding="utf-8"
        )
        state_dir = tmp_path / "state"
        state_dir.mkdir()

        ok_resp = MagicMock(status_code=200)
        with patch("arm.installer.requests.get", return_value=ok_resp):
            checks = installer.run_doctor(
                api_url="http://localhost:8000",
                token="secret-token",
                arm_ripper_dir=str(ripper_dir),
                state_dir=str(state_dir),
            )

        by_name = {c["name"]: c for c in checks}
        assert by_name["ovid_client"]["status"] == "pass"
        assert by_name["libdvdread"]["status"] in ("pass", "warn")
        assert by_name["api_health"]["status"] == "pass"
        assert by_name["api_token"]["status"] == "pass"
        assert by_name["arm_hook"]["status"] == "pass"
        assert by_name["state_dir"]["status"] == "pass"

        runner = CliRunner()
        with patch("arm.installer.requests.get", return_value=ok_resp):
            result = runner.invoke(
                cli.main,
                [
                    "doctor",
                    "--api-url",
                    "http://localhost:8000",
                    "--token",
                    "secret-token",
                    "--arm-dir",
                    str(ripper_dir),
                    "--state-dir",
                    str(state_dir),
                    "--json",
                ],
            )
        assert result.exit_code == 0
        parsed = json.loads(result.output)
        assert len(parsed) == 6

    def test_doctor_exits_1_on_failure(self, tmp_path: Path) -> None:
        runner = CliRunner()
        bad_resp = MagicMock(status_code=503)
        with patch("arm.installer.requests.get", return_value=bad_resp):
            result = runner.invoke(
                cli.main,
                [
                    "doctor",
                    "--api-url",
                    "http://localhost:8000",
                    "--arm-dir",
                    str(tmp_path / "missing-arm"),
                    "--state-dir",
                    str(tmp_path / "missing-state"),
                ],
            )
        assert result.exit_code == 1


class TestCliCommands:
    def test_lookup_hit_and_miss(self) -> None:
        runner = CliRunner()
        hit = {
            "fingerprint": "dvdread1-abc",
            "title": "The Matrix",
            "year": 1999,
            "video_type": "movie",
            "confidence": "high",
            "episodes": [],
            "extras": [],
        }
        with patch("arm.identify_ovid.lookup_ovid", return_value=hit):
            res = runner.invoke(cli.main, ["lookup", "/dev/sr0", "--json"])
        assert res.exit_code == 0
        assert json.loads(res.output)["title"] == "The Matrix"

        with patch("arm.identify_ovid.lookup_ovid", return_value=None):
            res_miss = runner.invoke(cli.main, ["lookup", "/dev/sr0"])
        assert res_miss.exit_code == 1

    def test_rename_dry_run_and_execute(self, tmp_path: Path) -> None:
        rip_dir = tmp_path / "rips"
        rip_dir.mkdir()
        (rip_dir / "title_t00.mkv").write_bytes(b"ep1")
        manifest_path = tmp_path / "manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "title": "Doctor Who",
                    "episodes": [
                        {
                            "title_index": 0,
                            "season_number": 1,
                            "episode_number": 1,
                            "episode_name": "Rose",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        runner = CliRunner()
        dry = runner.invoke(
            cli.main,
            ["rename", str(rip_dir), "--manifest", str(manifest_path), "--dry-run", "--json"],
        )
        assert dry.exit_code == 0
        plan = json.loads(dry.output)
        assert len(plan) == 1
        assert (rip_dir / "title_t00.mkv").exists()

        exec_res = runner.invoke(
            cli.main,
            ["rename", str(rip_dir), "--manifest", str(manifest_path)],
        )
        assert exec_res.exit_code == 0
        assert not (rip_dir / "title_t00.mkv").exists()
        assert (rip_dir / "Season 01" / "Doctor Who - S01E01 - Rose.mkv").is_file()

    def test_pending_list_submit_and_clear(self, tmp_path: Path) -> None:
        state_dir = tmp_path / "state"
        state_dir.mkdir()
        entries = [
            {
                "fingerprint": "dvdread1-auto",
                "fingerprint_aliases": ["dvd1-auto"],
                "disc_format": "dvd",
                "arm_title": "Heat",
                "arm_year": "1995",
                "arm_imdb_id": "tt0113277",
                "arm_video_type": "movie",
                "fingerprint_json": {
                    "fingerprint": "dvdread1-auto",
                    "disc_format": "dvd",
                    "titles": [],
                },
            },
            {
                "fingerprint": "bd2-fallback",
                "fingerprint_aliases": [],
                "disc_format": "bluray",
                "arm_title": "",
                "arm_year": "",
                "arm_imdb_id": "",
                "arm_video_type": "",
                "fingerprint_json": None,
            },
        ]
        (state_dir / "pending.json").write_text(json.dumps(entries), encoding="utf-8")

        runner = CliRunner()
        list_res = runner.invoke(
            cli.main, ["pending", "list", "--state-dir", str(state_dir), "--json"]
        )
        assert list_res.exit_code == 0
        assert len(json.loads(list_res.output)) == 2

        posted: list[tuple[str, dict]] = []

        def fake_post(url: str, json: dict, headers: dict, timeout: int):  # noqa: A002
            posted.append((url, json))
            return MagicMock(status_code=201)

        with patch("arm.cli.requests.post", side_effect=fake_post):
            submit_res = runner.invoke(
                cli.main,
                [
                    "pending",
                    "submit",
                    "--api-url",
                    "http://localhost:8000",
                    "--token",
                    "tok",
                    "--state-dir",
                    str(state_dir),
                    "--auto",
                ],
            )
        assert submit_res.exit_code == 0
        assert posted[0][0] == "http://localhost:8000/v1/disc"
        assert posted[0][1]["title"] == "Heat"
        assert posted[0][1]["year"] == 1995
        assert posted[1][0] == "http://localhost:8000/v1/disc/register"
        assert posted[1][1]["fingerprint"] == "bd2-fallback"
        assert pending_queue.load_pending_discs(state_dir=str(state_dir)) == []

        # Test clear --fingerprint and clear --all
        (state_dir / "pending.json").write_text(json.dumps(entries), encoding="utf-8")
        clear_one = runner.invoke(
            cli.main,
            ["pending", "clear", "--fingerprint", "dvdread1-auto", "--state-dir", str(state_dir)],
        )
        assert clear_one.exit_code == 0
        remaining = pending_queue.load_pending_discs(state_dir=str(state_dir))
        assert [e["fingerprint"] for e in remaining] == ["bd2-fallback"]

        clear_all = runner.invoke(
            cli.main,
            ["pending", "clear", "--all", "--state-dir", str(state_dir)],
        )
        assert clear_all.exit_code == 0
        assert pending_queue.load_pending_discs(state_dir=str(state_dir)) == []
