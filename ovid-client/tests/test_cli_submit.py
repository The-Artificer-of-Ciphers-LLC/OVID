"""CLI tests for the ``ovid submit`` wizard command."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import click
import pytest
from click.testing import CliRunner

from ovid.cli import main
from ovid.ifo_parser import AudioStream, PGCInfo, SubtitleStream, VTSInfo, VMGInfo


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_disc(**overrides) -> MagicMock:
    """Return a mock Disc with realistic structure data."""
    pgc1 = PGCInfo(duration_seconds=7200, chapter_count=20)
    pgc2 = PGCInfo(duration_seconds=300, chapter_count=1)
    vts1 = VTSInfo(
        pgc_list=[pgc1],
        audio_streams=[
            AudioStream(codec="AC3", language="en", channels=6),
            AudioStream(codec="DTS", language="fr", channels=6),
        ],
        subtitle_streams=[
            SubtitleStream(language="en"),
            SubtitleStream(language="es"),
        ],
    )
    vts2 = VTSInfo(
        pgc_list=[pgc2],
        audio_streams=[AudioStream(codec="AC3", language="en", channels=2)],
        subtitle_streams=[],
    )

    disc = MagicMock()
    disc.fingerprint = "dvd1-abc123def456"
    disc.vts_count = 2
    disc.title_count = 3
    disc._vmg = VMGInfo(vts_count=2, title_count=3)
    disc._vts_list = [vts1, vts2]
    disc.configure_mock(**overrides)
    return disc


TMDB_SEARCH_RESULTS = [
    {"id": 603, "title": "The Matrix", "year": "1999", "overview": "A hacker discovers reality."},
    {"id": 604, "title": "The Matrix Reloaded", "year": "2003", "overview": "Neo continues."},
]

TMDB_MOVIE_DETAILS = {
    "id": 603,
    "title": "The Matrix",
    "year": "1999",
    "overview": "A hacker discovers reality.",
    "imdb_id": "tt0133093",
}


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------

class TestSubmitHappyPath:
    @patch("ovid.client.OVIDClient")
    @patch("ovid.tmdb.get_movie", return_value=TMDB_MOVIE_DETAILS)
    @patch("ovid.tmdb.search_movies", return_value=TMDB_SEARCH_RESULTS)
    @patch("ovid.disc.Disc.from_path")
    def test_full_wizard(
        self,
        mock_from_path: MagicMock,
        mock_search: MagicMock,
        mock_get_movie: MagicMock,
        mock_client_cls: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("TMDB_API_KEY", "fake-key")
        mock_from_path.return_value = _make_disc()

        mock_client = MagicMock()
        mock_client.submit.return_value = {"status": "pending"}
        mock_client_cls.return_value = mock_client

        runner = CliRunner()
        # Input sequence: TMDB query, pick #1, edition (blank), disc# 1, total 1, set N
        result = runner.invoke(
            main,
            ["submit", "/dev/dvd", "--token", "tok123"],
            input="The Matrix\n1\n\n\n1\nN\n1\n",
        )

        assert result.exit_code == 0, result.output
        assert "submitted" in result.output.lower() or "✓" in result.output

        # Verify submit was called
        mock_client.submit.assert_called_once()
        payload = mock_client.submit.call_args[0][0]
        assert payload["fingerprint"] == "dvd1-abc123def456"
        assert payload["format"] == "DVD"
        assert payload["release"]["title"] == "The Matrix"
        assert payload["release"]["tmdb_id"] == 603
        assert payload["release"]["imdb_id"] == "tt0133093"

    @patch("ovid.client.OVIDClient")
    @patch("ovid.tmdb.get_movie", return_value=TMDB_MOVIE_DETAILS)
    @patch("ovid.tmdb.search_movies", return_value=TMDB_SEARCH_RESULTS)
    @patch("ovid.disc.Disc.from_path")
    def test_token_from_flag(
        self,
        mock_from_path: MagicMock,
        mock_search: MagicMock,
        mock_get_movie: MagicMock,
        mock_client_cls: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("TMDB_API_KEY", "fake-key")
        mock_from_path.return_value = _make_disc()
        mock_client = MagicMock()
        mock_client.submit.return_value = {"status": "pending"}
        mock_client_cls.return_value = mock_client

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["submit", "/dev/dvd", "--token", "my-secret-token"],
            input="The Matrix\n1\n\n\n1\nN\n1\n",
        )

        assert result.exit_code == 0, result.output
        mock_client_cls.assert_called_once_with(base_url=None, token="my-secret-token")


# ---------------------------------------------------------------------------
# Manual entry fallback (no TMDB_API_KEY)
# ---------------------------------------------------------------------------

class TestSubmitManualFallback:
    @patch("ovid.client.OVIDClient")
    @patch("ovid.tmdb.get_movie")
    @patch("ovid.tmdb.search_movies", return_value=[])
    @patch("ovid.disc.Disc.from_path")
    def test_no_tmdb_key_manual_entry(
        self,
        mock_from_path: MagicMock,
        mock_search: MagicMock,
        mock_get_movie: MagicMock,
        mock_client_cls: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.delenv("TMDB_API_KEY", raising=False)
        mock_from_path.return_value = _make_disc()
        mock_client = MagicMock()
        mock_client.submit.return_value = {"status": "pending"}
        mock_client_cls.return_value = mock_client

        runner = CliRunner()
        # Input: movie title, year, edition, disc#, total, set N
        result = runner.invoke(
            main,
            ["submit", "/dev/dvd", "--token", "tok"],
            input="The Matrix\n1999\n\n\n1\nN\n1\n",
        )

        assert result.exit_code == 0, result.output
        payload = mock_client.submit.call_args[0][0]
        assert payload["release"]["title"] == "The Matrix"
        assert payload["release"]["year"] == 1999
        assert "tmdb_id" not in payload["release"]


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------

class TestSubmitErrors:
    @patch("ovid.disc.Disc.from_path")
    def test_invalid_disc_path(self, mock_from_path: MagicMock) -> None:
        mock_from_path.side_effect = FileNotFoundError("Path does not exist: /nope")
        runner = CliRunner()
        result = runner.invoke(main, ["submit", "/nope"])
        assert result.exit_code != 0
        assert "Error" in result.output or "error" in result.output.lower()

    @patch("ovid.client.OVIDClient")
    @patch("ovid.tmdb.get_movie", return_value=TMDB_MOVIE_DETAILS)
    @patch("ovid.tmdb.search_movies", return_value=TMDB_SEARCH_RESULTS)
    @patch("ovid.disc.Disc.from_path")
    def test_api_401_auth_error(
        self,
        mock_from_path: MagicMock,
        mock_search: MagicMock,
        mock_get_movie: MagicMock,
        mock_client_cls: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("TMDB_API_KEY", "fake-key")
        mock_from_path.return_value = _make_disc()
        mock_client = MagicMock()
        mock_client.submit.side_effect = click.ClickException(
            "API submit failed (401): Invalid token"
        )
        mock_client_cls.return_value = mock_client

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["submit", "/dev/dvd", "--token", "bad"],
            input="The Matrix\n1\n\n\n1\nN\n1\n",
        )
        assert result.exit_code != 0
        assert "401" in result.output

    @patch("ovid.client.OVIDClient")
    @patch("ovid.tmdb.get_movie", return_value=TMDB_MOVIE_DETAILS)
    @patch("ovid.tmdb.search_movies", return_value=TMDB_SEARCH_RESULTS)
    @patch("ovid.disc.Disc.from_path")
    def test_api_409_conflict(
        self,
        mock_from_path: MagicMock,
        mock_search: MagicMock,
        mock_get_movie: MagicMock,
        mock_client_cls: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("TMDB_API_KEY", "fake-key")
        mock_from_path.return_value = _make_disc()
        mock_client = MagicMock()
        mock_client.submit.side_effect = click.ClickException(
            "API submit failed (409): Disc already exists"
        )
        mock_client_cls.return_value = mock_client

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["submit", "/dev/dvd", "--token", "tok"],
            input="The Matrix\n1\n\n\n1\nN\n1\n",
        )
        assert result.exit_code != 0
        assert "409" in result.output or "already exists" in result.output.lower()


# ---------------------------------------------------------------------------
# Payload mapping
# ---------------------------------------------------------------------------

class TestPayloadMapping:
    @patch("ovid.client.OVIDClient")
    @patch("ovid.tmdb.get_movie", return_value=TMDB_MOVIE_DETAILS)
    @patch("ovid.tmdb.search_movies", return_value=TMDB_SEARCH_RESULTS)
    @patch("ovid.disc.Disc.from_path")
    def test_pgcs_become_titles_with_tracks(
        self,
        mock_from_path: MagicMock,
        mock_search: MagicMock,
        mock_get_movie: MagicMock,
        mock_client_cls: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("TMDB_API_KEY", "fake-key")
        mock_from_path.return_value = _make_disc()
        mock_client = MagicMock()
        mock_client.submit.return_value = {"status": "pending"}
        mock_client_cls.return_value = mock_client

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["submit", "/dev/dvd", "--token", "tok"],
            input="The Matrix\n1\n\n\n1\nN\n1\n",
        )
        assert result.exit_code == 0, result.output

        payload = mock_client.submit.call_args[0][0]
        titles = payload["titles"]

        # 2 VTS: VTS1 has 1 PGC, VTS2 has 1 PGC → 2 titles
        assert len(titles) == 2

        # First title (VTS1 PGC1) — main feature
        t0 = titles[0]
        assert t0["title_index"] == 0
        assert t0["is_main_feature"] is True
        assert t0["duration_secs"] == 7200
        assert t0["chapter_count"] == 20
        assert len(t0["audio_tracks"]) == 2
        assert t0["audio_tracks"][0]["language_code"] == "en"
        assert t0["audio_tracks"][0]["codec"] == "AC3"
        assert t0["audio_tracks"][0]["channels"] == 6
        assert t0["audio_tracks"][1]["language_code"] == "fr"
        assert len(t0["subtitle_tracks"]) == 2
        assert t0["subtitle_tracks"][0]["language_code"] == "en"

        # Second title (VTS2 PGC1) — not main
        t1 = titles[1]
        assert t1["title_index"] == 1
        assert t1["is_main_feature"] is False
        assert t1["duration_secs"] == 300
        assert len(t1["audio_tracks"]) == 1
        assert t1["audio_tracks"][0]["channels"] == 2
        assert len(t1["subtitle_tracks"]) == 0


# ---------------------------------------------------------------------------
# Chapter data in submit payloads
# ---------------------------------------------------------------------------

class TestChapterPayloads:
    """Chapter data inclusion in BD and DVD submit payloads."""

    def test_dvd_submit_payload_includes_chapters(self) -> None:
        """DVD normalization populates title chapters from PGC chapter_start_times."""
        from ovid.disc_structure import normalize_dvd_disc

        pgc1 = PGCInfo(
            duration_seconds=7200,
            chapter_count=3,
            chapter_start_times=[0.0, 300.7, 1200.0],
        )
        vts1 = VTSInfo(
            pgc_list=[pgc1],
            audio_streams=[AudioStream(codec="AC3", language="en", channels=6)],
            subtitle_streams=[],
        )
        disc = MagicMock()
        disc.fingerprint = "dvd1-test"
        disc._vts_list = [vts1]

        structure = normalize_dvd_disc(disc)

        chapters = structure.titles[0].chapters
        assert len(chapters) == 3
        assert (chapters[0].chapter_index, chapters[0].name, chapters[0].start_time_secs) == (1, None, 0)
        assert (chapters[1].chapter_index, chapters[1].name, chapters[1].start_time_secs) == (2, None, 301)
        assert (chapters[2].chapter_index, chapters[2].name, chapters[2].start_time_secs) == (3, None, 1200)

    def test_bd_submit_payload_includes_chapters(self) -> None:
        """BD normalization populates title chapters from MPLS chapter marks."""
        from ovid.disc_structure import normalize_bd_disc
        from ovid.mpls_parser import ChapterMark, MplsHeader, MplsPlaylist, PlayItem

        pl = MplsPlaylist(
            header=MplsHeader(version="0200", playlist_start=40, mark_start=100),
            play_items=[PlayItem(clip_id="00001", in_time=0, out_time=45000 * 7200, duration_seconds=7200.0)],
            audio_streams=[],
            subtitle_streams=[],
            chapter_marks=[
                ChapterMark(mark_type=1, play_item_ref=0, timestamp=0, duration_seconds=0.0),
                ChapterMark(mark_type=1, play_item_ref=0, timestamp=4500000, duration_seconds=100.0),
                ChapterMark(mark_type=2, play_item_ref=0, timestamp=5000000, duration_seconds=111.0),
                ChapterMark(mark_type=1, play_item_ref=0, timestamp=9000000, duration_seconds=200.0),
            ],
        )

        bd_disc = MagicMock()
        bd_disc.fingerprint = "bd1-aacs-test"
        bd_disc.format_type = "bluray"
        bd_disc.playlists = [pl]

        structure = normalize_bd_disc(bd_disc)

        chapters = structure.titles[0].chapters
        # 3 marks with mark_type==1 (the mark_type==2 is skipped)
        assert len(chapters) == 3
        assert (chapters[0].chapter_index, chapters[0].name, chapters[0].start_time_secs) == (1, None, 0)
        assert (chapters[1].chapter_index, chapters[1].name, chapters[1].start_time_secs) == (2, None, 100)
        assert (chapters[2].chapter_index, chapters[2].name, chapters[2].start_time_secs) == (3, None, 200)

    def test_bd_submit_payload_missing_bdmt(self) -> None:
        """BD normalization populates chapters without bdmt metadata (names stay None, D-08)."""
        from ovid.disc_structure import normalize_bd_disc
        from ovid.mpls_parser import ChapterMark, MplsHeader, MplsPlaylist, PlayItem

        pl = MplsPlaylist(
            header=MplsHeader(version="0200", playlist_start=40, mark_start=100),
            play_items=[PlayItem(clip_id="00001", in_time=0, out_time=45000 * 120, duration_seconds=120.0)],
            audio_streams=[],
            subtitle_streams=[],
            chapter_marks=[
                ChapterMark(mark_type=1, play_item_ref=0, timestamp=0, duration_seconds=0.0),
            ],
        )

        bd_disc = MagicMock()
        bd_disc.fingerprint = "bd2-test"
        bd_disc.format_type = "bluray"
        bd_disc.playlists = [pl]

        # Should not raise; chapters come from marks with name=None (no bdmt).
        structure = normalize_bd_disc(bd_disc)
        assert len(structure.titles) == 1
        chapters = structure.titles[0].chapters
        assert len(chapters) == 1
        assert chapters[0].name is None


# ---------------------------------------------------------------------------
# bdmt payload graft (v0.3.0 port, Area B — CHAP-10 / IN-01 / IN-02)
# ---------------------------------------------------------------------------

_BDMT_DISCINFO_XML = """\
<?xml version="1.0" encoding="UTF-8"?>
<disclib xmlns="urn:BDA:bdmv;discinfo">
  <di:discinfo xmlns:di="urn:BDA:bdmv;discinfo">
    <di:title>
      <di:name>The Test Movie Disc</di:name>
    </di:title>
  </di:discinfo>
