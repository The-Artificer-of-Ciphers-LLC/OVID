"""Unit tests for Phase 1 TV series episode-to-title mapping in ovid-client."""

from __future__ import annotations

from io import StringIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import click
import pytest
import requests
from rich.console import Console

from ovid.client import OVIDClient
from ovid.disc_structure import NormalizedDiscStructure, NormalizedTitle
from ovid.scan import run_wizard
from ovid.submission import (
    ContributorMetadata,
    build_submit_payload,
    format_episode_code,
    validate_episode_fields,
)
from ovid.tmdb import get_tv_season, suggest_episode_mappings


def _mock_response(status_code: int = 200, payload: dict | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload if payload is not None else {}
    resp.raise_for_status.return_value = None
    return resp


def _make_tv_disc_mock(durations: list[int]) -> SimpleNamespace:
    """Create a minimal DVD-like mock disc with titles of the given durations."""
    pgcs = [
        SimpleNamespace(
            duration_seconds=dur,
            chapter_count=6,
            chapter_start_times=[0.0],
        )
        for dur in durations
    ]
    vts = SimpleNamespace(
        audio_streams=[],
        subtitle_streams=[],
        pgc_list=pgcs,
        aspect_ratio=None,
    )
    return SimpleNamespace(
        fingerprint="tv-fp-001",
        source_type="dvd_folder",
        vts_count=1,
        title_count=len(durations),
        _vts_list=[vts],
        _vmg=None,
        _identity_set=None,
    )


# ---------------------------------------------------------------------------
# 1. Episode code formatting & schema validation
# ---------------------------------------------------------------------------


def test_format_episode_code() -> None:
    assert format_episode_code(1, 1) == "S01E01"
    assert format_episode_code(0, 3) == "S00E03"
    assert format_episode_code(1, 1, 2) == "S01E01-E02"
    assert format_episode_code(2, 10, 10) == "S02E10"


def test_validate_episode_fields_rules() -> None:
    # Valid single, specials, and 2-part
    validate_episode_fields(
        season_number=0,
        episode_number=1,
        episode_end_number=None,
        episode_name="Unaired Pilot",
        tmdb_episode_id=101,
    )
    validate_episode_fields(
        season_number=1,
        episode_number=1,
        episode_end_number=2,
        episode_name="Pilot (1) / Pilot (2)",
        tmdb_episode_id=102,
    )

    with pytest.raises(ValueError, match="season_number must be >= 0"):
        validate_episode_fields(season_number=-1)

    with pytest.raises(ValueError, match="season_number is required"):
        validate_episode_fields(episode_number=1)

    with pytest.raises(ValueError, match="episode_number is required"):
        validate_episode_fields(season_number=1, episode_end_number=2)

    with pytest.raises(ValueError, match="episode_end_number must be >= episode_number"):
        validate_episode_fields(season_number=1, episode_number=3, episode_end_number=2)

    with pytest.raises(ValueError, match="200 characters"):
        validate_episode_fields(season_number=1, episode_number=1, episode_name="x" * 201)

    with pytest.raises(ValueError, match="tmdb_episode_id must be >= 1"):
        validate_episode_fields(tmdb_episode_id=0)


def test_build_submit_payload_includes_episode_fields_and_specials() -> None:
    structure = NormalizedDiscStructure(
        fingerprint="tv-fp-special",
        format="dvd",
        source_type="dvd_folder",
        titles=[
            NormalizedTitle(
                title_index=0,
                duration_secs=2520,
                chapter_count=6,
                is_main_feature=True,
                season_number=0,
                episode_number=1,
                episode_end_number=2,
                episode_name="Christmas Special",
                tmdb_episode_id=55501,
            ),
            NormalizedTitle(
                title_index=1,
                duration_secs=45,
                chapter_count=1,
                is_main_feature=False,
            ),
        ],
    )
    metadata = ContributorMetadata(
        title="Doctor Who",
        year=2005,
        tmdb_id=57243,
        imdb_id="tt0436992",
        edition_name=None,
        disc_number=1,
        total_discs=1,
        content_type="tv_series",
    )
    payload = build_submit_payload(structure, metadata)
    assert payload["release"]["content_type"] == "tv_series"
    t0, t1 = payload["titles"]
    assert t0["season_number"] == 0
    assert t0["episode_number"] == 1
    assert t0["episode_end_number"] == 2
    assert t0["episode_name"] == "Christmas Special"
    assert t0["tmdb_episode_id"] == 55501
    assert "season_number" not in t1
    assert "episode_number" not in t1


# ---------------------------------------------------------------------------
# 2. TMDB season fetch & duration-assisted mapping
# ---------------------------------------------------------------------------


def test_get_tv_season_normalizes_episodes(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    season_payload = {
        "id": 3624,
        "season_number": 1,
        "episodes": [
            {"id": 62086, "episode_number": 2, "name": "Cat's in the Bag...", "runtime": 48},
            {"id": 62085, "episode_number": 1, "name": "Pilot", "runtime": 58},
            {"id": 62087, "episode_number": 3, "name": "  ...And the Bag's in the River ", "runtime": None},
        ],
    }
    with patch("ovid.tmdb.requests.get", return_value=_mock_response(200, season_payload)) as mock_get:
        episodes = get_tv_season(1396, 1)

    assert mock_get.call_args.args[0] == "https://api.themoviedb.org/3/tv/1396/season/1"
    assert episodes == [
        {"episode_number": 1, "name": "Pilot", "runtime": 58, "tmdb_episode_id": 62085},
        {"episode_number": 2, "name": "Cat's in the Bag...", "runtime": 48, "tmdb_episode_id": 62086},
        {"episode_number": 3, "name": "...And the Bag's in the River", "runtime": None, "tmdb_episode_id": 62087},
    ]


def test_get_tv_season_missing_creds_and_404(monkeypatch) -> None:
    monkeypatch.delenv("TMDB_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("TMDB_API_KEY", raising=False)
    with patch("ovid.tmdb.requests.get") as mock_get:
        assert get_tv_season(1396, 1) == []
        mock_get.assert_not_called()

    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    err_resp = MagicMock(status_code=404)
    http_err = requests.HTTPError("404", response=err_resp)
    mock_resp = MagicMock(status_code=404)
    mock_resp.raise_for_status.side_effect = http_err
    with patch("ovid.tmdb.requests.get", return_value=mock_resp):
        assert get_tv_season(1396, 99) == []


def test_suggest_episode_mappings_filters_menus_and_play_all() -> None:
    titles = [
        NormalizedTitle(title_index=0, duration_secs=30, chapter_count=1, is_main_feature=False),  # menu
        NormalizedTitle(title_index=1, duration_secs=10080, chapter_count=24, is_main_feature=False),  # Play All (4x)
        NormalizedTitle(title_index=2, duration_secs=2520, chapter_count=6, is_main_feature=True),  # 42m
        NormalizedTitle(title_index=3, duration_secs=2580, chapter_count=6, is_main_feature=False),  # 43m
        NormalizedTitle(title_index=4, duration_secs=300, chapter_count=1, is_main_feature=False),  # 5m extra
    ]
    episodes = [
        {"episode_number": 1, "name": "Ep 1", "runtime": 42, "tmdb_episode_id": 1001},
        {"episode_number": 2, "name": "Ep 2", "runtime": 43, "tmdb_episode_id": 1002},
        {"episode_number": 3, "name": "Ep 3", "runtime": 42, "tmdb_episode_id": 1003},
        {"episode_number": 4, "name": "Ep 4", "runtime": 44, "tmdb_episode_id": 1004},
    ]

    mappings = suggest_episode_mappings(titles, episodes, season_number=1, starting_episode=2)
    assert [m["title_index"] for m in mappings] == [2, 3]
    assert mappings[0]["episode_code"] == "S01E02"
    assert mappings[0]["tmdb_episode_id"] == 1002
    assert mappings[1]["episode_code"] == "S01E03"
    assert mappings[1]["tmdb_episode_id"] == 1003


def test_suggest_episode_mappings_detects_two_part_episode() -> None:
    titles = [
        NormalizedTitle(title_index=0, duration_secs=25, chapter_count=1, is_main_feature=False),
        NormalizedTitle(title_index=1, duration_secs=5100, chapter_count=12, is_main_feature=True),  # ~85m (2x 42m)
        NormalizedTitle(title_index=2, duration_secs=2520, chapter_count=6, is_main_feature=False),  # 42m
    ]
    episodes = [
        {"episode_number": 1, "name": "Exodus (1)", "runtime": 42, "tmdb_episode_id": 2001},
        {"episode_number": 2, "name": "Exodus (2)", "runtime": 43, "tmdb_episode_id": 2002},
        {"episode_number": 3, "name": "Aftermath", "runtime": 42, "tmdb_episode_id": 2003},
    ]

    mappings = suggest_episode_mappings(titles, episodes, season_number=1)
    assert len(mappings) == 2
    assert mappings[0] == {
        "title_index": 1,
        "season_number": 1,
        "episode_number": 1,
        "episode_end_number": 2,
        "episode_name": "Exodus (1) / Exodus (2)",
        "tmdb_episode_id": 2001,
        "episode_code": "S01E01-E02",
    }
    assert mappings[1]["episode_code"] == "S01E03"
    assert mappings[1]["episode_end_number"] is None


def test_suggest_episode_mappings_without_runtimes_uses_duration_floor() -> None:
    titles = [
        NormalizedTitle(title_index=0, duration_secs=45, chapter_count=1, is_main_feature=False),
        NormalizedTitle(title_index=1, duration_secs=1350, chapter_count=4, is_main_feature=True),
        NormalizedTitle(title_index=2, duration_secs=1320, chapter_count=4, is_main_feature=False),
    ]
    episodes = [
        {"episode_number": 1, "name": "Pilot", "runtime": None, "tmdb_episode_id": 3001},
        {"episode_number": 2, "name": "Second", "runtime": None, "tmdb_episode_id": 3002},
    ]
    mappings = suggest_episode_mappings(titles, episodes, season_number=2)
    assert [m["episode_code"] for m in mappings] == ["S02E01", "S02E02"]


# ---------------------------------------------------------------------------
# 3. Wizard flows (accept, edit, skip, manual fallback)
# ---------------------------------------------------------------------------


def test_wizard_tv_series_accept_tmdb_mappings(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    disc = _make_tv_disc_mock([30, 2520, 2580])
    mock_client = MagicMock()
    mock_client.submit.return_value = {"status": "created"}

    monkeypatch.setattr(
        "ovid.cli._tmdb_search_flow",
        lambda con, fn: {"id": 1396, "title": "Breaking Bad", "year": "2008", "media_type": "tv"},
    )
    monkeypatch.setattr(
        "ovid.tmdb.get_tv",
        lambda tid: {"id": 1396, "title": "Breaking Bad", "year": "2008", "imdb_id": "tt0903747", "media_type": "tv"},
    )
    monkeypatch.setattr(
        "ovid.tmdb.get_tv_season",
        lambda tid, season: [
            {"episode_number": 1, "name": "Pilot", "runtime": 42, "tmdb_episode_id": 62085},
            {"episode_number": 2, "name": "Cat's in the Bag...", "runtime": 43, "tmdb_episode_id": 62086},
        ],
    )

    prompt_answers = iter([
        "tv_series",  # content_type override
        "1",          # up-front season
        "",           # edition_name (defaults to Season 1)
        "1",          # season_number in episode mapper
        "a",          # accept proposed mappings
    ])
    int_answers = iter([
        3,  # total_discs
        1,  # disc_number
        1,  # starting_episode
    ])
    mock_client.search_sets.return_value = {"results": []}
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(prompt_answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: next(int_answers))
    monkeypatch.setattr("click.confirm", lambda *args, **kwargs: False)

    con = Console(file=StringIO(), force_terminal=False)
    out = run_wizard(disc, mock_client, console=con)
    assert out == {"status": "created"}

    payload = mock_client.submit.call_args.args[0]
    assert payload["release"]["content_type"] == "tv_series"
    assert "season_number" not in payload["titles"][0]
    assert payload["titles"][1]["season_number"] == 1
    assert payload["titles"][1]["episode_number"] == 1
    assert payload["titles"][1]["episode_name"] == "Pilot"
    assert payload["titles"][1]["tmdb_episode_id"] == 62085
    assert payload["titles"][2]["episode_number"] == 2
    assert payload["titles"][2]["episode_name"] == "Cat's in the Bag..."


def test_wizard_tv_series_edit_and_manual_fallback(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    disc = _make_tv_disc_mock([2520, 2520])
    mock_client = MagicMock()
    mock_client.submit.return_value = {"status": "created"}

    monkeypatch.setattr(
        "ovid.cli._tmdb_search_flow",
        lambda con, fn: {"id": 999, "title": "My Show", "year": "2020", "media_type": "tv"},
    )
    monkeypatch.setattr(
        "ovid.tmdb.get_tv",
        lambda tid: {"id": 999, "title": "My Show", "year": "2020", "imdb_id": "", "media_type": "tv"},
    )
    # Empty season response triggers manual fallback without TMDB episodes
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, season: [])

    prompt_answers = iter([
        "tv_series",  # content_type
        "2",          # up-front season
        "",           # edition_name (defaults to Season 2)
        "2",          # season_number in episode mapper
        "5-6",        # title 0 episode range
        "Two-Part",   # title 0 episode name
        "",           # title 1 skipped
    ])
    int_answers = iter([1, 1])
    confirm_answers = iter([
        False,  # multi-disc set?
        True,   # map episodes manually?
    ])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(prompt_answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: next(int_answers))
    monkeypatch.setattr("click.confirm", lambda *args, **kwargs: next(confirm_answers))

    con = Console(file=StringIO(), force_terminal=False)
    run_wizard(disc, mock_client, console=con)

    payload = mock_client.submit.call_args.args[0]
    assert payload["titles"][0]["season_number"] == 2
    assert payload["titles"][0]["episode_number"] == 5
    assert payload["titles"][0]["episode_end_number"] == 6
    assert payload["titles"][0]["episode_name"] == "Two-Part"
    assert "episode_number" not in payload["titles"][1]


def test_wizard_tv_series_edit_proposed_mappings_and_skip(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    disc = _make_tv_disc_mock([2520, 2520])
    mock_client = MagicMock()
    mock_client.submit.return_value = {"status": "created"}

    monkeypatch.setattr(
        "ovid.cli._tmdb_search_flow",
        lambda con, fn: {"id": 1396, "title": "Breaking Bad", "year": "2008", "media_type": "tv"},
    )
    monkeypatch.setattr(
        "ovid.tmdb.get_tv",
        lambda tid: {"id": 1396, "title": "Breaking Bad", "year": "2008", "imdb_id": "tt0903747", "media_type": "tv"},
    )
    monkeypatch.setattr(
        "ovid.tmdb.get_tv_season",
        lambda tid, season: [
            {"episode_number": 1, "name": "Pilot", "runtime": 42, "tmdb_episode_id": 62085},
            {"episode_number": 2, "name": "Cat's in the Bag...", "runtime": 42, "tmdb_episode_id": 62086},
        ],
    )

    # Edit mode: override title 0 to episode 2 and title 1 skipped, then accept re-rendered table
    prompt_answers = iter([
        "tv_series",    # content_type
        "1",            # up-front season
        "",             # edition_name
        "1",            # season_number in episode mapper
        "e",            # edit proposed mappings
        "2",            # title 0 -> episode 2
        "Custom Name",  # title 0 episode name
        "s",            # title 1 -> skip
        "a",            # accept updated table
    ])
    int_answers = iter([1, 1, 1])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(prompt_answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: next(int_answers))
    monkeypatch.setattr("click.confirm", lambda *args, **kwargs: False)

    con = Console(file=StringIO(), force_terminal=False)
    run_wizard(disc, mock_client, console=con)
    payload = mock_client.submit.call_args.args[0]
    assert payload["titles"][0]["episode_number"] == 2
    assert payload["titles"][0]["episode_name"] == "Custom Name"
    assert payload["titles"][0]["tmdb_episode_id"] == 62086
    assert "episode_number" not in payload["titles"][1]

    # Skip mode (blank season)
    prompt_answers_skip = iter(["tv_series", "", "", ""])
    int_answers_skip = iter([1, 1])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(prompt_answers_skip))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: next(int_answers_skip))
    run_wizard(disc, mock_client, console=con)
    payload_skip = mock_client.submit.call_args.args[0]
    assert "season_number" not in payload_skip["titles"][0]
    assert "episode_number" not in payload_skip["titles"][0]


# ---------------------------------------------------------------------------
# 4. OVIDClient.patch_disc_titles
# ---------------------------------------------------------------------------


def test_client_patch_disc_titles_success_and_error() -> None:
    client = OVIDClient(base_url="https://api.ovid.test", token="tok-123")
    titles = [
        {
            "title_index": 0,
            "season_number": 1,
            "episode_number": 1,
            "episode_name": "Pilot",
            "tmdb_episode_id": 62085,
        }
    ]
    mock_resp = _mock_response(200, {"updated": 1})
    with patch.object(client._session, "patch", return_value=mock_resp) as mock_patch:
        res = client.patch_disc_titles("fp-abc", titles, edit_note="Add episode numbers")

    assert res == {"updated": 1}
    mock_patch.assert_called_once_with(
        "https://api.ovid.test/v1/disc/fp-abc/titles",
        json={"titles": titles, "edit_note": "Add episode numbers"},
        headers={"Authorization": "Bearer tok-123"},
    )

    err_resp = MagicMock(status_code=422, text="Invalid payload")
    err_resp.json.return_value = {"message": "episode_number requires season_number"}
    with patch.object(client._session, "patch", return_value=err_resp):
        with pytest.raises(click.ClickException, match="API patch_disc_titles failed \\(422\\)"):
            client.patch_disc_titles("fp-abc", titles)


# ---------------------------------------------------------------------------
# 5. v0.4.1 Episode Mapping Enhancements (#60 & #63)
# ---------------------------------------------------------------------------


def test_suggest_episode_mappings_rejects_157x_bonus_documentary() -> None:
    """71m (1.57x of 45m) bonus documentary falls between 1.35x and 1.65x and is rejected."""
    titles = [
        NormalizedTitle(title_index=0, duration_secs=2700, chapter_count=6, is_main_feature=False),  # 45m (1.0x)
        NormalizedTitle(title_index=1, duration_secs=4260, chapter_count=2, is_main_feature=False),  # 71m (1.57x)
        NormalizedTitle(title_index=2, duration_secs=2680, chapter_count=6, is_main_feature=False),  # 44.7m (1.0x)
    ]
    episodes = [
        {"episode_number": 1, "name": "Ep 1", "runtime": 45, "tmdb_episode_id": 101},
        {"episode_number": 2, "name": "Ep 2", "runtime": 45, "tmdb_episode_id": 102},
        {"episode_number": 3, "name": "Ep 3", "runtime": 45, "tmdb_episode_id": 103},
    ]
    mappings = suggest_episode_mappings(titles, episodes, season_number=1)
    assert [m["title_index"] for m in mappings] == [0, 2]
    assert [m["episode_code"] for m in mappings] == ["S01E01", "S01E02"]


def test_suggest_episode_mappings_structural_profile_rejects_bonus_featurette() -> None:
    """When 1x cluster has median_chapters >= 4 and median_audio >= 2, reject ch<=2 & audio<=1."""
    from ovid.disc_structure import NormalizedTrack

    ep_tracks = [
        NormalizedTrack(track_index=0, language_code="en", codec="ac3", channels=6),
        NormalizedTrack(track_index=1, language_code="es", codec="ac3", channels=2),
    ]
    bonus_tracks = [
        NormalizedTrack(track_index=0, language_code="en", codec="ac3", channels=2),
    ]
    titles = [
        NormalizedTitle(title_index=0, duration_secs=2600, chapter_count=6, is_main_feature=False, audio_tracks=ep_tracks),
        NormalizedTitle(title_index=1, duration_secs=2600, chapter_count=1, is_main_feature=False, audio_tracks=bonus_tracks),  # 1x-dur bonus!
        NormalizedTitle(title_index=2, duration_secs=5200, chapter_count=2, is_main_feature=False, audio_tracks=bonus_tracks),  # 2x-dur bonus!
        NormalizedTitle(title_index=3, duration_secs=2650, chapter_count=6, is_main_feature=False, audio_tracks=ep_tracks),
    ]
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 44, "tmdb_episode_id": 200 + i}
        for i in range(1, 5)
    ]
    mappings = suggest_episode_mappings(titles, episodes, season_number=1)
    assert [m["title_index"] for m in mappings] == [0, 3]
    assert [m["episode_code"] for m in mappings] == ["S01E01", "S01E02"]


def test_suggest_episode_mappings_dvd_play_all_does_not_shift_episodes() -> None:
    """Play-All title before individual episodes is annotated without shifting ep_idx."""
    titles = [
        NormalizedTitle(title_index=0, duration_secs=10080, chapter_count=24, is_main_feature=True),  # Play All (4x)
        NormalizedTitle(title_index=1, duration_secs=2520, chapter_count=6, is_main_feature=False),
        NormalizedTitle(title_index=2, duration_secs=2520, chapter_count=6, is_main_feature=False),
        NormalizedTitle(title_index=3, duration_secs=2520, chapter_count=6, is_main_feature=False),
        NormalizedTitle(title_index=4, duration_secs=2520, chapter_count=6, is_main_feature=False),
    ]
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 300 + i}
        for i in range(1, 6)
    ]
    mappings = suggest_episode_mappings(titles, episodes, season_number=1)
    assert len(mappings) == 5
    play_all = mappings[0]
    assert play_all["title_index"] == 0
    assert play_all["is_composite"] is True
    assert play_all["title_type"] == "play_all"
    assert play_all["episode_code"] == "S01E01-E04"
    # Individual episodes must NOT be shifted
    assert [m["episode_code"] for m in mappings[1:]] == ["S01E01", "S01E02", "S01E03", "S01E04"]


