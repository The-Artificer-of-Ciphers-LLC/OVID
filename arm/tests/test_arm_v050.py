"""Tests for v0.5.0 Phase 1 ARM integration (#94):
- Rich OVID result extraction, full submit, and manifest writing (arm.identify_ovid)
- Rich ARM Job column mapping & OVID_SUBMIT_MODE routing (arm.identify)
- Local pending disc queue (arm.pending_queue)
- Post-rip Plex/Jellyfin/Emby track renamer (arm.post_rip)
"""

from __future__ import annotations

import json
import types
from pathlib import Path

import requests as requests_module

from arm import identify, identify_ovid, pending_queue, post_rip


def _fake_job(**overrides):
    defaults = dict(
        job_id=42,
        mountpoint="/mnt/dev/sr0",
        devpath="",
        disctype=None,
        label="DW_S23_D1",
        title=None,
        title_auto=None,
        year=None,
        year_auto=None,
        video_type=None,
        video_type_auto=None,
        imdb_id=None,
        imdb_id_auto=None,
        hasnicetitle=False,
    )
    defaults.update(overrides)
    return types.SimpleNamespace(**defaults)


# ---------------------------------------------------------------------------
# 1. arm.identify_ovid._extract_result, submit_full_to_ovid, save_ovid_manifest
# ---------------------------------------------------------------------------


class TestExtractResultRichMetadata:
    def test_extracts_rich_fields_and_extras_preserving_legacy_keys(self):
        data = {
            "confidence": "high",
            "format": "UHD Blu-ray",
            "edition_name": "Limited Collector's Edition",
            "disc_number": 1,
            "total_discs": 4,
            "disc_set": {"name": "Season 23 Collection"},
            "release": {
                "title": "Doctor Who",
                "year": 1986,
                "imdb_id": "tt0056751",
                "tmdb_id": 121,
                "content_type": "tv_series",
            },
            "titles": [
                {
                    "title_index": 0,
                    "title_type": "play_all",
                    "display_name": "Play All Episodes",
                    "duration_secs": 6000,
                },
                {
                    "title_index": 5,
                    "title_type": "behind_the_scenes",
                    "display_name": "Making of The Trial",
                    "duration_secs": 900,
                },
                {
                    "title_index": 2,
                    "title_type": "episode",
                    "season_number": 23,
                    "episode_number": 2,
                    "episode_name": "The Mysterious Planet (2)",
                    "duration_secs": 1500,
                },
                {
                    "title_index": 1,
                    "title_type": "episode",
                    "season_number": 23,
                    "episode_number": 1,
                    "episode_name": "The Mysterious Planet (1)",
                    "duration_secs": 1500,
                },
                {
                    "title_index": 3,
                    "title_type": "deleted_scenes",
                    "display_name": "Deleted Scenes",
                    "duration_secs": 300,
                },
                {
                    "title_index": 4,
                    "title_type": "",
                    "display_name": None,
                    "duration_secs": 15,
                },
                {
                    "title_index": 6,
                    "title_type": "main_feature",
                    "display_name": "Main Feature",
                    "duration_secs": 5400,
                },
            ],
        }

        res = identify_ovid._extract_result("bd2-dw23", data)

        assert res["fingerprint"] == "bd2-dw23"
        assert res["video_type"] == "UHD Blu-ray"  # backward compat
        assert res["disc_format"] == "UHD Blu-ray"
        assert res["content_type"] == "tv_series"
        assert res["arm_video_type"] == "series"
        assert res["arm_disctype"] == "bluray"
        assert res["edition_name"] == "Limited Collector's Edition"
        assert res["disc_number"] == 1
        assert res["total_discs"] == 4
        assert res["disc_set"] == {"name": "Season 23 Collection"}

        assert [ep["title_index"] for ep in res["episodes"]] == [1, 2]
        assert [ex["title_index"] for ex in res["extras"]] == [3, 5]
        assert res["extras"][0] == {
            "title_index": 3,
            "display_name": "Deleted Scenes",
            "title_type": "deleted_scenes",
            "duration_secs": 300,
        }

    def test_dvd_movie_defaults(self):
        data = {
            "confidence": "medium",
            "format": "DVD",
            "release": {"title": "Blade Runner", "year": 1982, "content_type": "movie"},
            "titles": [],
        }
        res = identify_ovid._extract_result("dvd1-br", data)
        assert res["arm_video_type"] == "movie"
        assert res["arm_disctype"] == "dvd"
        assert res["extras"] == []


