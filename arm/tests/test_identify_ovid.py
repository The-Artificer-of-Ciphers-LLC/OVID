"""Tests for arm.identify_ovid — fingerprint_disc_with_identity() and
submit_to_ovid()'s conditional fingerprint_aliases payload key.

Closes the genuine IDENT-03 gap: ARM's auto-register path must carry every
known Disc Identity string for the physical disc it just fingerprinted, not
just the bare primary (see RESEARCH.md Pitfall 1).
"""

from __future__ import annotations

import requests as requests_module

from arm import identify_ovid
from ovid.bd_disc import BDDisc
from ovid.disc import Disc
from ovid.disc_identity import DiscIdentity, DiscIdentitySet


def _identity(fingerprint: str, method: str, version: str) -> DiscIdentity:
    return DiscIdentity(fingerprint=fingerprint, method=method, fingerprint_version=version)


class _FakeDisc:
    """Lightweight stand-in for Disc/BDDisc exposing .fingerprint/._identity_set
    without parsing a real disc path."""

    def __init__(self, fingerprint: str, identity_set: DiscIdentitySet | None = None):
        self.fingerprint = fingerprint
        self._identity_set = identity_set


# ---------------------------------------------------------------------------
# fingerprint_disc_with_identity()
# ---------------------------------------------------------------------------


class TestFingerprintDiscWithIdentity:
    def test_returns_primary_and_aliases_when_identity_set_has_aliases(self):
        alias = _identity("dvd1-aaa", "ovid-dvd-1", "dvd1")
        primary = _identity("dvdread1-bbb", "libdvdread-disc-id", "dvdread1")
        identity_set = DiscIdentitySet(primary=primary, aliases=[alias])
        fake = _FakeDisc("dvdread1-bbb", identity_set=identity_set)

        original_from_path = Disc.from_path
        Disc.from_path = staticmethod(lambda path: fake)
        try:
            fingerprint, aliases = identify_ovid.fingerprint_disc_with_identity(
                "/mnt/dev/sr0"
            )
        finally:
            Disc.from_path = original_from_path

        assert fingerprint == "dvdread1-bbb"
        assert aliases == ["dvd1-aaa"]

    def test_returns_empty_aliases_when_identity_set_is_none(self):
        fake = _FakeDisc("dvd1-ccc", identity_set=None)

        original_from_path = Disc.from_path
        Disc.from_path = staticmethod(lambda path: fake)
        try:
            fingerprint, aliases = identify_ovid.fingerprint_disc_with_identity(
                "/mnt/dev/sr0"
            )
        finally:
            Disc.from_path = original_from_path

        assert fingerprint == "dvd1-ccc"
        assert aliases == []

    def test_returns_empty_aliases_when_identity_set_has_empty_aliases(self):
        primary = _identity("dvd1-ddd", "ovid-dvd-1", "dvd1")
        identity_set = DiscIdentitySet(primary=primary, aliases=[])
        fake = _FakeDisc("dvd1-ddd", identity_set=identity_set)

        original_from_path = Disc.from_path
        Disc.from_path = staticmethod(lambda path: fake)
        try:
            fingerprint, aliases = identify_ovid.fingerprint_disc_with_identity(
                "/mnt/dev/sr0"
            )
        finally:
            Disc.from_path = original_from_path

        assert fingerprint == "dvd1-ddd"
        assert aliases == []

    def test_bd_path_routes_through_bddisc_from_path(self, tmp_path):
        bd_root = tmp_path / "disc"
        (bd_root / "BDMV").mkdir(parents=True)

        alias = _identity("bd1-aacs-aaa", "aacs-disc-id", "bd1")
        primary = _identity("bd2-bbb", "ovid-bd-2", "bd2")
        identity_set = DiscIdentitySet(primary=primary, aliases=[alias])
        fake = _FakeDisc("bd2-bbb", identity_set=identity_set)

        original_from_path = BDDisc.from_path
        BDDisc.from_path = staticmethod(lambda path: fake)
        try:
            fingerprint, aliases = identify_ovid.fingerprint_disc_with_identity(
                str(bd_root)
            )
        finally:
            BDDisc.from_path = original_from_path

        assert fingerprint == "bd2-bbb"
        assert aliases == ["bd1-aacs-aaa"]

    def test_fingerprint_disc_is_a_backward_compatible_thin_wrapper(self):
        fake = _FakeDisc("dvd1-eee", identity_set=None)

        original_from_path = Disc.from_path
        Disc.from_path = staticmethod(lambda path: fake)
        try:
            result = identify_ovid.fingerprint_disc("/mnt/dev/sr0")
        finally:
            Disc.from_path = original_from_path

        assert result == "dvd1-eee"