def test_suggest_episode_mappings_bd_clip_names_combined_episode() -> None:
    """Blu-ray combined 2-part title detected by clip_names without shifting individual episodes."""
    titles = [
        NormalizedTitle(
            title_index=0, duration_secs=5040, chapter_count=12, is_main_feature=True,
            clip_names=["00001", "00002"],
        ),
        NormalizedTitle(
            title_index=1, duration_secs=2520, chapter_count=6, is_main_feature=False,
            clip_names=["00001"],
        ),
        NormalizedTitle(
            title_index=2, duration_secs=2520, chapter_count=6, is_main_feature=False,
            clip_names=["00002"],
        ),
    ]
    episodes = [
        {"episode_number": 1, "name": "Part 1", "runtime": 42, "tmdb_episode_id": 401},
        {"episode_number": 2, "name": "Part 2", "runtime": 42, "tmdb_episode_id": 402},
    ]
    mappings = suggest_episode_mappings(titles, episodes, season_number=2)
    assert len(mappings) == 3
    assert mappings[0]["title_index"] == 0
    assert mappings[0]["is_composite"] is True
    assert mappings[0]["title_type"] == "combined_episode"
    assert mappings[0]["episode_code"] == "S02E01-E02"
    assert mappings[1]["episode_code"] == "S02E01"
    assert mappings[2]["episode_code"] == "S02E02"