</disclib>
"""

_BDMT_TRACKNAMES_XML = """\
<?xml version="1.0" encoding="UTF-8"?>
<disclib xmlns="urn:BDA:bdmv;discinfo" xmlns:di="urn:BDA:bdmv;discinfo">
  <di:discinfo>
    <di:title>
      <di:name>Disc With Names</di:name>
    </di:title>
    <di:albumInfo>
      <di:album>
        <di:trackInfo>
          <di:track di:name="Main Feature"><di:file di:name="00000.mpls"/></di:track>
          <di:track di:name="{long_name}"><di:file di:name="00001.mpls"/></di:track>
        </di:trackInfo>
      </di:album>
    </di:albumInfo>
  </di:discinfo>
</disclib>
"""


def _make_bd_mock_with_playlist(meta_dir: str, mpls_names: list[str] | None = None) -> MagicMock:
    """Mock bd_disc whose reader reports *meta_dir*; one playlist per name."""
    from ovid.mpls_parser import ChapterMark, MplsHeader, MplsPlaylist, PlayItem

    playlists = []
    for name in (mpls_names or ["00000.mpls"]):
        playlists.append(
            MplsPlaylist(
                header=MplsHeader(version="0200", playlist_start=40, mark_start=100),
                play_items=[PlayItem(clip_id="00001", in_time=0, out_time=45000 * 120, duration_seconds=120.0)],
                audio_streams=[],
                subtitle_streams=[],
                chapter_marks=[
                    ChapterMark(mark_type=1, play_item_ref=0, timestamp=0, duration_seconds=0.0),
                ],
                mpls_name=name,
            )
        )
    bd_disc = MagicMock()
    bd_disc.fingerprint = "bd2-label-test"
    bd_disc.format_type = "bluray"
    bd_disc.playlists = playlists
    bd_disc.reader = MagicMock()
    bd_disc.reader.meta_path.return_value = meta_dir
    return bd_disc


def _payload_for(bd_disc: MagicMock, region_code: str | None = None) -> dict:
    from ovid.disc_structure import normalize_bd_disc
    from ovid.submission import ContributorMetadata, build_submit_payload

    structure = normalize_bd_disc(bd_disc, region_code=region_code)
    return build_submit_payload(
        structure,
        ContributorMetadata(
            title="User Chosen Title",
            year=2021,
            tmdb_id=None,
            imdb_id="",
            edition_name=None,
            disc_number=1,
            total_discs=1,
        ),
    )


class TestBdmtPayload:
    """Parsed bdmt metadata reaches the BD submit payload via normalization."""

    def test_bd_submit_payload_includes_disc_label(self, tmp_path) -> None:
        """Parsed bdmt disc_title lands in payload['disc_label'] (IN-01)."""
        dl_dir = tmp_path / "META" / "DL"
        dl_dir.mkdir(parents=True)
        (dl_dir / "bdmt_eng.xml").write_text(_BDMT_DISCINFO_XML)

        payload = _payload_for(_make_bd_mock_with_playlist(str(dl_dir)))

        assert payload["disc_label"] == "The Test Movie Disc"
        # disc_title must never override the user's release title choice
        assert payload["release"]["title"] == "User Chosen Title"

    def test_bd_submit_payload_display_names(self, tmp_path) -> None:
        """bdmt title_names land on matching titles' display_name (CHAP-10).

        Matching is case-insensitive against the playlist's mpls_name; the
        unmatched title gains no display_name key; an oversized (>200 char)
        XML track name arrives truncated to 200 (String(200) column).
        """
        long_name = "L" * 250
        dl_dir = tmp_path / "META" / "DL"
        dl_dir.mkdir(parents=True)
        (dl_dir / "bdmt_eng.xml").write_text(
            _BDMT_TRACKNAMES_XML.format(long_name=long_name)
        )

        # Second playlist uses an uppercase extension: lookup is case-insensitive
        bd_disc = _make_bd_mock_with_playlist(
            str(dl_dir), mpls_names=["00000.mpls", "00001.MPLS", "00002.mpls"]
        )
        payload = _payload_for(bd_disc)

        titles = payload["titles"]
        assert titles[0]["display_name"] == "Main Feature"
        assert titles[1]["display_name"] == "L" * 200  # truncated to String(200)
        assert "display_name" not in titles[2]

    def test_bd_submit_payload_region_passed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """--region reaches find_bdmt_file and the payload (IN-02 / D-09)."""
        import ovid.bdmt_parser as bdmt_parser

        calls: list[dict] = []

        def fake_find_bdmt_file(meta_dir, region_code=None):
            calls.append({"meta_dir": meta_dir, "region_code": region_code})
            return None

        monkeypatch.setattr(bdmt_parser, "find_bdmt_file", fake_find_bdmt_file)

        payload = _payload_for(
            _make_bd_mock_with_playlist("/nonexistent/META/DL"), region_code="C"
        )

        assert len(calls) == 1
        assert calls[0]["region_code"] == "C"
        assert payload["region_code"] == "C"

    def test_bd_submit_payload_no_region_no_disc_label(self) -> None:
        """No bdmt and no --region: no disc_label/region_code keys, no error (D-08)."""
        payload = _payload_for(_make_bd_mock_with_playlist("/nonexistent/META/DL"))

        assert "disc_label" not in payload
        assert "region_code" not in payload

    def test_submit_accepts_region_flag(
        self, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Entry-point leg: --region B flows through the wizard into the payload.

        Uses a REAL Tier-2 BDDisc (a MagicMock cannot satisfy the
        isinstance(disc, BDDisc) dispatch in _open_disc). Its real reader's
        meta_path() points at a nonexistent BDMV/META/DL, so the bdmt lookup
        silent-skips (D-08).
        """
        from conftest_bd import make_mpls_file

        from ovid.bd_disc import BDDisc

        bdmv = tmp_path / "BDMV"
        (bdmv / "PLAYLIST").mkdir(parents=True)
        (bdmv / "PLAYLIST" / "00001.mpls").write_bytes(
            make_mpls_file(
                play_items=[{"clip_id": "00001", "in_time": 0.0,
                             "out_time": 7200.0, "duration_seconds": 7200.0}],
            )
        )
        disc = BDDisc.from_path(str(tmp_path))

        monkeypatch.setenv("TMDB_API_KEY", "fake-key")
        mock_client = MagicMock()
        mock_client.submit.return_value = {"status": "pending"}

        with patch("ovid.client.OVIDClient", return_value=mock_client), \
             patch("ovid.tmdb.get_movie", return_value=TMDB_MOVIE_DETAILS), \
             patch("ovid.tmdb.search_movies", return_value=TMDB_SEARCH_RESULTS), \
             patch("ovid.bd_disc.BDDisc.from_path", return_value=disc):
            runner = CliRunner()
            result = runner.invoke(
                main,
                ["submit", str(tmp_path), "--token", "tok", "--region", "B"],
                input="The Matrix\n1\n\n\n1\nN\n1\n",
            )

        assert result.exit_code == 0, result.output
        payload = mock_client.submit.call_args[0][0]
        assert payload["region_code"] == "B"
        assert "disc_label" not in payload  # silent skip (D-08)