# ---------------------------------------------------------------------------
# submit_to_ovid() fingerprint_aliases handling
# ---------------------------------------------------------------------------


class _FakeResponse:
    def __init__(self, status_code: int, text: str = ""):
        self.status_code = status_code
        self.text = text


def _capture_post(calls: list[dict]):
    def _fake_post(url, json=None, headers=None, timeout=None):  # noqa: A002
        calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        return _FakeResponse(201)

    return _fake_post


class TestSubmitToOvidFingerprintAliases:
    def _post_and_capture(self, monkeypatch, **kwargs) -> list[dict]:
        monkeypatch.setenv("OVID_API_TOKEN", "test-token")
        calls: list[dict] = []
        original_post = requests_module.post
        requests_module.post = _capture_post(calls)
        try:
            identify_ovid.submit_to_ovid(
                fingerprint=kwargs.pop("fingerprint", "dvd1-primary"),
                disc_format=kwargs.pop("disc_format", "dvd"),
                **kwargs,
            )
        finally:
            requests_module.post = original_post
        return calls

    def test_includes_aliases_key_when_present(self, monkeypatch):
        calls = self._post_and_capture(
            monkeypatch, fingerprint_aliases=["dvdread1-x"]
        )
        assert calls[0]["json"]["fingerprint_aliases"] == ["dvdread1-x"]

    def test_omits_aliases_key_when_none(self, monkeypatch):
        calls = self._post_and_capture(monkeypatch, fingerprint_aliases=None)
        assert "fingerprint_aliases" not in calls[0]["json"]

    def test_omits_aliases_key_when_empty_list(self, monkeypatch):
        calls = self._post_and_capture(monkeypatch, fingerprint_aliases=[])
        assert "fingerprint_aliases" not in calls[0]["json"]

    def test_default_call_without_aliases_arg_is_unchanged(self, monkeypatch):
        """Proves backward compatibility: existing callers that never pass
        fingerprint_aliases at all keep getting the pre-existing payload
        shape with no such key."""
        calls = self._post_and_capture(monkeypatch, disc_label="My Movie")
        assert "fingerprint_aliases" not in calls[0]["json"]
        assert calls[0]["json"]["fingerprint"] == "dvd1-primary"
        assert calls[0]["json"]["format"] == "dvd"
        assert calls[0]["json"]["disc_label"] == "My Movie"


# ---------------------------------------------------------------------------
# format_episode_code() and _extract_result() episode mapping
# ---------------------------------------------------------------------------


class TestFormatEpisodeCode:
    def test_single_episode(self):
        assert identify_ovid.format_episode_code(1, 1) == "S01E01"
        assert identify_ovid.format_episode_code(12, 15) == "S12E15"

    def test_single_episode_explicit_none_end(self):
        assert identify_ovid.format_episode_code(2, 5, None) == "S02E05"

    def test_multi_part_episode(self):
        assert identify_ovid.format_episode_code(1, 1, 2) == "S01E01-E02"
        assert identify_ovid.format_episode_code(3, 10, 11) == "S03E10-E11"

    def test_end_equal_to_start_formats_as_single(self):
        assert identify_ovid.format_episode_code(1, 4, 4) == "S01E04"