# ---------------------------------------------------------------------------
# 6. TV Season Normalization, Volume-Label Hints & Set Filtering (#68)
# ---------------------------------------------------------------------------


def test_parse_season_number_and_canonical_label() -> None:
    from ovid.scan import canonical_season_label, format_tv_edition_name, parse_season_number

    assert parse_season_number("Season Five") == 5
    assert parse_season_number("Season 5") == 5
    assert parse_season_number("5") == 5
    assert parse_season_number("S05") == 5
    assert parse_season_number("s5") == 5
    assert parse_season_number("Complete Fifth Season") == 5
    assert parse_season_number("The Complete Third Season") == 3
    assert parse_season_number("Twentieth Season") == 20
    assert parse_season_number("Season Twenty") == 20
    assert parse_season_number("5th Season") == 5
    assert parse_season_number("Season 5 (Remastered)") == 5
    assert parse_season_number("0") == 0
    assert parse_season_number("Complete Series") is None
    assert parse_season_number("Remastered") is None
    assert parse_season_number("") is None
    assert parse_season_number(None) is None

    assert canonical_season_label(5) == "Season 5"
    assert format_tv_edition_name("", 5) == "Season 5"
    assert format_tv_edition_name("Remastered", 5) == "Season 5 (Remastered)"
    assert format_tv_edition_name("Season Five", 5) == "Season Five"
    assert format_tv_edition_name("5", 5) == "Season 5"
    assert format_tv_edition_name("Complete Series", None) == "Complete Series"


