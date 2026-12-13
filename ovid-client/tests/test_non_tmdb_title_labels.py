"""Tests for GitHub issue #92: naming and typing non-TMDB titles in CLI wizard."""

from __future__ import annotations

from io import StringIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from rich.console import Console

from ovid.disc_structure import NormalizedDiscStructure, NormalizedTitle
from ovid.scan import (
    _parse_inline_title_label,
    _prompt_title_labels,
    _prompt_tv_episode_mappings,
    normalize_title_type,
    run_wizard,
)
from ovid.submission import ContributorMetadata, build_submit_payload


def _make_structure(durations: list[float]) -> NormalizedDiscStructure:
    titles = [
        NormalizedTitle(
            title_index=i,
            is_main_feature=(i == 0),
            duration_secs=dur,
            chapter_count=6,
            audio_tracks=[],
            subtitle_tracks=[],
        )
        for i, dur in enumerate(durations)
    ]
    return NormalizedDiscStructure(
        fingerprint="bd2-issue92-test",
        format="Blu-ray",
        source_type="FolderReader",
        titles=titles,
    )


def _dw_s23_episodes() -> list[dict]:
    return [
        {"episode_number": 1, "name": "The Mysterious Planet (Part 1)", "id": 9201, "runtime": 25},
        {"episode_number": 2, "name": "The Mysterious Planet (Part 2)", "id": 9202, "runtime": 25},
        {"episode_number": 3, "name": "The Mysterious Planet (Part 3)", "id": 9203, "runtime": 25},
        {"episode_number": 4, "name": "The Mysterious Planet (Part 4)", "id": 9204, "runtime": 25},
    ]


# ---------------------------------------------------------------------------
# 1. Unit tests for normalize_title_type & _parse_inline_title_label
# ---------------------------------------------------------------------------


def test_normalize_title_type_aliases_and_defaults() -> None:
    assert normalize_title_type(None) == "extra"
    assert normalize_title_type("") == "extra"
    assert normalize_title_type("   ") == "extra"
    assert normalize_title_type("extras") == "extra"
    assert normalize_title_type("bonus") == "extra"
    assert normalize_title_type("doc") == "documentary"
    assert normalize_title_type("DOC") == "documentary"
    assert normalize_title_type("feat") == "featurette"
    assert normalize_title_type("comm") == "commentary"
    assert normalize_title_type("deleted") == "deleted_scenes"
    assert normalize_title_type("deleted-scene") == "deleted_scenes"
    assert normalize_title_type("bts") == "behind_the_scenes"
    assert normalize_title_type("Behind the Scenes") == "behind_the_scenes"
    assert normalize_title_type("main") == "main_feature"
    assert normalize_title_type("custom-type") == "custom_type"
    assert len(normalize_title_type("a" * 50)) == 30


def test_parse_inline_title_label_preserves_colons_in_ordinary_titles() -> None:
    assert _parse_inline_title_label("Studio & Location Footage") == (
        "extra",
        "Studio & Location Footage",
    )
    assert _parse_inline_title_label("doc: Making-of Documentary") == (
        "documentary",
        "Making-of Documentary",
    )
    assert _parse_inline_title_label("bts: Behind the Sofa (Part 1)") == (
        "behind_the_scenes",
        "Behind the Sofa (Part 1)",
    )
    assert _parse_inline_title_label("feat: Designing the TARDIS") == (
        "featurette",
        "Designing the TARDIS",
    )
    assert _parse_inline_title_label("comm: Cast & Crew Commentary") == (
        "commentary",
        "Cast & Crew Commentary",
    )
    assert _parse_inline_title_label("bonus: Photo Gallery") == (
        "extra",
        "Photo Gallery",
    )
    # Ordinary title with a colon whose prefix is NOT a known alias
    assert _parse_inline_title_label("Doctor Who: Studio Footage") == (
        "extra",
        "Doctor Who: Studio Footage",
    )


# ---------------------------------------------------------------------------
# 2. Doctor Who S23 Disc 1 scenario in _prompt_tv_episode_mappings
# ---------------------------------------------------------------------------