class TestSubmitFullToOvid:
    def test_posts_normalized_payload_and_returns_true_on_201(self, monkeypatch):
        monkeypatch.setenv("OVID_API_TOKEN", "secret-jwt")

        import ovid.cli as ovid_cli
        import ovid.disc_structure as ovid_ds
        import ovid.submission as ovid_sub

        monkeypatch.setattr(ovid_cli, "_open_disc", lambda p: types.SimpleNamespace())
        monkeypatch.setattr(ovid_cli, "_disc_identity_set", lambda d: None)
        monkeypatch.setattr(ovid_ds, "normalize_disc_structure", lambda d: "STRUCT")

        captured = {}

        def _fake_build(structure, metadata, identity_set=None):
            captured["metadata"] = metadata
            return {"fingerprint": "dvd1-abc", "release": {"title": metadata.title}}

        monkeypatch.setattr(ovid_sub, "build_submit_payload", _fake_build)

        def _fake_post(url, json=None, headers=None, timeout=None):
            captured["url"] = url
            captured["json"] = json
            captured["headers"] = headers
            captured["timeout"] = timeout
            return types.SimpleNamespace(status_code=201, text="")

        monkeypatch.setattr(requests_module, "post", _fake_post)

        ok = identify_ovid.submit_full_to_ovid(
            "/mnt/dev/sr0",
            title="The Matrix",
            year="1999",
            imdb_id="tt0133093",
            api_url="http://ovid:8000",
        )
        assert ok is True
        assert captured["url"] == "http://ovid:8000/v1/disc"
        assert captured["headers"] == {"Authorization": "Bearer secret-jwt"}
        assert captured["timeout"] == identify_ovid._TIMEOUT_SECONDS
        assert captured["metadata"].year == 1999

    def test_returns_false_without_raising_on_timeout(self, monkeypatch):
        monkeypatch.setenv("OVID_API_TOKEN", "secret-jwt")

        import ovid.cli as ovid_cli
        import ovid.disc_structure as ovid_ds
        import ovid.submission as ovid_sub

        monkeypatch.setattr(ovid_cli, "_open_disc", lambda p: types.SimpleNamespace())
        monkeypatch.setattr(ovid_cli, "_disc_identity_set", lambda d: None)
        monkeypatch.setattr(ovid_ds, "normalize_disc_structure", lambda d: "STRUCT")
        monkeypatch.setattr(
            ovid_sub, "build_submit_payload", lambda s, m, identity_set=None: {}
        )

        def _raise_timeout(*args, **kwargs):
            raise requests_module.exceptions.Timeout("timed out")

        monkeypatch.setattr(requests_module, "post", _raise_timeout)

        assert (
            identify_ovid.submit_full_to_ovid(
                "/mnt/dev/sr0", title="Test", year=2000
            )
            is False
        )


class TestSaveOvidManifest:
    def test_writes_manifest_atomically(self, tmp_path):
        result = {
            "fingerprint": "dvd1-xyz",
            "title": "Doctor Who",
            "year": 1986,
            "edition_name": "Collection",
            "disc_number": 1,
            "total_discs": 4,
            "episodes": [{"title_index": 1, "season_number": 23, "episode_number": 1}],
            "extras": [{"title_index": 2, "display_name": "Featurette"}],
        }
        path = identify_ovid.save_ovid_manifest(
            result, state_dir=str(tmp_path), job_id=99
        )
        assert path is not None
        loaded = json.loads(Path(path).read_text(encoding="utf-8"))
        assert Path(path).name == "ovid_manifest_99.json"
        assert loaded["title"] == "Doctor Who"
        assert loaded["episodes"] == result["episodes"]
        assert loaded["extras"] == result["extras"]

    def test_returns_none_when_unwritable(self, tmp_path):
        blocker = tmp_path / "not_a_dir"
        blocker.write_text("x", encoding="utf-8")
        assert (
            identify_ovid.save_ovid_manifest(
                {"fingerprint": "fp"}, state_dir=str(blocker)
            )
            is None
        )