def test_extract_volume_label_hints() -> None:
    from ovid.scan import extract_volume_label_hints

    assert extract_volume_label_hints("STAR TREK TNG S5 D1") == (5, 1)
    assert extract_volume_label_hints("PEANUTS_1960_COLLECTION_DISC_2") == (None, 2)
    assert extract_volume_label_hints("BREAKING_BAD_S01_D03") == (1, 3)
    assert extract_volume_label_hints("SHOW_S05D02") == (5, 2)
    assert extract_volume_label_hints("TNG_SEASON_FIVE_DISC_4") == (5, 4)
    assert extract_volume_label_hints("3D_MOVIE_2015") == (None, None)
    assert extract_volume_label_hints(None) == (None, None)
    assert extract_volume_label_hints("") == (None, None)


def test_filter_matching_sets_excludes_conflicting_seasons_and_full_sets() -> None:
    from ovid.scan import filter_matching_sets

    sets = [
        {
            "id": "set-s3-full",
            "release_title": "Star Trek: The Next Generation",
            "edition_name": "Season Three",
            "total_discs": 6,
            "discs": [{"disc_number": i} for i in range(1, 7)],
        },
        {
            "id": "set-s3-open",
            "release_title": "Star Trek: The Next Generation",
            "edition_name": "Season 3",
            "total_discs": 6,
            "discs": [{"disc_number": 1}],
        },
        {
            "id": "set-s5-full",
            "release_title": "Star Trek: The Next Generation",
            "edition_name": "Season Five",
            "total_discs": 6,
            "discs": [{"disc_number": i} for i in range(1, 7)],
        },
        {
            "id": "set-s5-open",
            "release_title": "Star Trek: The Next Generation",
            "edition_name": "Season Five",
            "total_discs": 6,
            "discs": [{"disc_number": 1}, {"disc_number": 2}],
        },
    ]

    filtered = filter_matching_sets(sets, requested_season=5, requested_edition="Season 5")
    assert [s["id"] for s in filtered] == ["set-s5-open"]

    # If no open matching set exists (e.g. only Season Three 6/6 and Season Five 6/6)
    only_conflict_or_full = filter_matching_sets(
        [sets[0], sets[2]], requested_season=5, requested_edition="Season 5"
    )
    assert only_conflict_or_full == []