class TestExtractResultEpisodes:
    def test_extracts_mapped_episodes_sorted_by_title_index(self):
        data = {
            "format": "bluray",
            "confidence": "high",
            "release": {
                "title": "Breaking Bad",
                "year": 2008,
                "imdb_id": "tt0903747",
                "tmdb_id": 1396,
            },
            "titles": [
                {
                    "title_index": 3,
                    "duration_secs": 2880,
                    "season_number": 1,
                    "episode_number": 3,
                    "episode_end_number": None,
                    "episode_name": "...And the Bag's in the River",
                    "tmdb_episode_id": 62087,
                },
                {
                    "title_index": 0,
                    "duration_secs": 120,
                    "season_number": None,
                    "episode_number": None,
                    "episode_end_number": None,
                    "episode_name": None,
                    "tmdb_episode_id": None,
                },
                {
                    "title_index": 1,
                    "duration_secs": 5400,
                    "season_number": 1,
                    "episode_number": 1,
                    "episode_end_number": 2,
                    "episode_name": "Pilot / Cat's in the Bag...",
                    "tmdb_episode_id": 62085,
                },
            ],
        }

        result = identify_ovid._extract_result("bd2-test", data)

        assert result["fingerprint"] == "bd2-test"
        assert result["title"] == "Breaking Bad"
        assert result["year"] == 2008
        assert result["imdb_id"] == "tt0903747"
        assert result["tmdb_id"] == 1396
        assert result["confidence"] == "high"
        assert result["video_type"] == "bluray"
        assert result["episodes"] == [
            {
                "title_index": 1,
                "season_number": 1,
                "episode_number": 1,
                "episode_end_number": 2,
                "episode_name": "Pilot / Cat's in the Bag...",
                "episode_code": "S01E01-E02",
                "tmdb_episode_id": 62085,
                "duration_secs": 5400,
            },
            {
                "title_index": 3,
                "season_number": 1,
                "episode_number": 3,
                "episode_end_number": None,
                "episode_name": "...And the Bag's in the River",
                "episode_code": "S01E03",
                "tmdb_episode_id": 62087,
                "duration_secs": 2880,
            },
        ]

    def test_unmapped_disc_returns_empty_episodes_list(self):
        data = {
            "format": "dvd",
            "confidence": "medium",
            "release": {
                "title": "Some Movie",
                "year": 1999,
                "imdb_id": "tt0123456",
                "tmdb_id": 999,
            },
            "titles": [
                {"title_index": 0, "duration_secs": 6000},
                {"title_index": 1, "duration_secs": 300, "season_number": 1},
            ],
        }

        result = identify_ovid._extract_result("dvd1-movie", data)

        assert result["title"] == "Some Movie"
        assert result["episodes"] == []

    def test_missing_titles_returns_empty_episodes_list(self):
        result = identify_ovid._extract_result("dvd1-empty", {})

        assert result["fingerprint"] == "dvd1-empty"
        assert result["episodes"] == []

    def test_omits_play_all_and_combined_episode_when_covered_by_standalone(self):
        data = {
            "format": "DVD",
            "release": {"title": "Show", "year": 2020},
            "titles": [
                {
                    "title_index": 0,
                    "title_type": "play_all",
                    "season_number": 1,
                    "episode_number": 1,
                    "episode_end_number": 3,
                    "duration_secs": 7560,
                },
                {
                    "title_index": 1,
                    "title_type": "combined_episode",
                    "season_number": 1,
                    "episode_number": 1,
                    "episode_end_number": 2,
                    "duration_secs": 5040,
                },
                {
                    "title_index": 2,
                    "season_number": 1,
                    "episode_number": 1,
                    "episode_name": "Ep 1",
                    "duration_secs": 2520,
                },
                {
                    "title_index": 3,
                    "season_number": 1,
                    "episode_number": 2,
                    "episode_name": "Ep 2",
                    "duration_secs": 2520,
                },
                {
                    "title_index": 4,
                    "season_number": 1,
                    "episode_number": 3,
                    "episode_name": "Ep 3",
                    "duration_secs": 2520,
                },
            ],
        }
        result = identify_ovid._extract_result("dvd1-playall", data)
        assert [ep["title_index"] for ep in result["episodes"]] == [2, 3, 4]
        assert [ep["episode_code"] for ep in result["episodes"]] == ["S01E01", "S01E02", "S01E03"]

    def test_keeps_standalone_two_part_and_uncovered_combined_episode(self):
        data = {
            "format": "DVD",
            "release": {"title": "Show", "year": 2020},
            "titles": [
                {
                    "title_index": 0,
                    "title_type": None,
                    "season_number": 1,
                    "episode_number": 1,
                    "episode_end_number": 2,
                    "episode_name": "Pilot (1) / Pilot (2)",
                    "duration_secs": 5040,
                },
                {
                    "title_index": 1,
                    "title_type": "combined_episode",
                    "season_number": 1,
                    "episode_number": 3,
                    "episode_end_number": 4,
                    "duration_secs": 5040,
                },
                {
                    "title_index": 2,
                    "season_number": 1,
                    "episode_number": 3,
                    "duration_secs": 2520,
                },
            ],
        }
        result = identify_ovid._extract_result("dvd1-2part", data)
        assert [ep["title_index"] for ep in result["episodes"]] == [0, 1, 2]
        assert result["episodes"][0]["episode_code"] == "S01E01-E02"