def test_doctor_who_s23_disc1_label_extras_and_recascade() -> None:
    # Titles 0,1,2 are short extras; Titles 3..7 are 25m (Title 4 is a documentary
    # initially suggested as S23E02 by TMDB).
    structure = _make_structure([600.0, 540.0, 480.0, 1500.0, 1500.0, 1500.0, 1500.0, 1500.0])
    episodes = _dw_s23_episodes()
    con = Console(file=StringIO(), force_terminal=False)

    prompts = iter([
        "23",  # season number
        "1",   # starting episode
        "n 0 Studio & Location Footage",
        "n 1 bts: Behind the Sofa (Part 1)",
        "n 2 The Doctor's Table",
        "n 4 doc: Making-of Documentary",
        "a",
    ])

    with (
        patch("ovid.tmdb.has_tmdb_credentials", return_value=True),
        patch("ovid.tmdb.get_tv_season", return_value=episodes),
        patch("rich.prompt.Prompt.ask", side_effect=lambda *a, **kw: next(prompts)),
        patch("rich.prompt.IntPrompt.ask", side_effect=lambda *a, **kw: int(next(prompts))),
    ):
        updated, season, next_ep = _prompt_tv_episode_mappings(
            structure,
            tmdb_id=121,
            console=con,
            default_season=23,
            default_starting_episode=1,
        )

    assert season == 23
    assert next_ep == 4

    meta = ContributorMetadata(
        title="Doctor Who",
        year=1963,
        tmdb_id=121,
        imdb_id=None,
        edition_name="Season 23",
        disc_number=1,
        total_discs=3,
        content_type="tv_series",
    )
    payload = build_submit_payload(updated, meta)
    by_idx = {t["title_index"]: t for t in payload["titles"]}

    # Labeled non-TMDB titles have display_name & title_type and NO season/episode
    assert by_idx[0]["display_name"] == "Studio & Location Footage"
    assert by_idx[0]["title_type"] == "extra"
    assert "season_number" not in by_idx[0]
    assert "episode_number" not in by_idx[0]

    assert by_idx[1]["display_name"] == "Behind the Sofa (Part 1)"
    assert by_idx[1]["title_type"] == "behind_the_scenes"
    assert "season_number" not in by_idx[1]

    assert by_idx[2]["display_name"] == "The Doctor's Table"
    assert by_idx[2]["title_type"] == "extra"
    assert "season_number" not in by_idx[2]

    assert by_idx[4]["display_name"] == "Making-of Documentary"
    assert by_idx[4]["title_type"] == "documentary"
    assert "season_number" not in by_idx[4]

    # Episodes cascaded cleanly: Title 3 -> E01, Title 5 -> E02, Title 6 -> E03
    assert (by_idx[3]["season_number"], by_idx[3]["episode_number"]) == (23, 1)
    assert (by_idx[5]["season_number"], by_idx[5]["episode_number"]) == (23, 2)
    assert (by_idx[6]["season_number"], by_idx[6]["episode_number"]) == (23, 3)


# ---------------------------------------------------------------------------
# 3. Interactive n, clear (n 0 - / x 0), undo/reset, episode overwrite, e mode
# ---------------------------------------------------------------------------


def test_interactive_n_clear_undo_reset_and_episode_overwrite() -> None:
    structure = _make_structure([400.0, 1500.0, 1500.0])
    episodes = _dw_s23_episodes()[:2]
    con = Console(file=StringIO(), force_terminal=False)

    prompts = iter([
        "23",
        "1",
        "n 0",              # interactive prompt for Title 0
        "Deleted Footage",  # name
        "deleted",          # type -> deleted_scenes
        "u",                # undo -> removes Title 0 label
        "n 0",              # re-label interactively
        "Deleted Footage",
        "deleted",
        "r",                # reset -> removes Title 0 label
        "n 0 bts: On Set",  # inline label
        "0=1",              # assign episode 1 to Title 0 -> clears its extra label
        "n 0 -",            # no-op clear on unlabeled Title 0
        "n 2 doc: Bonus Doc",
        "x 2",              # x clears labeled extra on Title 2
        "n 2 Commentary Track",
        "a",
    ])

    with (
        patch("ovid.tmdb.has_tmdb_credentials", return_value=True),
        patch("ovid.tmdb.get_tv_season", return_value=episodes),
        patch("rich.prompt.Prompt.ask", side_effect=lambda *a, **kw: next(prompts)),
        patch("rich.prompt.IntPrompt.ask", side_effect=lambda *a, **kw: int(next(prompts))),
    ):
        updated, _, _ = _prompt_tv_episode_mappings(
            structure,
            tmdb_id=121,
            console=con,
            default_season=23,
            default_starting_episode=1,
        )

    by_idx = {t.title_index: t for t in updated.titles}
    # Title 0 was assigned episode 1, so its extra label was cleared
    assert by_idx[0].season_number == 23
    assert by_idx[0].episode_number == 1
    assert by_idx[0].display_name is None
    # Title 2 kept its final label
    assert by_idx[2].display_name == "Commentary Track"
    assert by_idx[2].title_type == "extra"
    assert by_idx[2].episode_number is None