def test_wizard_tng_season_five_skips_full_season_three_and_carries_season_from_volume_label(
    monkeypatch,
) -> None:
    from ovid.scan import _run_wizard_with_context

    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    disc = _make_tv_disc_mock([2700, 2700])
    disc.volume_label = "STAR TREK TNG S5 D2"

    mock_client = MagicMock()
    # search_sets returns Season Three (6/6) and Season Three (2/6) — neither is an open Season 5 set
    mock_client.search_sets.return_value = {
        "results": [
            {
                "id": "set-tng-s3-full",
                "release_title": "Star Trek: The Next Generation",
                "edition_name": "Season Three",
                "total_discs": 6,
                "discs": [{"disc_number": i} for i in range(1, 7)],
            },
            {
                "id": "set-tng-s3-open",
                "release_title": "Star Trek: The Next Generation",
                "edition_name": "Season Three",
                "total_discs": 6,
                "discs": [{"disc_number": 1, "episode_ranges": ["S03E01-E04"]}],
            },
        ]
    }
    mock_client.submit.return_value = {"status": "created"}

    def fake_search_flow(con, fn, *, default_query=None):
        assert default_query == "Star Trek Tng"
        return {
            "id": 655,
            "title": "Star Trek: The Next Generation",
            "year": "1987",
            "media_type": "tv",
        }

    monkeypatch.setattr(
        "ovid.cli._tmdb_search_flow",
        fake_search_flow,
    )
    monkeypatch.setattr("ovid.tmdb.get_tv", lambda tid: {"imdb_id": "tt0092455"})
    monkeypatch.setattr(
        "ovid.tmdb.get_tv_season",
        lambda tid, season: [
            {"episode_number": i, "name": f"S5 Ep {i}", "runtime": 45, "tmdb_episode_id": 500 + i}
            for i in range(1, 9)
        ],
    )

    seen_defaults: dict[str, object] = {}

    def fake_prompt(msg: str, **kwargs):
        if "Content type" in msg:
            return kwargs.get("default")
        if msg.startswith("Season ("):
            seen_defaults["upfront_season"] = kwargs.get("default")
            return kwargs.get("default")  # accept "5" from volume label
        if "Edition name" in msg:
            seen_defaults["edition_name"] = kwargs.get("default")
            return kwargs.get("default")  # accept "Season 5"
        if "Season number" in msg:
            seen_defaults["ep_season"] = kwargs.get("default")
            return kwargs.get("default")  # accept carried-forward "5" without re-typing
        if "Accept proposed mappings" in msg:
            return "a"
        raise AssertionError(f"Unexpected Prompt.ask: {msg}")

    def fake_int_prompt(msg: str, **kwargs):
        if "Total discs" in msg:
            return 6
        if "Disc number" in msg:
            seen_defaults["disc_number"] = kwargs.get("default")
            return kwargs.get("default")  # accept 2 from volume label
        if "Starting episode" in msg:
            return 5
        raise AssertionError(f"Unexpected IntPrompt.ask: {msg}")

    monkeypatch.setattr("rich.prompt.Prompt.ask", fake_prompt)
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", fake_int_prompt)
    # click.prompt must NOT be called because all returned sets were filtered out
    monkeypatch.setattr(
        "click.prompt",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Select set prompt should be skipped")),
    )

    buf = StringIO()
    con = Console(file=buf, force_terminal=False)
    _, ctx = _run_wizard_with_context(disc, mock_client, console=con)

    output = buf.getvalue()
    assert "No open matching set found" in output
    assert seen_defaults["upfront_season"] == "5"
    assert seen_defaults["edition_name"] == "Season 5"
    assert seen_defaults["ep_season"] == "5"
    assert seen_defaults["disc_number"] == 2
    assert ctx.metadata.edition_name == "Season 5"
    assert ctx.metadata.disc_number == 2
    assert ctx.season_number == 5
    assert ctx.disc_set_id is None

    payload = mock_client.submit.call_args.args[0]
    assert payload["edition_name"] == "Season 5"
    assert payload["titles"][0]["season_number"] == 5
    assert payload["titles"][0]["episode_number"] == 5