# ---------------------------------------------------------------------------
# 2. arm.identify._try_ovid & OVID_SUBMIT_MODE
# ---------------------------------------------------------------------------


class TestIdentifyRichIntegration:
    def test_try_ovid_populates_job_columns_and_manifest(self, monkeypatch, tmp_path):
        monkeypatch.setenv("OVID_STATE_DIR", str(tmp_path))
        monkeypatch.setattr(
            identify,
            "lookup_ovid",
            lambda disc_path, api_url="": {
                "fingerprint": "bd1-dw",
                "title": "Doctor Who",
                "year": 1986,
                "imdb_id": "tt0056751",
                "confidence": "high",
                "video_type": "Blu-ray",
                "arm_video_type": "series",
                "arm_disctype": "bluray",
                "episodes": [{"title_index": 1, "season_number": 23, "episode_number": 1}],
                "extras": [],
            },
        )

        job = _fake_job(job_id=77, disctype="unknown")
        hit, fp, aliases = identify._try_ovid(job, "/mnt/dev/sr0")

        assert (hit, fp, aliases) == (True, "bd1-dw", [])
        assert job.title == "Doctor Who"
        assert job.title_auto == "Doctor Who"
        assert job.year == "1986"
        assert job.year_auto == "1986"
        assert job.video_type == "series"
        assert job.video_type_auto == "series"
        assert job.imdb_id == "tt0056751"
        assert job.imdb_id_auto == "tt0056751"
        assert job.disctype == "bluray"
        assert job.hasnicetitle is True
        assert (tmp_path / "ovid_manifest_77.json").is_file()

    def test_submit_mode_auto_uses_full_submit_and_falls_back(self, monkeypatch):
        monkeypatch.delenv("OVID_ENABLED", raising=False)
        monkeypatch.delenv("OVID_STATE_DIR", raising=False)
        monkeypatch.setenv("OVID_SUBMIT_MODE", "auto")

        monkeypatch.setattr(identify, "_ensure_mounted", lambda job: True)
        monkeypatch.setattr(identify, "lookup_ovid", lambda p, api_url="": None)
        monkeypatch.setattr(
            identify, "fingerprint_disc_with_identity", lambda p: ("dvd1-a", [])
        )

        def _fake_orig_identify(job):
            job.hasnicetitle = True
            job.title = "Inception"
            job.year = "2010"
            job.imdb_id = "tt1375666"
            job.video_type = "movie"
            return job

        monkeypatch.setattr(
            identify,
            "_load_original",
            lambda: types.SimpleNamespace(identify=_fake_orig_identify),
        )

        full_calls = []
        reg_calls = []

        monkeypatch.setattr(
            identify,
            "submit_full_to_ovid",
            lambda disc_path, **kw: full_calls.append((disc_path, kw)) or False,
        )
        monkeypatch.setattr(
            identify,
            "submit_to_ovid",
            lambda **kw: reg_calls.append(kw) or True,
        )

        job = _fake_job(disctype="dvd")
        identify.identify(job)

        assert len(full_calls) == 1
        assert full_calls[0][1]["title"] == "Inception"
        assert len(reg_calls) == 1
        assert reg_calls[0]["fingerprint"] == "dvd1-a"

    def test_submit_mode_off_skips_api_and_records_pending(self, monkeypatch, tmp_path):
        monkeypatch.delenv("OVID_ENABLED", raising=False)
        monkeypatch.setenv("OVID_SUBMIT_MODE", "off")
        monkeypatch.setenv("OVID_STATE_DIR", str(tmp_path))

        monkeypatch.setattr(identify, "_ensure_mounted", lambda job: True)
        monkeypatch.setattr(identify, "lookup_ovid", lambda p, api_url="": None)
        monkeypatch.setattr(
            identify, "fingerprint_disc_with_identity", lambda p: ("dvd1-off", ["a1"])
        )
        monkeypatch.setattr(
            identify,
            "_load_original",
            lambda: types.SimpleNamespace(identify=lambda j: j),
        )

        api_called = []
        monkeypatch.setattr(
            identify, "submit_to_ovid", lambda **kw: api_called.append(kw) or True
        )
        monkeypatch.setattr(
            identify, "submit_full_to_ovid", lambda *a, **kw: api_called.append(kw) or True
        )

        job = _fake_job(title="Unknown Guess", year="2001", disctype="dvd")
        identify.identify(job)

        assert api_called == []
        pending = pending_queue.load_pending_discs(state_dir=str(tmp_path))
        assert len(pending) == 1
        assert pending[0]["fingerprint"] == "dvd1-off"
        assert pending[0]["arm_title"] == "Unknown Guess"