class TestDVDSideAndAspectWizard:
    @patch("ovid.client.OVIDClient")
    @patch("ovid.tmdb.get_movie", return_value=TMDB_MOVIE_DETAILS)
    @patch("ovid.tmdb.search_movies", return_value=TMDB_SEARCH_RESULTS)
    @patch("ovid.disc.Disc.from_path")
    def test_side_a_widescreen_displays_hint_and_keeps_blank_edition(
        self,
        mock_from_path: MagicMock,
        mock_search: MagicMock,
        mock_get_movie: MagicMock,
        mock_client_cls: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("TMDB_API_KEY", "fake-key")
        disc = _make_disc()
        disc._vmg = VMGInfo(vts_count=2, title_count=3, disc_side=1)
        disc._vts_list[0] = VTSInfo(
            pgc_list=disc._vts_list[0].pgc_list,
            audio_streams=disc._vts_list[0].audio_streams,
            subtitle_streams=disc._vts_list[0].subtitle_streams,
            aspect_ratio="16:9",
        )
        mock_from_path.return_value = disc

        mock_client = MagicMock()
        mock_client.submit.return_value = {"status": "pending"}
        mock_client_cls.return_value = mock_client

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["submit", "/dev/dvd", "--token", "tok123"],
            input="The Matrix\n1\n\n\n1\nN\n1\n",
        )

        assert result.exit_code == 0, result.output
        assert "Side A · Widescreen (16:9)" in result.output
        payload = mock_client.submit.call_args[0][0]
        assert "edition_name" not in payload or payload.get("edition_name") is None

    @patch("ovid.client.OVIDClient")
    @patch("ovid.tmdb.get_movie", return_value=TMDB_MOVIE_DETAILS)
    @patch("ovid.tmdb.search_movies", return_value=TMDB_SEARCH_RESULTS)
    @patch("ovid.disc.Disc.from_path")
    def test_side_b_fullscreen_prefills_flipper_edition(
        self,
        mock_from_path: MagicMock,
        mock_search: MagicMock,
        mock_get_movie: MagicMock,
        mock_client_cls: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("TMDB_API_KEY", "fake-key")
        disc = _make_disc()
        disc._vmg = VMGInfo(vts_count=2, title_count=3, disc_side=2)
        disc._vts_list[0] = VTSInfo(
            pgc_list=disc._vts_list[0].pgc_list,
            audio_streams=disc._vts_list[0].audio_streams,
            subtitle_streams=disc._vts_list[0].subtitle_streams,
            aspect_ratio="4:3",
        )
        mock_from_path.return_value = disc

        mock_client = MagicMock()
        mock_client.submit.return_value = {"status": "pending"}
        mock_client_cls.return_value = mock_client

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["submit", "/dev/dvd", "--token", "tok123"],
            input="The Matrix\n1\n\n\n1\nN\n1\n",
        )

        assert result.exit_code == 0, result.output
        assert "Side B · Full Screen (4:3)" in result.output
        payload = mock_client.submit.call_args[0][0]
        assert payload["edition_name"] == "Full Screen (Side B)"

    @patch("ovid.client.OVIDClient")
    @patch("ovid.tmdb.get_movie", return_value=TMDB_MOVIE_DETAILS)
    @patch("ovid.tmdb.search_movies", return_value=TMDB_SEARCH_RESULTS)
    @patch("ovid.disc.Disc.from_path")
    def test_hybrid_dvd_audio_defaults_to_special_and_dvd_audio_edition(
        self,
        mock_from_path: MagicMock,
        mock_search: MagicMock,
        mock_get_movie: MagicMock,
        mock_client_cls: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("TMDB_API_KEY", "fake-key")
        disc = _make_disc(has_audio_ts=True)
        mock_from_path.return_value = disc

        mock_client = MagicMock()
        mock_client.submit.return_value = {"status": "pending"}
        mock_client_cls.return_value = mock_client

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["submit", "/dev/dvd", "--token", "tok123"],
            input="The Matrix\n1\n\n\n1\nN\n1\n",
        )

        assert result.exit_code == 0, result.output
        assert "DVD-Audio hybrid" in result.output
        payload = mock_client.submit.call_args[0][0]
        assert payload["release"]["content_type"] == "special"
        assert payload["edition_name"] == "DVD-Audio"