def test_wizard_manual_s_search_preserves_unfiltered_results(monkeypatch) -> None:
    from ovid.scan import _run_wizard_with_context

    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    disc = _make_tv_disc_mock([2700])
    disc.volume_label = "STAR TREK TNG S5 D1"

    mock_client = MagicMock()
    # First search returns an open Season 5 set so Select set prompt appears;
    # user presses 's' and searches manually, which must show unfiltered results (including Season Three).
    s5_open = {
        "id": "set-s5",
        "release_title": "Star Trek: The Next Generation",
        "edition_name": "Season Five",
        "total_discs": 6,
        "discs": [{"disc_number": 1}],
    }
    s3_full = {
        "id": "set-s3",
        "release_title": "Star Trek: The Next Generation",
        "edition_name": "Season Three",
        "total_discs": 6,
        "discs": [{"disc_number": i} for i in range(1, 7)],
    }
    mock_client.search_sets.side_effect = [
        {"results": [s5_open, s3_full]},
        {"results": [s3_full]},
    ]
    mock_client.submit.return_value = {"status": "created"}

    def fake_search_flow(con, fn, *, default_query=None):
        assert default_query == "Star Trek Tng"
        return {
            "id": 655,
            "title": "Star Trek: The Next Generation",
            "year": "1987",
            "media_type": "tv",
        }

    monkeypatch.setattr(
        "ovid.cli._tmdb_search_flow",
        fake_search_flow,
    )
    monkeypatch.setattr("ovid.tmdb.get_tv", lambda tid: {"imdb_id": "tt0092455"})
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, season: [])

    def fake_prompt(msg: str, **kwargs):
        if "Content type" in msg:
            return kwargs.get("default")
        if msg.startswith("Season ("):
            return "5"
        if "Edition name" in msg:
            return "Remastered"  # tests Season 5 (Remastered) formatting
        if "Season number" in msg:
            return ""  # skip episode mapping
        raise AssertionError(f"Unexpected Prompt.ask: {msg}")

    int_answers = iter([6, 1])
    monkeypatch.setattr("rich.prompt.Prompt.ask", fake_prompt)
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: next(int_answers))

    click_prompts = iter(["s", "Star Trek", "1"])
    monkeypatch.setattr("click.prompt", lambda *args, **kwargs: next(click_prompts))

    buf = StringIO()
    con = Console(file=buf, force_terminal=False)
    _, ctx = _run_wizard_with_context(disc, mock_client, console=con)

    assert ctx.metadata.edition_name == "Season 5 (Remastered)"
    # Manual 's' search showed Season Three even though it was 6/6 and Season 3
    assert "Season Three (6/6 discs linked" in buf.getvalue()
    assert ctx.disc_set_id == "set-s3"