# ---------------------------------------------------------------------------
# 3. arm.pending_queue
# ---------------------------------------------------------------------------


class TestPendingQueue:
    def test_round_trip_dedup_and_remove(self, tmp_path):
        state_dir = str(tmp_path)
        assert pending_queue.load_pending_discs(state_dir=state_dir) == []

        assert pending_queue.record_pending_disc(
            "",
            fingerprint="dvd1-111",
            fingerprint_aliases=["dvdread1-111"],
            disc_format="dvd",
            disc_label="DISC_1",
            arm_title="First Guess",
            arm_year="1995",
            state_dir=state_dir,
        )
        # Update same fingerprint — should deduplicate
        assert pending_queue.record_pending_disc(
            "",
            fingerprint="dvd1-111",
            arm_title="Better Guess",
            arm_year="1996",
            state_dir=state_dir,
        )
        entries = pending_queue.load_pending_discs(state_dir=state_dir)
        assert len(entries) == 1
        assert entries[0]["arm_title"] == "Better Guess"

        assert pending_queue.remove_pending_disc("dvd1-111", state_dir=state_dir) is True
        assert pending_queue.remove_pending_disc("dvd1-111", state_dir=state_dir) is False
        assert pending_queue.load_pending_discs(state_dir=state_dir) == []