def test_edit_all_loop_supports_inline_n_label() -> None:
    structure = _make_structure([1500.0, 1500.0])
    episodes = _dw_s23_episodes()[:1]
    con = Console(file=StringIO(), force_terminal=False)

    prompts = iter([
        "23",
        "1",
        "e",                         # enter row-by-row edit mode
        "n doc: Archival Feature",   # Title 0 labeled as documentary
        "1",                         # Title 1 mapped to episode 1
        "The Mysterious Planet (Part 1)",
        "a",
    ])

    with (
        patch("ovid.tmdb.has_tmdb_credentials", return_value=True),
        patch("ovid.tmdb.get_tv_season", return_value=episodes),
        patch("rich.prompt.Prompt.ask", side_effect=lambda *a, **kw: next(prompts)),
        patch("rich.prompt.IntPrompt.ask", side_effect=lambda *a, **kw: int(next(prompts))),
    ):
        updated, _, _ = _prompt_tv_episode_mappings(
            structure,
            tmdb_id=121,
            console=con,
            default_season=23,
            default_starting_episode=1,
        )

    by_idx = {t.title_index: t for t in updated.titles}
    assert by_idx[0].display_name == "Archival Feature"
    assert by_idx[0].title_type == "documentary"
    assert by_idx[0].episode_number is None
    assert by_idx[1].episode_number == 1


# ---------------------------------------------------------------------------
# 4. _prompt_title_labels & run_wizard(..., label_titles=True) on movie disc
# ---------------------------------------------------------------------------


def test_prompt_title_labels_for_non_tv_disc() -> None:
    structure = _make_structure([5400.0, 1200.0, 300.0])
    con = Console(file=StringIO(), force_terminal=False)

    prompts = iter([
        "n 1 doc: Making Of",
        "n 2 Trailer",
        "x 2",
        "u",  # undo x 2 -> restores Title 2
        "a",
    ])

    with patch("rich.prompt.Prompt.ask", side_effect=lambda *a, **kw: next(prompts)):
        updated = _prompt_title_labels(structure, console=con)

    by_idx = {t.title_index: t for t in updated.titles}
    assert by_idx[1].display_name == "Making Of"
    assert by_idx[1].title_type == "documentary"
    assert by_idx[2].display_name == "Trailer"
    assert by_idx[2].title_type == "extra"


def test_run_wizard_label_titles_opt_in_movie_disc() -> None:
    disc = SimpleNamespace(
        fingerprint="bd2-movie-label",
        format_type="bluray",
        tier="A",
        playlists=[
            SimpleNamespace(
                playlist_id="00000.mpls",
                duration_seconds=5400.0,
                chapter_count=12,
                audio_streams=[],
                subtitle_streams=[],
                is_main_feature=True,
                title_name=None,
            ),
            SimpleNamespace(
                playlist_id="00001.mpls",
                duration_seconds=900.0,
                chapter_count=1,
                audio_streams=[],
                subtitle_streams=[],
                is_main_feature=False,
                title_name=None,
            ),
        ],
    )
    client = MagicMock()
    client.submit.return_value = {"status": "submitted"}
    con = Console(file=StringIO(), force_terminal=False)

    with (
        patch("ovid.bd_disc.BDDisc", new=type(disc)),
        patch(
            "ovid.scan.normalize_disc_structure",
            return_value=_make_structure([5400.0, 900.0]),
        ),
        patch(
            "ovid.cli._tmdb_search_flow",
            return_value={
                "id": 999,
                "title": "Test Movie",
                "year": "2020",
                "media_type": "movie",
            },
        ),
        patch("ovid.cli._disc_identity_set", return_value=None),
        patch("ovid.tmdb.get_movie", return_value={}),
        patch("click.confirm", return_value=False),
        patch(
            "rich.prompt.Prompt.ask",
            side_effect=["movie", "", "n 1 feat: Behind the Scenes", "a"],
        ),
        patch("rich.prompt.IntPrompt.ask", side_effect=[1, 1]),
    ):
        run_wizard(disc, client, console=con, label_titles=True)

    submitted_payload = client.submit.call_args[0][0]
    by_idx = {t["title_index"]: t for t in submitted_payload["titles"]}
    assert by_idx[1]["display_name"] == "Behind the Scenes"
    assert by_idx[1]["title_type"] == "featurette"