# ---------------------------------------------------------------------------
# Issue #75: SeriesLayoutPrefs, detect_alternate_cut_pairs, suggest_episode_mappings
# ---------------------------------------------------------------------------


def test_series_layout_prefs_and_parse_tv_layout_option() -> None:
    from ovid.tmdb import SeriesLayoutPrefs, parse_tv_layout_option

    empty = SeriesLayoutPrefs()
    assert empty.is_empty() is True
    assert empty.describe() == "default"
    assert parse_tv_layout_option("").is_empty() is True

    p1 = parse_tv_layout_option("same-episode-alternates, combined-dup")
    assert p1.alternate_cut_mode == "same_episode"
    assert p1.combined_cut_mode == "combined_duplicate"
    assert p1.is_empty() is False
    assert "alternates: same episode" in p1.describe()
    assert "combined: duplicate" in p1.describe()

    p2 = parse_tv_layout_option("drop-alternates,drop-combined")
    assert p2.alternate_cut_mode == "drop_alternate"
    assert p2.combined_cut_mode == "drop"

    p3 = parse_tv_layout_option("separate-alternates,consume-combined")
    assert p3.alternate_cut_mode == "separate"
    assert p3.combined_cut_mode == "consume"

    with pytest.raises(ValueError, match="Unknown --tv-layout token"):
        parse_tv_layout_option("same-episode-alternates,bogus-mode")


def test_detect_alternate_cut_pairs() -> None:
    from ovid.tmdb import detect_alternate_cut_pairs

    titles = [
        {"title_index": 0, "duration_secs": 2520.0, "chapter_count": 6},
        {"title_index": 1, "duration_secs": 2522.5, "chapter_count": 6},
        {"title_index": 2, "duration_secs": 5040.0, "chapter_count": 12},
        {"title_index": 3, "duration_secs": 2550.0, "chapter_count": 6},
        # Non-consecutive same-band pair with matching duration and None chapters on one
        {"title_index": 4, "duration_secs": 2551.0, "chapter_count": None},
        # Chapter mismatch should NOT pair
        {"title_index": 5, "duration_secs": 2600.0, "chapter_count": 6},
        {"title_index": 6, "duration_secs": 2600.0, "chapter_count": 8},
    ]
    assert detect_alternate_cut_pairs(titles) == [(0, 1), (3, 4)]

    # Three identical titles -> each index appears in at most one pair
    triple = [
        {"title_index": 0, "duration_secs": 2500.0, "chapter_count": 6},
        {"title_index": 1, "duration_secs": 2500.0, "chapter_count": 6},
        {"title_index": 2, "duration_secs": 2500.0, "chapter_count": 6},
    ]
    assert detect_alternate_cut_pairs(triple) == []

    # Four identical-duration regular episodes -> NOT flagged as alternate-cut twins
    four_regular = [
        {"title_index": i, "duration_secs": 2700.0, "chapter_count": 6}
        for i in range(4)
    ]
    assert detect_alternate_cut_pairs(four_regular) == []


def test_suggest_episode_mappings_alternate_cut_modes() -> None:
    from ovid.tmdb import SeriesLayoutPrefs

    titles = [
        {"title_index": 0, "duration_secs": 2520.0, "chapter_count": 6},
        {"title_index": 1, "duration_secs": 2521.0, "chapter_count": 6},
        {"title_index": 2, "duration_secs": 2580.0, "chapter_count": 6},
        {"title_index": 3, "duration_secs": 2582.0, "chapter_count": 6},
    ]
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 100 + i}
        for i in range(1, 5)
    ]

    # Default / separate: 1, 2, 3, 4
    default_maps = suggest_episode_mappings(titles, episodes, 1, starting_episode=1)
    assert [(m["title_index"], m["episode_number"]) for m in default_maps] == [
        (0, 1), (1, 2), (2, 3), (3, 4)
    ]
    sep_maps = suggest_episode_mappings(
        titles, episodes, 1, starting_episode=1,
        layout_prefs=SeriesLayoutPrefs(alternate_cut_mode="separate"),
    )
    assert [(m["title_index"], m["episode_number"]) for m in sep_maps] == [
        (0, 1), (1, 2), (2, 3), (3, 4)
    ]

    # drop_alternate: only 0 -> Ep 1, 2 -> Ep 2
    drop_maps = suggest_episode_mappings(
        titles, episodes, 1, starting_episode=1,
        layout_prefs=SeriesLayoutPrefs(alternate_cut_mode="drop_alternate"),
    )
    assert [(m["title_index"], m["episode_number"]) for m in drop_maps] == [
        (0, 1), (2, 2)
    ]

    # same_episode: 0 & 1 -> Ep 1, 2 & 3 -> Ep 2
    same_maps = suggest_episode_mappings(
        titles, episodes, 1, starting_episode=1,
        layout_prefs=SeriesLayoutPrefs(alternate_cut_mode="same_episode"),
    )
    assert [(m["title_index"], m["episode_number"], m["episode_name"]) for m in same_maps] == [
        (0, 1, "Ep 1"),
        (1, 1, "Ep 1"),
        (2, 2, "Ep 2"),
        (3, 2, "Ep 2"),
    ]