class TestPreUnmountSnapshotTiming:
    """Regression tests for pre-unmount disc snapshot capture before original.identify()."""

    def _setup_disc_mocks(self, monkeypatch, disc_dir: Path):
        import ovid.cli as ovid_cli
        import ovid.disc_structure as ovid_ds
        import ovid.submission as ovid_sub

        fake_disc = types.SimpleNamespace(
            fingerprint="dvd1-preunmount",
            format="DVD",
            _identity_set=None,
        )
        fake_structure = types.SimpleNamespace(
            fingerprint="dvd1-preunmount",
            format="DVD",
        )
        fake_fp_json = {
            "fingerprint": "dvd1-preunmount",
            "format": "DVD",
            "titles": [{"title_index": 0, "duration_secs": 5400}],
        }

        def _open_only_if_mounted(path: str):
            if not Path(path).exists():
                raise FileNotFoundError(f"Disc unmounted: {path}")
            return fake_disc

        monkeypatch.setattr(ovid_cli, "_open_disc", _open_only_if_mounted)
        monkeypatch.setattr(ovid_cli, "_disc_identity_set", lambda d: None)
        monkeypatch.setattr(ovid_ds, "normalize_disc_structure", lambda d: fake_structure)
        monkeypatch.setattr(
            ovid_ds, "to_fingerprint_json", lambda s, identity_set=None: fake_fp_json
        )
        monkeypatch.setattr(
            ovid_sub,
            "build_submit_payload",
            lambda structure, metadata, identity_set=None: {
                "fingerprint": structure.fingerprint,
                "format": structure.format,
                "release": {"title": metadata.title, "year": metadata.year},
                "titles": [{"title_index": 0, "duration_secs": 5400}],
            },
        )
        return fake_fp_json

    def test_capture_disc_snapshot_handles_errors_gracefully(self, monkeypatch, tmp_path):
        assert identify_ovid.capture_disc_snapshot("") is None

        import ovid.cli as ovid_cli

        monkeypatch.setattr(
            ovid_cli,
            "_open_disc",
            lambda p: (_ for _ in ()).throw(FileNotFoundError("gone")),
        )
        assert identify_ovid.capture_disc_snapshot(str(tmp_path / "missing")) is None

    def test_auto_mode_submits_full_structure_after_unmount(self, monkeypatch, tmp_path):
        import shutil

        disc_dir = tmp_path / "mnt_sr0"
        disc_dir.mkdir()
        self._setup_disc_mocks(monkeypatch, disc_dir)

        monkeypatch.delenv("OVID_ENABLED", raising=False)
        monkeypatch.setenv("OVID_SUBMIT_MODE", "auto")
        monkeypatch.setenv("OVID_API_TOKEN", "secret-jwt")
        monkeypatch.setenv("OVID_STATE_DIR", str(tmp_path / "state"))

        monkeypatch.setattr(identify, "_ensure_mounted", lambda job: True)
        monkeypatch.setattr(identify, "lookup_ovid", lambda p, api_url="": None)
        monkeypatch.setattr(
            identify,
            "fingerprint_disc_with_identity",
            lambda p: ("dvd1-preunmount", []),
        )
        monkeypatch.setattr(
            identify, "capture_disc_snapshot", identify_ovid.capture_disc_snapshot
        )
        monkeypatch.setattr(
            identify, "submit_full_to_ovid", identify_ovid.submit_full_to_ovid
        )

        def _fake_orig_identify(job):
            # Simulate original.identify() unmounting the drive before returning
            shutil.rmtree(disc_dir)
            job.hasnicetitle = True
            job.title = "Blade Runner"
            job.year = "1982"
            job.imdb_id = "tt0083658"
            job.video_type = "movie"
            return job

        monkeypatch.setattr(
            identify,
            "_load_original",
            lambda: types.SimpleNamespace(identify=_fake_orig_identify),
        )

        posted = []

        def _fake_post(url, json=None, headers=None, timeout=None):
            posted.append((url, json))
            return types.SimpleNamespace(status_code=201, text="")

        monkeypatch.setattr(requests_module, "post", _fake_post)

        job = _fake_job(mountpoint=str(disc_dir), disctype="dvd")
        identify.identify(job)

        assert not disc_dir.exists()
        assert len(posted) == 1
        assert posted[0][0].endswith("/v1/disc")
        assert posted[0][1]["fingerprint"] == "dvd1-preunmount"
        assert posted[0][1]["release"]["title"] == "Blade Runner"
        assert posted[0][1]["titles"] == [{"title_index": 0, "duration_secs": 5400}]
        # Full submit succeeded, so pending.json should not be written
        assert pending_queue.load_pending_discs(state_dir=str(tmp_path / "state")) == []

    def test_register_and_off_modes_write_populated_fingerprint_json_after_unmount(
        self, monkeypatch, tmp_path
    ):
        import shutil

        for mode in ("register", "off"):
            disc_dir = tmp_path / f"mnt_{mode}"
            disc_dir.mkdir()
            state_dir = tmp_path / f"state_{mode}"
            expected_fp_json = self._setup_disc_mocks(monkeypatch, disc_dir)

            monkeypatch.delenv("OVID_ENABLED", raising=False)
            monkeypatch.setenv("OVID_SUBMIT_MODE", mode)
            monkeypatch.setenv("OVID_STATE_DIR", str(state_dir))

            monkeypatch.setattr(identify, "_ensure_mounted", lambda job: True)
            monkeypatch.setattr(identify, "lookup_ovid", lambda p, api_url="": None)
            monkeypatch.setattr(
                identify,
                "fingerprint_disc_with_identity",
                lambda p: ("dvd1-preunmount", ["dvdread1-alt"]),
            )
            monkeypatch.setattr(
                identify, "capture_disc_snapshot", identify_ovid.capture_disc_snapshot
            )
            monkeypatch.setattr(identify, "submit_to_ovid", lambda **kw: True)

            def _fake_orig_identify(job, _d=disc_dir):
                shutil.rmtree(_d)
                job.title = "Unknown Film"
                job.year = "1999"
                return job

            monkeypatch.setattr(
                identify,
                "_load_original",
                lambda _fn=_fake_orig_identify: types.SimpleNamespace(identify=_fn),
            )

            job = _fake_job(mountpoint=str(disc_dir), disctype="dvd")
            identify.identify(job)

            assert not disc_dir.exists()
            pending = pending_queue.load_pending_discs(state_dir=str(state_dir))
            assert len(pending) == 1
            assert pending[0]["fingerprint"] == "dvd1-preunmount"
            assert pending[0]["fingerprint_json"] == expected_fp_json

    def test_auto_mode_fallback_queues_pending_with_snapshot_when_full_submit_fails(
        self, monkeypatch, tmp_path
    ):
        import shutil

        disc_dir = tmp_path / "mnt_fallback"
        disc_dir.mkdir()
        state_dir = tmp_path / "state_fallback"
        expected_fp_json = self._setup_disc_mocks(monkeypatch, disc_dir)

        monkeypatch.delenv("OVID_ENABLED", raising=False)
        monkeypatch.setenv("OVID_SUBMIT_MODE", "auto")
        monkeypatch.setenv("OVID_API_TOKEN", "secret-jwt")
        monkeypatch.setenv("OVID_STATE_DIR", str(state_dir))

        monkeypatch.setattr(identify, "_ensure_mounted", lambda job: True)
        monkeypatch.setattr(identify, "lookup_ovid", lambda p, api_url="": None)
        monkeypatch.setattr(
            identify,
            "fingerprint_disc_with_identity",
            lambda p: ("dvd1-preunmount", []),
        )
        monkeypatch.setattr(
            identify, "capture_disc_snapshot", identify_ovid.capture_disc_snapshot
        )
        monkeypatch.setattr(
            identify, "submit_full_to_ovid", identify_ovid.submit_full_to_ovid
        )

        reg_calls = []
        monkeypatch.setattr(
            identify, "submit_to_ovid", lambda **kw: reg_calls.append(kw) or True
        )

        def _fake_orig_identify(job):
            shutil.rmtree(disc_dir)
            job.hasnicetitle = True
            job.title = "Inception"
            job.year = "2010"
            job.imdb_id = "tt1375666"
            job.video_type = "movie"
            return job

        monkeypatch.setattr(
            identify,
            "_load_original",
            lambda: types.SimpleNamespace(identify=_fake_orig_identify),
        )

        # Simulate POST /v1/disc failing with 500
        monkeypatch.setattr(
            requests_module,
            "post",
            lambda url, **kw: types.SimpleNamespace(status_code=500, text="server err"),
        )

        job = _fake_job(mountpoint=str(disc_dir), disctype="dvd")
        identify.identify(job)

        assert len(reg_calls) == 1
        assert reg_calls[0]["fingerprint"] == "dvd1-preunmount"
        pending = pending_queue.load_pending_discs(state_dir=str(state_dir))
        assert len(pending) == 1
        assert pending[0]["fingerprint"] == "dvd1-preunmount"
        assert pending[0]["fingerprint_json"] == expected_fp_json


# ---------------------------------------------------------------------------
# 4. arm.post_rip
# ---------------------------------------------------------------------------


class TestPostRipRenamer:
    def _doctor_who_manifest(self):
        return {
            "title": "Doctor Who: Season 23?",
            "episodes": [
                {
                    "title_index": 0,
                    "season_number": 23,
                    "episode_number": 1,
                    "episode_code": "S23E01",
                    "episode_name": "The Mysterious Planet: Part 1",
                },
                {
                    "title_index": 1,
                    "season_number": 23,
                    "episode_number": 2,
                    "episode_code": "S23E02",
                    "episode_name": "",
                },
            ],
            "extras": [
                {
                    "title_index": 2,
                    "title_type": "behind_the_scenes",
                    "display_name": "Behind the Sofa",
                },
                {
                    "title_index": 3,
                    "title_type": "deleted_scenes",
                    "display_name": "Deleted & Extended Scenes",
                },
                {
                    "title_index": 4,
                    "title_type": "featurette",
                    "display_name": "625 Line Effects",
                },
                {
                    "title_index": 5,
                    "title_type": "interview",
                    "display_name": "Colin Baker Interview",
                },
                {
                    "title_index": 6,
                    "title_type": "trailer",
                    "display_name": "BBC1 Trailer",
                },
                {
                    "title_index": 7,
                    "title_type": "commentary",
                    "display_name": "Cast Commentary",
                },
            ],
        }

    def test_doctor_who_episodes_and_extras_renaming(self, tmp_path):
        for name in (
            "Doctor_Who_t00.mkv",
            "title_t01.mkv",
            "B1_t02.mkv",
            "B1_t03.mkv",
            "B1_t04.mkv",
            "B1_t05.mkv",
            "B1_t06.mkv",
            "B1_t07.mkv",
            "B1_t99.mkv",  # unmapped — should be skipped
        ):
            (tmp_path / name).write_text("data", encoding="utf-8")

        manifest = self._doctor_who_manifest()

        # Dry run leaves files untouched
        dry_plan = post_rip.rename_rip_dir(tmp_path, manifest, dry_run=True)
        assert len(dry_plan) == 8
        assert (tmp_path / "Doctor_Who_t00.mkv").exists()

        # Execute renames
        plan = post_rip.rename_rip_dir(tmp_path, manifest, dry_run=False)
        assert len(plan) == 8

        assert (
            tmp_path
            / "Season 23"
            / "Doctor Who Season 23 - S23E01 - The Mysterious Planet Part 1.mkv"
        ).is_file()
        assert (
            tmp_path / "Season 23" / "Doctor Who Season 23 - S23E02.mkv"
        ).is_file()
        assert (tmp_path / "Behind The Scenes" / "Behind the Sofa.mkv").is_file()
        assert (tmp_path / "Deleted Scenes" / "Deleted & Extended Scenes.mkv").is_file()
        assert (tmp_path / "Featurettes" / "625 Line Effects.mkv").is_file()
        assert (tmp_path / "Interviews" / "Colin Baker Interview.mkv").is_file()
        assert (tmp_path / "Trailers" / "BBC1 Trailer.mkv").is_file()
        assert (tmp_path / "Other" / "Cast Commentary.mkv").is_file()
        # Unmapped track left in place
        assert (tmp_path / "B1_t99.mkv").is_file()

    def test_collision_safety_and_cli_dry_run(self, tmp_path, capsys):
        (tmp_path / "title_t00.mkv").write_text("new", encoding="utf-8")
        season_dir = tmp_path / "Season 01"
        season_dir.mkdir()
        (season_dir / "Show - S01E01 - Pilot.mkv").write_text(
            "existing", encoding="utf-8"
        )

        manifest = {
            "title": "Show",
            "episodes": [
                {
                    "title_index": 0,
                    "season_number": 1,
                    "episode_number": 1,
                    "episode_name": "Pilot",
                }
            ],
            "extras": [],
        }
        manifest_file = tmp_path / "manifest.json"
        manifest_file.write_text(json.dumps(manifest), encoding="utf-8")

        rc = post_rip.main(
            [str(tmp_path), "--manifest", str(manifest_file), "--dry-run"]
        )
        assert rc == 0
        out = capsys.readouterr().out
        assert "[DRY RUN]" in out
        assert "Show - S01E01 - Pilot (2).mkv" in out

        post_rip.rename_rip_dir(tmp_path, manifest, dry_run=False)
        assert (season_dir / "Show - S01E01 - Pilot.mkv").read_text() == "existing"
        assert (season_dir / "Show - S01E01 - Pilot (2).mkv").read_text() == "new"