def test_suggest_episode_mappings_combined_cut_modes() -> None:
    from ovid.tmdb import SeriesLayoutPrefs

    # Title 0 is a 2x combined cut whose chapters don't match 1+2 (so heuristic doesn't auto-link it)
    titles = [
        {"title_index": 0, "duration_secs": 5040.0, "chapter_count": 20},
        {"title_index": 1, "duration_secs": 2520.0, "chapter_count": 6},
        {"title_index": 2, "duration_secs": 2520.0, "chapter_count": 6},
    ]
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 200 + i}
        for i in range(1, 5)
    ]

    # Default / consume: Title 0 consumes Ep 1-2, Title 1->3, Title 2->4
    consume_maps = suggest_episode_mappings(
        titles, episodes, 1, starting_episode=1,
        layout_prefs=SeriesLayoutPrefs(combined_cut_mode="consume"),
    )
    assert [(m["title_index"], m["episode_number"], m["episode_end_number"]) for m in consume_maps] == [
        (0, 1, 2), (1, 3, None), (2, 4, None)
    ]

    # drop: Title 0 skipped, Title 1->1, Title 2->2
    drop_maps = suggest_episode_mappings(
        titles, episodes, 1, starting_episode=1,
        layout_prefs=SeriesLayoutPrefs(combined_cut_mode="drop"),
    )
    assert [(m["title_index"], m["episode_number"], m["episode_end_number"]) for m in drop_maps] == [
        (1, 1, None), (2, 2, None)
    ]

    # combined_duplicate: Title 0 is non-consuming combined_episode Ep 1-2, Title 1->1, Title 2->2
    dup_maps = suggest_episode_mappings(
        titles, episodes, 1, starting_episode=1,
        layout_prefs=SeriesLayoutPrefs(combined_cut_mode="combined_duplicate"),
    )
    assert len(dup_maps) == 3
    assert dup_maps[0]["title_index"] == 0
    assert dup_maps[0]["episode_number"] == 1
    assert dup_maps[0]["episode_end_number"] == 2
    assert dup_maps[0]["is_composite"] is True
    assert dup_maps[0]["title_type"] == "combined_episode"
    assert dup_maps[1]["title_index"] == 1 and dup_maps[1]["episode_number"] == 1
    assert dup_maps[2]["title_index"] == 2 and dup_maps[2]["episode_number"] == 2

    # combined_duplicate with < 2 episodes remaining does not emit combined_episode
    one_ep_left = suggest_episode_mappings(
        titles, episodes, 1, starting_episode=4,
        layout_prefs=SeriesLayoutPrefs(combined_cut_mode="combined_duplicate"),
    )
    assert [(m["title_index"], m["episode_number"]) for m in one_ep_left] == [(1, 4)]


def test_blakes7_disc3_bonus_play_all_and_unpaired_outlier_filter() -> None:
    from ovid.tmdb import SeriesLayoutPrefs

    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 50, "tmdb_episode_id": 500 + i}
        for i in range(1, 9)
    ]

    # Case A: DVD / without Blu-ray clip names (unpaired +21.5% outlier Title 0 excluded)
    dvd_titles = [
        {"title_index": 0, "duration_secs": 3686.0, "chapter_count": 7},   # 1:01:26 bonus play-all
        {"title_index": 1, "duration_secs": 3084.0, "chapter_count": 6},   # 51:24 Ep 5
        {"title_index": 2, "duration_secs": 3084.0, "chapter_count": 6},   # 51:24 Ep 5 alt
        {"title_index": 3, "duration_secs": 2985.0, "chapter_count": 6},   # 49:45 Ep 6
        {"title_index": 4, "duration_secs": 2985.0, "chapter_count": 6},   # 49:45 Ep 6 alt
    ]
    dvd_maps = suggest_episode_mappings(
        dvd_titles,
        episodes,
        1,
        starting_episode=5,
        layout_prefs=SeriesLayoutPrefs(alternate_cut_mode="same_episode"),
    )
    assert [(m["title_index"], m["episode_code"]) for m in dvd_maps] == [
        (1, "S01E05"),
        (2, "S01E05"),
        (3, "S01E06"),
        (4, "S01E06"),
    ]

    # Case B: Blu-ray with short bonus clips (Bonus Features Play-All filter excludes Title 0)
    bd_titles = [
        {
            "title_index": 0,
            "duration_secs": 3686.0,
            "chapter_count": 7,
            "clip_names": ["00010", "00011", "00012"],
        },
        {"title_index": 1, "duration_secs": 3084.0, "chapter_count": 6, "clip_names": ["00001"]},
        {"title_index": 2, "duration_secs": 3084.0, "chapter_count": 6, "clip_names": ["00002"]},
        {"title_index": 3, "duration_secs": 2985.0, "chapter_count": 6, "clip_names": ["00003"]},
        {"title_index": 4, "duration_secs": 2985.0, "chapter_count": 6, "clip_names": ["00004"]},
        {"title_index": 5, "duration_secs": 900.0, "chapter_count": 1, "clip_names": ["00010"]},
        {"title_index": 6, "duration_secs": 1200.0, "chapter_count": 1, "clip_names": ["00011"]},
    ]
    bd_maps = suggest_episode_mappings(
        bd_titles,
        episodes,
        1,
        starting_episode=5,
        layout_prefs=SeriesLayoutPrefs(alternate_cut_mode="same_episode"),
    )
    assert [(m["title_index"], m["episode_code"]) for m in bd_maps] == [
        (1, "S01E05"),
        (2, "S01E05"),
        (3, "S01E06"),
        (4, "S01E06"),
    ]
