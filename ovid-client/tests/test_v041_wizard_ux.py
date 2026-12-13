"""Comprehensive unit tests for OVID v0.4.1 CLI multi-disc, TV episode mapping & wizard UX."""

from __future__ import annotations

from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from click.testing import CliRunner
import pytest
from rich.console import Console

from ovid.cli import main
from ovid.disc import Disc
from ovid.disc_structure import (
    NormalizedDiscStructure,
    NormalizedTitle,
    NormalizedTrack,
    normalize_bd_disc,
    normalize_dvd_disc,
    to_fingerprint_json,
)
from ovid.mount import MountHandle
from ovid.readers.folder import FolderReader
from ovid.scan import (
    ScanOutcome,
    WizardSessionContext,
    _prompt_tv_episode_mappings,
    _run_wizard_with_context,
    run_multidisc_wizard_followup,
    run_wizard,
)
from ovid.submission import ContributorMetadata, build_submit_payload


def _make_dvd_mock(
    durations: list[int],
    *,
    volume_label: str | None = None,
    has_audio_ts: bool = False,
    chapter_count: int = 6,
    audio_count: int = 2,
) -> SimpleNamespace:
    audio_streams = [
        SimpleNamespace(language="en", codec="ac3", channels=6)
        for _ in range(audio_count)
    ]
    pgcs = [
        SimpleNamespace(
            duration_seconds=dur,
            chapter_count=chapter_count,
            chapter_start_times=[0.0],
        )
        for dur in durations
    ]
    vts = SimpleNamespace(
        audio_streams=audio_streams,
        subtitle_streams=[],
        pgc_list=pgcs,
        aspect_ratio="16:9",
    )
    return SimpleNamespace(
        fingerprint="dvd1-v041-test",
        source_type="FolderReader",
        vts_count=1,
        title_count=len(durations),
        _vts_list=[vts],
        _vmg=None,
        _identity_set=None,
        has_audio_ts=has_audio_ts,
        volume_label=volume_label,
    )


# ---------------------------------------------------------------------------
# 1. FolderReader.volume_label & NormalizedTitle.clip_names
# ---------------------------------------------------------------------------


def test_folder_reader_volume_label_mount_paths_and_generic_exclusions(tmp_path: Path) -> None:
    # Non-generic folder name
    disc_dir = tmp_path / "SEINFELD_S1_D1" / "VIDEO_TS"
    disc_dir.mkdir(parents=True)
    reader = FolderReader(str(disc_dir))
    assert reader.volume_label() == "SEINFELD_S1_D1"

    # Generic / tmp dir excluded
    tmp_sub = tmp_path / "tmp12345" / "VIDEO_TS"
    tmp_sub.mkdir(parents=True)
    reader_tmp = FolderReader(str(tmp_sub))
    assert reader_tmp.volume_label() is None

    # /Volumes/<LABEL> (simulated via _video_ts)
    reader._video_ts = "/Volumes/  MY_GREAT_DVD_LABEL  /VIDEO_TS"
    assert reader.volume_label() == "MY_GREAT_DVD_LABEL"

    # /media/user/<LABEL>
    reader._video_ts = "/media/trekkie/SHOW_DISC_2/VIDEO_TS"
    assert reader.volume_label() == "SHOW_DISC_2"

    # /mnt/<LABEL> with truncation to 100 chars
    long_label = "A" * 120
    reader._video_ts = f"/mnt/{long_label}/VIDEO_TS"
    assert reader.volume_label() == "A" * 100


def test_normalize_dvd_disc_sets_disc_label_from_volume_label() -> None:
    disc = _make_dvd_mock([2520], volume_label="SOPRANOS_S1D1")
    structure = normalize_dvd_disc(disc)
    assert structure.disc_label == "SOPRANOS_S1D1"


def test_normalize_bd_disc_populates_clip_names_client_only() -> None:
    play_items = [
        SimpleNamespace(clip_id="00001", clip_name="00001", in_time=0, out_time=27000000, duration_seconds=2520.0),
        SimpleNamespace(clip_id="00002", clip_name="00002", in_time=0, out_time=27000000, duration_seconds=2520.0),
    ]
    playlist = SimpleNamespace(
        header=SimpleNamespace(version="0200"),
        play_items=play_items,
        chapter_marks=[],
        audio_streams=[],
        subtitle_streams=[],
        mpls_name="00001.mpls",
    )
    bd_disc = SimpleNamespace(
        fingerprint="bd2-test",
        format_type="bd",
        source_type="FolderReader",
        tier=2,
        playlists=[playlist],
        reader=SimpleNamespace(meta_path=lambda: "/nonexistent"),
    )
    structure = normalize_bd_disc(bd_disc)
    assert structure.titles[0].clip_names == ["00001", "00002"]

    # Must NOT leak into API JSON payload
    fp_json = to_fingerprint_json(structure)
    assert "clip_names" not in fp_json["titles"][0]
    payload = build_submit_payload(
        structure,
        ContributorMetadata(title="Test", year=2020, tmdb_id=1, imdb_id="", edition_name=None, disc_number=1, total_discs=1),
    )
    assert "clip_names" not in payload["titles"][0]


# ---------------------------------------------------------------------------
# 2. Content-type override & streamlined multi-disc prompts (#56, #61)
# ---------------------------------------------------------------------------


def test_wizard_content_type_override_and_silent_new_set(monkeypatch) -> None:
    disc = _make_dvd_mock([5400])
    mock_client = MagicMock()
    mock_client.search_sets.return_value = {"results": []}
    mock_client.submit.return_value = {"status": "created"}

    monkeypatch.setattr(
        "ovid.cli._tmdb_search_flow",
        lambda con, fn: {"id": 603, "title": "The Matrix", "year": "1999", "media_type": "movie"},
    )
    monkeypatch.setattr("ovid.tmdb.get_movie", lambda tid: {"imdb_id": "tt0133093"})

    prompt_answers = iter([
        "special",  # override movie -> special
        "Bonus Disc",  # edition_name
    ])
    int_answers = iter([
        2,  # total_discs (> 1 -> skips "Part of a multi-disc set?")
        1,  # disc_number
    ])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(prompt_answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: next(int_answers))
    confirm_calls: list[str] = []
    monkeypatch.setattr("click.confirm", lambda msg, **kwargs: confirm_calls.append(msg) or False)

    buf = StringIO()
    con = Console(file=buf, force_terminal=False, width=200)
    submitted, ctx = _run_wizard_with_context(disc, mock_client, console=con)

    assert submitted == {"status": "created"}
    assert ctx.metadata.content_type == "special"
    assert ctx.metadata.total_discs == 2
    assert confirm_calls == []  # No "Part of a multi-disc set?" or "Create a new set?" prompts
    mock_client.search_sets.assert_called_once_with("The Matrix")
    assert "No open matching set found" in buf.getvalue()


def test_wizard_existing_set_infers_slots_season_and_next_episode(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    disc = _make_dvd_mock([2520, 2520])
    mock_client = MagicMock()
    mock_client.search_sets.return_value = {
        "results": [
            {
                "id": "set-42",
                "release_title": "Breaking Bad",
                "edition_name": "Season 1",
                "total_discs": 3,
                "discs": [
                    {"disc_number": 1, "episode_ranges": ["S01E01-E03"]},
                ],
            }
        ]
    }
    mock_client.submit.return_value = {"status": "created"}

    monkeypatch.setattr(
        "ovid.cli._tmdb_search_flow",
        lambda con, fn: {"id": 1396, "title": "Breaking Bad", "year": "2008", "media_type": "tv"},
    )
    monkeypatch.setattr("ovid.tmdb.get_tv", lambda tid: {"imdb_id": "tt0903747"})
    monkeypatch.setattr(
        "ovid.tmdb.get_tv_season",
        lambda tid, season: [
            {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 100 + i}
            for i in range(1, 7)
        ],
    )

    # Capture defaults passed to IntPrompt.ask and Prompt.ask
    seen_defaults: dict[str, object] = {}

    def fake_prompt(msg: str, **kwargs):
        if "Content type" in msg:
            return kwargs.get("default")
        if msg.startswith("Season ("):
            return kwargs.get("default")
        if "Edition name" in msg:
            return ""
        if "Season number" in msg:
            seen_defaults["season"] = kwargs.get("default")
            return kwargs.get("default")
        if "Accept proposed mappings" in msg:
            return "a"
        raise AssertionError(f"Unexpected Prompt.ask: {msg}")

    def fake_int_prompt(msg: str, **kwargs):
        if "Total discs" in msg:
            return 3
        if "Disc number" in msg:
            seen_defaults["disc_number"] = kwargs.get("default")
            return kwargs.get("default")
        if "Starting episode" in msg:
            seen_defaults["starting_episode"] = kwargs.get("default")
            return kwargs.get("default")
        raise AssertionError(f"Unexpected IntPrompt.ask: {msg}")

    monkeypatch.setattr("rich.prompt.Prompt.ask", fake_prompt)
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", fake_int_prompt)
    monkeypatch.setattr("click.prompt", lambda *args, **kwargs: "1")  # pick set #1

    buf = StringIO()
    con = Console(file=buf, force_terminal=False, width=200)
    _, ctx = _run_wizard_with_context(disc, mock_client, console=con)

    assert "Imported so far: Disc 1" in buf.getvalue()
    assert seen_defaults["disc_number"] == 2  # lowest missing slot
    assert seen_defaults["season"] == "1"
    assert seen_defaults["starting_episode"] == 4  # after S01E01-E03
    assert ctx.disc_set_id == "set-42"
    assert ctx.existing_slots == {1}
    assert ctx.season_number == 1
    assert ctx.next_starting_episode == 6


# ---------------------------------------------------------------------------
# 3. Episode Mapper Edit Mode Overhaul (#58, #63)
# ---------------------------------------------------------------------------


def test_episode_mapper_edit_mode_back_skip_cascade_and_reconfirm(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    structure = NormalizedDiscStructure(
        fingerprint="tv-fp",
        format="DVD",
        source_type="FolderReader",
        titles=[
            NormalizedTitle(
                title_index=0, duration_secs=4260, chapter_count=2, is_main_feature=False,
                audio_tracks=[NormalizedTrack(0, "en", "ac3", 2)],
            ),  # 71m bonus doc (playable >= 180s, NOT suggested)
            NormalizedTitle(
                title_index=1, duration_secs=2520, chapter_count=6, is_main_feature=True,
                audio_tracks=[NormalizedTrack(0, "en"), NormalizedTrack(1, "es")],
            ),
            NormalizedTitle(
                title_index=2, duration_secs=2520, chapter_count=6, is_main_feature=False,
                audio_tracks=[NormalizedTrack(0, "en"), NormalizedTrack(1, "es")],
            ),
        ],
    )
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 500 + i}
        for i in range(1, 6)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    # In edit mode:
    # - Title 0 (71m bonus, not suggested) IS visited! Enter "s" to skip it.
    # - Title 1 (suggested as 1) -> enter "3" (renumber), accept name
    # - Title 2 -> cascaded default should be "4"! Enter "b" to go back to Title 1!
    # - Title 1 -> enter "-" to skip/clear it!
    # - Title 2 -> enter "4", accept name
    # - Then re-rendered table is shown -> "a" to accept!
    seen_title_prompts: list[tuple[str, str]] = []
    answers = iter([
        "1",  # season
        "e",  # edit mode
        "s",  # Title 0: skip
        "3",  # Title 1: set to ep 3
        "Ep 3",  # Title 1 name
        "b",  # Title 2: go back to Title 1
        "-",  # Title 1: clear/skip
        "4",  # Title 2: set to ep 4
        "Ep 4",  # Title 2 name
        "a",  # accept re-rendered table
    ])

    def fake_prompt(msg: str, **kwargs):
        if "Title " in msg and "episode #" in msg:
            seen_title_prompts.append((msg.split(" ")[1], str(kwargs.get("default", ""))))
        return next(answers)

    monkeypatch.setattr("rich.prompt.Prompt.ask", fake_prompt)
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    cache: dict[int, list[dict]] = {}
    buf = StringIO()
    con = Console(file=buf, force_terminal=False, width=200)
    updated, season, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=123, console=con, episodes_cache=cache
    )

    assert season == 1
    assert next_ep == 5
    assert 1 in cache  # cached!
    assert seen_title_prompts[0][0] == "0"  # Title 0 (non-suggested >= 180s) was visited
    assert seen_title_prompts[2] == ("2", "4")  # Cascaded default after Title 1 = 3!
    assert updated.titles[0].episode_number is None
    assert updated.titles[1].episode_number is None  # cleared via '-'
    assert updated.titles[2].episode_number == 4
    output_text = buf.getvalue()
    assert "Chapters" in output_text
    assert "Audio" in output_text


# ---------------------------------------------------------------------------
# 4. Auto-eject final disc & --no-eject (#57)
# ---------------------------------------------------------------------------


def test_multidisc_followup_ejects_final_disc_and_respects_no_eject(tmp_path: Path, monkeypatch) -> None:
    disc2 = _make_dvd_mock([2520])
    mock_client = MagicMock()
    mock_client.lookup.side_effect = [{"fingerprint": "fp1", "disc_set": {"id": "set-1"}}, None]
    mock_client.submit.return_value = {"status": "created"}

    ctx = WizardSessionContext(
        metadata=ContributorMetadata(
            title="Show", year=2020, tmdb_id=None, imdb_id="", edition_name=None,
            disc_number=1, total_discs=2, content_type="movie",
        ),
        disc_set_id="set-1",
    )
    first_outcome = ScanOutcome(status="miss_submitted", fingerprint="fp1", format="DVD")
    h1 = MountHandle(read_path="/Volumes/D1", mounted_by_us=True, mount_point="/Volumes/D1", device="/dev/disk20")
    h2 = MountHandle(read_path="/Volumes/D2", mounted_by_us=True, mount_point="/Volumes/D2", device="/dev/disk20")

    eject_calls: list[bool] = []
    monkeypatch.setattr("ovid.scan.unmount_and_eject", lambda h, eject=False: eject_calls.append(eject))
    monkeypatch.setattr("ovid.scan.select_drive", lambda **kwargs: "/dev/disk20")
    monkeypatch.setattr("ovid.scan.mount_device", lambda dev: h2)
    monkeypatch.setattr("ovid.scan._open_disc_for_scan", lambda p: disc2)

    prompts = iter(["", "y"])
    monkeypatch.setattr("click.prompt", lambda *args, **kwargs: next(prompts))

    con = Console(file=StringIO(), force_terminal=False)
    run_multidisc_wizard_followup(
        first_outcome, ctx, mock_client, first_handle=h1, drive="/dev/disk20", no_eject=False, console=con
    )
    assert eject_calls == [True, True]  # Disc 1 AND final Disc 2 ejected!

    # Now with no_eject=True
    eject_calls.clear()
    mock_client.lookup.side_effect = [{"fingerprint": "fp1", "disc_set": {"id": "set-1"}}, None]
    prompts = iter(["", "y"])
    run_multidisc_wizard_followup(
        first_outcome, ctx, mock_client, first_handle=h1, drive="/dev/disk20", no_eject=True, console=con
    )
    assert eject_calls == [False, False]


def test_cli_scan_no_eject_flag_passes_through(monkeypatch) -> None:
    runner = CliRunner()
    with patch("ovid.scan.run_scan", return_value=ScanOutcome(status="known", fingerprint="fp1", format="DVD")) as mock_run:
        res = runner.invoke(main, ["scan", "/tmp/disc", "--no-eject"])
    assert res.exit_code == 0
    assert mock_run.call_args.kwargs["no_eject"] is True


# ---------------------------------------------------------------------------
# 5. Inline Episode Mapping Actions & Re-cascade (#71)
# ---------------------------------------------------------------------------


def _make_ep_structure(durations: list[int]) -> NormalizedDiscStructure:
    return NormalizedDiscStructure(
        fingerprint="tv-inline-fp",
        format="DVD",
        source_type="FolderReader",
        titles=[
            NormalizedTitle(
                title_index=i,
                duration_secs=dur,
                chapter_count=6,
                is_main_feature=(i == 0),
                audio_tracks=[NormalizedTrack(0, "en"), NormalizedTrack(1, "es")],
            )
            for i, dur in enumerate(durations)
        ],
    )


def test_inline_combine_and_split_recascades_with_tmdb_refresh(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    structure = _make_ep_structure([2520, 2520, 2520])
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 700 + i}
        for i in range(1, 7)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    # 1. 'c' without index prompts for title # defaulting to '0'; combine Title 0 -> S01E01-E02
    #    Title 1 shifts to S01E03 ('Ep 3'), Title 2 shifts to S01E04 ('Ep 4')
    # 2. 'c 0' splits Title 0 back to S01E01 ('Ep 1'), shifting Title 1->S01E02, Title 2->S01E03
    # 3. 'c 1' combines Title 1 -> S01E02-E03 ('Ep 2 / Ep 3'), shifting Title 2->S01E04 ('Ep 4')
    # 4. 'a' accepts
    combine_defaults: list[str] = []
    answers = iter(["1", "c", "0", "c 0", "c 1", "a"])

    def fake_prompt(msg: str, **kwargs):
        if "combine as two episodes" in msg:
            combine_defaults.append(str(kwargs.get("default", "")))
        return next(answers)

    monkeypatch.setattr("rich.prompt.Prompt.ask", fake_prompt)
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    buf = StringIO()
    con = Console(file=buf, force_terminal=False, width=200)
    updated, season, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=123, console=con
    )

    assert combine_defaults == ["0"]
    assert season == 1
    assert next_ep == 5
    assert updated.titles[0].episode_number == 1
    assert updated.titles[0].episode_end_number is None
    assert updated.titles[0].episode_name == "Ep 1"
    assert updated.titles[1].episode_number == 2
    assert updated.titles[1].episode_end_number == 3
    assert updated.titles[1].episode_name == "Ep 2 / Ep 3"
    assert updated.titles[1].tmdb_episode_id == 702
    assert updated.titles[2].episode_number == 4
    assert updated.titles[2].episode_end_number is None
    assert updated.titles[2].episode_name == "Ep 4"
    assert updated.titles[2].tmdb_episode_id == 704


def test_inline_split_proposed_two_part_episode(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    # Title 0 is 2x runtime (~84m) -> proposed as S01E01-E02; Title 1 is 1x -> S01E03
    structure = _make_ep_structure([5040, 2520])
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 800 + i}
        for i in range(1, 5)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    answers = iter(["1", "c 0", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    con = Console(file=StringIO(), force_terminal=False)
    updated, season, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=123, console=con
    )

    assert season == 1
    assert next_ep == 3
    assert updated.titles[0].episode_number == 1
    assert updated.titles[0].episode_end_number is None
    assert updated.titles[0].episode_name == "Ep 1"
    assert updated.titles[1].episode_number == 2
    assert updated.titles[1].episode_end_number is None
    assert updated.titles[1].episode_name == "Ep 2"
    assert updated.titles[1].tmdb_episode_id == 802


def test_inline_skip_title_and_quick_drop_cascade_subsequent_titles(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    structure = _make_ep_structure([2520, 2520, 2520])
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 900 + i}
        for i in range(1, 5)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    # Skip Title 0 via direct '0' -> 's', then quick-drop Title 1 via 'x 1'; Title 2 becomes S01E01!
    answers = iter(["1", "0", "s", "x 1", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    con = Console(file=StringIO(), force_terminal=False)
    updated, _, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=123, console=con
    )

    assert next_ep == 2
    assert updated.titles[0].episode_number is None
    assert updated.titles[1].episode_number is None
    assert updated.titles[2].episode_number == 1
    assert updated.titles[2].episode_name == "Ep 1"
    assert updated.titles[2].tmdb_episode_id == 901


def test_inline_direct_title_edit_autopopulates_tmdb_and_prompts_only_when_missing(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    structure = _make_ep_structure([2520, 2520])
    episodes = [
        {"episode_number": 1, "name": "Pilot", "runtime": 42, "tmdb_episode_id": 1001},
        {"episode_number": 2, "name": "Second", "runtime": 42, "tmdb_episode_id": 1002},
        {"episode_number": 3, "name": "Third", "runtime": 42, "tmdb_episode_id": 1003},
        # Episode 4 has no TMDB name
        {"episode_number": 4, "name": "", "runtime": 42, "tmdb_episode_id": 1004},
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    # Edit Title 0 -> "1-2" (TMDB names exist -> no manual name prompt!)
    # Edit Title 1 -> "4" (TMDB name is empty -> prompts for manual name!)
    seen_prompts: list[str] = []
    answers = iter(["1", "t 0", "1-2", "1", "4", "Custom Fourth", "a"])

    def fake_prompt(msg: str, **kwargs):
        seen_prompts.append(msg)
        return next(answers)

    monkeypatch.setattr("rich.prompt.Prompt.ask", fake_prompt)
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    con = Console(file=StringIO(), force_terminal=False)
    updated, _, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=123, console=con
    )

    assert next_ep == 5
    assert updated.titles[0].episode_number == 1
    assert updated.titles[0].episode_end_number == 2
    assert updated.titles[0].episode_name == "Pilot / Second"
    assert updated.titles[1].episode_number == 4
    assert updated.titles[1].episode_name == "Custom Fourth"
    # Only one manual episode name prompt (for S01E04, not for S01E01-E02)
    name_prompts = [p for p in seen_prompts if "Episode name for" in p]
    assert len(name_prompts) == 1
    assert "S01E04" in name_prompts[0]


def test_edit_loop_skip_previously_mapped_title_cascades_default_down(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    structure = _make_ep_structure([2520, 2520])
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 600 + i}
        for i in range(1, 4)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    # Enter edit mode ('e'), skip Title 0 (previously mapped as 1) -> Title 1's default must be '1'!
    seen_defaults: dict[str, str] = {}
    answers = iter(["1", "e", "s", "1", "Ep 1", "a"])

    def fake_prompt(msg: str, **kwargs):
        if "Title " in msg and "episode #" in msg:
            seen_defaults[msg.split(" ")[1]] = str(kwargs.get("default", ""))
        return next(answers)

    monkeypatch.setattr("rich.prompt.Prompt.ask", fake_prompt)
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    con = Console(file=StringIO(), force_terminal=False)
    updated, _, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=123, console=con
    )

    assert seen_defaults["0"] == "1"
    assert seen_defaults["1"] == "1"
    assert next_ep == 2
    assert updated.titles[0].episode_number is None
    assert updated.titles[1].episode_number == 1


def test_inline_prompt_brackets_legend_and_aliases(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    structure = _make_ep_structure([2520, 2520])
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 1100 + i}
        for i in range(1, 5)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    seen_prompts: list[str] = []
    answers = iter(["1", "combine 0", "split 0", "?", "a"])

    def fake_prompt(msg: str, **kwargs):
        seen_prompts.append(msg)
        return next(answers)

    monkeypatch.setattr("rich.prompt.Prompt.ask", fake_prompt)
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    buf = StringIO()
    con = Console(file=buf, force_terminal=False, width=200)
    updated, _, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=123, console=con
    )

    action_prompts = [p for p in seen_prompts if "Accept proposed mappings" in p]
    assert action_prompts
    assert "\\[a/c/m/e/s/u/#]" in action_prompts[0]
    # Verify Rich renders the escaped prompt brackets literally rather than eating them.
    render_buf = StringIO()
    Console(file=render_buf, force_terminal=False).print(action_prompts[0])
    assert "[a/c/m/e/s/u/#]" in render_buf.getvalue()

    out = buf.getvalue()
    assert "Commands: [a] accept  [c #] toggle Title # 1-ep <-> 2-ep" in out
    assert "[m #] mark combined dup" in out
    assert "[#=1-2] set range" in out
    assert "Title 0 -> S01E01-E02 (combined 2-ep)" in out
    assert "Title 0 -> S01E01 (split to 1-ep)" in out
    assert "Examples:" in out
    assert next_ep == 3
    assert updated.titles[0].episode_number == 1
    assert updated.titles[0].episode_end_number is None
    assert updated.titles[1].episode_number == 2


def test_inline_combine_leading_zero_and_range_hints(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    structure = _make_ep_structure([2520, 2520])
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 1200 + i}
        for i in range(1, 5)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    # Try 'c 01' (leading-zero rejection), 'c 0-1' (range hint), 'c 0 1' (multi-num hint), then 'a'
    answers = iter(["1", "c 01", "c 0-1", "c 0 1", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    buf = StringIO()
    con = Console(file=buf, force_terminal=False, width=200)
    updated, _, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=123, console=con
    )

    out = buf.getvalue()
    assert "Ambiguous title index '01'" in out
    assert "enter 'c 0' to toggle Title 0 or 'c 1' to toggle Title 1" in out
    assert out.count("takes ONE Title # to toggle it between 1-ep and 2-ep") == 2
    assert "0=1-2" in out
    # None of the rejected commands mutated Title 0 or Title 1
    assert next_ep == 3
    assert updated.titles[0].episode_number == 1
    assert updated.titles[0].episode_end_number is None
    assert updated.titles[1].episode_number == 2
    assert updated.titles[1].episode_end_number is None


def test_inline_direct_range_assignment_and_drop_recascades(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    structure = _make_ep_structure([2520, 2520, 2520])
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 1300 + i}
        for i in range(1, 6)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    # 1. '0=1-2' sets Title 0 to S01E01-E02, cascades Title 1->3, Title 2->4
    # 2. '0=s' drops Title 0, cascades Title 1->1, Title 2->2
    # 3. 'a' accepts
    answers = iter(["1", "0=1-2", "0=s", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    con = Console(file=StringIO(), force_terminal=False)
    updated, _, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=123, console=con
    )

    assert next_ep == 3
    assert updated.titles[0].episode_number is None
    assert updated.titles[1].episode_number == 1
    assert updated.titles[1].episode_name == "Ep 1"
    assert updated.titles[2].episode_number == 2
    assert updated.titles[2].episode_name == "Ep 2"


def test_inline_undo_and_reset(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    structure = _make_ep_structure([2520, 2520, 2520])
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 1400 + i}
        for i in range(1, 6)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    # 1. 'u' on clean stack -> "Nothing to undo."
    # 2. '0=1-2' -> Title 0=1-2, Title 1=3, Title 2=4
    # 3. 'x 1' -> Title 1 dropped, Title 2=3
    # 4. 'u' -> restores Title 1=3, Title 2=4
    # 5. 'r' -> resets to initial (Title 0=1, Title 1=2, Title 2=3)
    # 6. 'c 0' -> Title 0=1-2
    # 7. 'u' -> undoes 'c 0', back to Title 0=1, Title 1=2, Title 2=3
    # 8. 'a' -> accepts
    answers = iter(["1", "u", "0=1-2", "x 1", "u", "r", "c 0", "u", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    buf = StringIO()
    con = Console(file=buf, force_terminal=False, width=200)
    updated, _, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=123, console=con
    )

    out = buf.getvalue()
    assert "Nothing to undo." in out
    assert "Undid last change." in out
    assert "Reset mappings to initial proposals." in out
    assert next_ep == 4
    assert updated.titles[0].episode_number == 1
    assert updated.titles[0].episode_end_number is None
    assert updated.titles[1].episode_number == 2
    assert updated.titles[2].episode_number == 3


def test_inline_multidrop_space_comma_and_range(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    structure = _make_ep_structure([2520, 2520, 2520, 2520, 2520])
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 1500 + i}
        for i in range(1, 7)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    # Test 'x 0 01' rejected for leading-zero, then 'x 0 2 4' drops Titles 0,2,4 in one step
    # leaving Title 1 = S01E01 and Title 3 = S01E02; 'u' undoes all 3 drops in one snapshot;
    # then 'x 3-4' drops Titles 3 and 4 leaving Titles 0,1,2 = S01E01..E03; 'a' accepts.
    answers = iter(["1", "x 0 01", "x 0 2 4", "u", "x 3-4", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    buf = StringIO()
    con = Console(file=buf, force_terminal=False, width=200)
    updated, _, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=123, console=con
    )

    assert "Ambiguous title index '01'" in buf.getvalue()
    assert next_ep == 4
    assert updated.titles[0].episode_number == 1
    assert updated.titles[1].episode_number == 2
    assert updated.titles[2].episode_number == 3
    assert updated.titles[3].episode_number is None
    assert updated.titles[4].episode_number is None


def test_inline_multidrop_comma_syntax(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    structure = _make_ep_structure([2520, 2520, 2520, 2520, 2520])
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 1550 + i}
        for i in range(1, 7)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    answers = iter(["1", "x 0,2,4", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    con = Console(file=StringIO(), force_terminal=False, width=200)
    updated, _, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=123, console=con
    )

    assert next_ep == 3
    assert updated.titles[0].episode_number is None
    assert updated.titles[1].episode_number == 1
    assert updated.titles[2].episode_number is None
    assert updated.titles[3].episode_number == 2
    assert updated.titles[4].episode_number is None


def test_inline_non_consuming_combined_dup_and_auto_overlap_tagging(monkeypatch) -> None:
    from ovid.scan import _tag_overlapping_composites

    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    structure = _make_ep_structure([2520, 2520, 2520])
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 1600 + i}
        for i in range(1, 6)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    # 1. 'm 0' -> Title 0 becomes S01E01-E02 [combined_episode] (is_composite=True),
    #    Title 1 stays S01E01, Title 2 stays S01E02!
    # 2. 'dup 0' -> toggles Title 0 OFF (standard episode), re-cascades Title 1->3, Title 2->4!
    # 3. 'm 0' -> toggles Title 0 ON again, then 'a' accepts.
    answers = iter(["1", "m 0", "dup 0", "m 0", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    buf = StringIO()
    con = Console(file=buf, force_terminal=False, width=200)
    updated, _, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=123, console=con
    )

    out = buf.getvalue()
    assert "Title 0 -> S01E01-E02 [combined_episode] (non-consuming duplicate)" in out
    assert "Title 0 -> S01E01-E02 (standard episode)" in out
    assert next_ep == 3
    assert updated.titles[0].episode_number == 1
    assert updated.titles[0].episode_end_number == 2
    assert updated.titles[0].title_type == "combined_episode"
    assert updated.titles[1].episode_number == 1
    assert updated.titles[2].episode_number == 2

    # Direct unit test for _tag_overlapping_composites with 3-ep play_all
    mappings = {
        0: {"episode_number": 1, "episode_end_number": 3},
        1: {"episode_number": 1, "episode_end_number": None},
        2: {"episode_number": 2, "episode_end_number": None},
        3: {"episode_number": 3, "episode_end_number": None},
    }
    _tag_overlapping_composites(mappings)
    assert mappings[0]["is_composite"] is True
    assert mappings[0]["title_type"] == "play_all"


def test_inline_space_separated_assignment_alternate_cuts(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    # Simulate 5 playable titles (e.g. Blake's 7 disc with alternate FX cuts on Titles 2 and 4)
    structure = _make_ep_structure([2520, 2520, 2520, 2520, 2520])
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 1700 + i}
        for i in range(1, 7)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    # '01 1' rejected by leading-zero guard; '2 1' maps Title 2 -> Ep 1 (cascades 3->2, 4->3);
    # '4 2' maps Title 4 -> Ep 2; '0 s' drops Title 0 (cascades Title 1->1, Title 2->2? Wait:
    # dropping Title 0 cascades from ep 1 down to Title 1=1, Title 2=2, Title 3=3, Title 4=4).
    # Let's test '2 1', '4 2', '1 s', 'a' -> Title 0=1, Title 1=None, Title 2=1, Title 3=2, Title 4=3?
    # Better: test '01 1', '2 1', '4 2', 'a' directly so Title 2=1 and Title 4=2 are preserved!
    answers = iter(["1", "01 1", "2 1", "4 2", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    buf = StringIO()
    con = Console(file=buf, force_terminal=False, width=200)
    updated, _, _ = _prompt_tv_episode_mappings(
        structure, tmdb_id=123, console=con
    )

    assert "Ambiguous title index '01'" in buf.getvalue()
    assert updated.titles[0].episode_number == 1
    assert updated.titles[1].episode_number == 2
    assert updated.titles[2].episode_number == 1
    assert updated.titles[3].episode_number == 2
    assert updated.titles[4].episode_number == 2


# ---------------------------------------------------------------------------
# Issue #75: Layout inference, Disc 1 -> 2 -> 3 carry-over, and --tv-layout CLI
# ---------------------------------------------------------------------------


def test_infer_layout_prefs_from_mappings() -> None:
    from ovid.scan import _infer_layout_prefs_from_mappings

    structure = NormalizedDiscStructure(
        fingerprint="fp-infer",
        format="dvd",
        source_type="dvd_folder",
        titles=[
            NormalizedTitle(title_index=0, duration_secs=5040, chapter_count=20, is_main_feature=True),
            NormalizedTitle(title_index=1, duration_secs=2520, chapter_count=6, is_main_feature=False),
            NormalizedTitle(title_index=2, duration_secs=2521, chapter_count=6, is_main_feature=False),
        ],
    )
    suggestions = [
        {"title_index": 0, "episode_number": 1, "episode_end_number": 2},
        {"title_index": 1, "episode_number": 3, "episode_end_number": None},
        {"title_index": 2, "episode_number": 4, "episode_end_number": None},
    ]

    # Case 1: Title 0 marked combined_duplicate, Title 1 & 2 mapped to same episode
    final_same = {
        0: {"title_index": 0, "episode_number": 1, "episode_end_number": 2, "is_composite": True, "title_type": "combined_episode"},
        1: {"title_index": 1, "episode_number": 1, "episode_end_number": None},
        2: {"title_index": 2, "episode_number": 1, "episode_end_number": None},
    }
    inferred1 = _infer_layout_prefs_from_mappings(structure, suggestions, final_same)
    assert inferred1 is not None
    assert inferred1.alternate_cut_mode == "same_episode"
    assert inferred1.combined_cut_mode == "combined_duplicate"

    # Case 2: Title 0 dropped, Title 2 dropped
    final_drop = {
        1: {"title_index": 1, "episode_number": 1, "episode_end_number": None},
    }
    inferred2 = _infer_layout_prefs_from_mappings(structure, suggestions, final_drop)
    assert inferred2 is not None
    assert inferred2.alternate_cut_mode == "drop_alternate"
    assert inferred2.combined_cut_mode == "drop"

    # Case 3: Sequential separate mappings -> None
    final_seq = {
        0: {"title_index": 0, "episode_number": 1, "episode_end_number": 2},
        1: {"title_index": 1, "episode_number": 3, "episode_end_number": None},
        2: {"title_index": 2, "episode_number": 4, "episode_end_number": None},
    }
    assert _infer_layout_prefs_from_mappings(structure, suggestions, final_seq) is None


def test_disc1_alternate_cut_tip_and_carryover_yes_disc2_disc3(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 3000 + i}
        for i in range(1, 10)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    # Disc 1: Titles 0 & 1 are matching-duration alternate cuts
    s1 = _make_ep_structure([2520, 2521])
    disc1_answers = iter(["1", "1 1", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(disc1_answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    buf1 = StringIO()
    con1 = Console(file=buf1, force_terminal=False, width=200)
    layout_state1: dict = {}
    upd1, chosen_season, next_ep = _prompt_tv_episode_mappings(
        s1,
        tmdb_id=999,
        console=con1,
        layout_state_out=layout_state1,
    )
    assert "Detected 1 alternate-cut pair(s) (e.g. Titles 0 & 1)" in buf1.getvalue()
    assert upd1.titles[0].episode_number == 1
    assert upd1.titles[1].episode_number == 1
    assert next_ep == 2
    inferred = layout_state1["prefs"]
    assert inferred is not None
    assert inferred.alternate_cut_mode == "same_episode"

    # Now run Disc 2 and Disc 3 via run_multidisc_wizard_followup with Yes confirmation on Disc 2
    disc2_mock = _make_dvd_mock([2520, 2521])
    disc2_mock.fingerprint = "fp-disc2"
    disc3_mock = _make_dvd_mock([2520, 2521])
    disc3_mock.fingerprint = "fp-disc3"
    discs_iter = iter([disc2_mock, disc3_mock])

    monkeypatch.setattr("ovid.scan.select_drive", lambda **kwargs: "/dev/disk9")
    monkeypatch.setattr(
        "ovid.scan.mount_device",
        lambda dev: MountHandle(device=dev, read_path="/tmp/fake", mounted_by_us=False),
    )
    monkeypatch.setattr("ovid.scan.unmount_and_eject", lambda *args, **kwargs: None)
    monkeypatch.setattr("ovid.scan.eject_device", lambda *args, **kwargs: None)
    monkeypatch.setattr("ovid.scan._open_disc_for_scan", lambda p: next(discs_iter))

    submitted_payloads: list[dict] = []
    mock_client = MagicMock()
    mock_client.lookup.return_value = None
    mock_client.submit.side_effect = lambda p: (submitted_payloads.append(p), {"status": "created"})[1]

    # click.prompt: Enter for Disc 2, 'y' for Disc 2 slot, Enter for Disc 3, 'y' for Disc 3 slot
    click_prompts = iter(["", "y", "", "y"])
    monkeypatch.setattr("click.prompt", lambda *args, **kwargs: next(click_prompts))

    confirm_prompts: list[str] = []

    def fake_confirm(msg: str, default: bool = True) -> bool:
        confirm_prompts.append(msg)
        return True

    monkeypatch.setattr("click.confirm", fake_confirm)

    # Disc 2 & Disc 3: season="", starting ep=default, accept="a"
    followup_prompts = iter(["1", "a", "1", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(followup_prompts))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: kwargs.get("default", 1))

    ctx = WizardSessionContext(
        metadata=ContributorMetadata(
            title="Show",
            year=1980,
            tmdb_id=999,
            imdb_id="tt0000001",
            edition_name="Season 1",
            disc_number=1,
            total_discs=3,
            content_type="tv_series",
        ),
        disc_set_id="set-1",
        season_number=chosen_season,
        next_starting_episode=next_ep,
        tmdb_episodes_cache={1: episodes},
        layout_prefs=inferred,
        layout_prefs_confirmed=False,
    )
    first_outcome = ScanOutcome(status="miss_submitted", fingerprint="fp-disc1", format="DVD")
    buf_follow = StringIO()
    outcomes = run_multidisc_wizard_followup(
        first_outcome,
        ctx,
        mock_client,
        first_handle=None,
        console=Console(file=buf_follow, force_terminal=False),
    )

    assert len(outcomes) == 3
    # Prompted only ONCE (on Disc 2), NOT re-asked on Disc 3
    assert len(confirm_prompts) == 1
    assert "Apply Disc 1 layout pattern (alternates: same episode)?" in confirm_prompts[0]
    # Disc 2: Titles 0 & 1 both mapped to Ep 2
    d2_titles = submitted_payloads[0]["titles"]
    assert [(t["episode_number"]) for t in d2_titles] == [2, 2]
    # Disc 3: Titles 0 & 1 both mapped to Ep 3
    d3_titles = submitted_payloads[1]["titles"]
    assert [(t["episode_number"]) for t in d3_titles] == [3, 3]


def test_disc1_carryover_declined_on_disc2_does_not_reask_on_disc3(monkeypatch) -> None:
    from ovid.tmdb import SeriesLayoutPrefs

    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 42, "tmdb_episode_id": 4000 + i}
        for i in range(1, 10)
    ]

    disc2_mock = _make_dvd_mock([2520, 2521])
    disc2_mock.fingerprint = "fp-d2-no"
    disc3_mock = _make_dvd_mock([2520, 2521])
    disc3_mock.fingerprint = "fp-d3-no"
    discs_iter = iter([disc2_mock, disc3_mock])

    monkeypatch.setattr("ovid.scan.select_drive", lambda **kwargs: "/dev/disk9")
    monkeypatch.setattr(
        "ovid.scan.mount_device",
        lambda dev: MountHandle(device=dev, read_path="/tmp/fake", mounted_by_us=False),
    )
    monkeypatch.setattr("ovid.scan.unmount_and_eject", lambda *args, **kwargs: None)
    monkeypatch.setattr("ovid.scan.eject_device", lambda *args, **kwargs: None)
    monkeypatch.setattr("ovid.scan._open_disc_for_scan", lambda p: next(discs_iter))

    submitted_payloads: list[dict] = []
    mock_client = MagicMock()
    mock_client.lookup.return_value = None
    mock_client.submit.side_effect = lambda p: (submitted_payloads.append(p), {"status": "created"})[1]

    click_prompts = iter(["", "y", "", "y"])
    monkeypatch.setattr("click.prompt", lambda *args, **kwargs: next(click_prompts))

    confirm_prompts: list[str] = []

    def fake_confirm(msg: str, default: bool = True) -> bool:
        confirm_prompts.append(msg)
        return False

    monkeypatch.setattr("click.confirm", fake_confirm)

    followup_prompts = iter(["1", "a", "1", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(followup_prompts))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: kwargs.get("default", 1))

    ctx = WizardSessionContext(
        metadata=ContributorMetadata(
            title="Show",
            year=1980,
            tmdb_id=999,
            imdb_id="tt0000001",
            edition_name="Season 1",
            disc_number=1,
            total_discs=3,
            content_type="tv_series",
        ),
        disc_set_id="set-1",
        season_number=1,
        next_starting_episode=2,
        tmdb_episodes_cache={1: episodes},
        layout_prefs=SeriesLayoutPrefs(alternate_cut_mode="same_episode"),
        layout_prefs_confirmed=False,
    )
    first_outcome = ScanOutcome(status="miss_submitted", fingerprint="fp-d1-no", format="DVD")
    outcomes = run_multidisc_wizard_followup(
        first_outcome,
        ctx,
        mock_client,
        first_handle=None,
        console=Console(file=StringIO(), force_terminal=False),
    )

    assert len(outcomes) == 3
    assert len(confirm_prompts) == 1
    # Declined -> Disc 2 assigns Ep 2, 3 and Disc 3 assigns Ep 4, 5 without re-asking
    assert [t["episode_number"] for t in submitted_payloads[0]["titles"]] == [2, 3]
    assert [t["episode_number"] for t in submitted_payloads[1]["titles"]] == [4, 5]


def test_cli_scan_tv_layout_option_valid_and_invalid(monkeypatch, tmp_path: Path) -> None:
    from ovid.tmdb import SeriesLayoutPrefs

    runner = CliRunner()
    bad_res = runner.invoke(main, ["scan", str(tmp_path), "--tv-layout", "not-a-real-mode"])
    assert bad_res.exit_code == 2
    assert "--tv-layout" in bad_res.output

    captured: dict = {}

    def fake_run_scan(*args, **kwargs):
        captured["tv_layout"] = kwargs.get("tv_layout")
        return ScanOutcome(status="known", fingerprint="fp-cli", format="DVD")

    monkeypatch.setattr("ovid.scan.run_scan", fake_run_scan)
    good_res = runner.invoke(
        main,
        ["scan", str(tmp_path), "--wizard", "--tv-layout", "same-episode-alternates,combined-dup"],
    )
    assert good_res.exit_code == 0
    assert captured["tv_layout"] == SeriesLayoutPrefs(
        alternate_cut_mode="same_episode",
        combined_cut_mode="combined_duplicate",
    )


def test_p_same_and_p_drop_inline_commands_blakes7_disc3(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 50, "tmdb_episode_id": 6000 + i}
        for i in range(1, 9)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    # Blake's 7 Disc 3: Title 0 (3686s, 7ch) + Titles 1&2 (3084s, 6ch) + Titles 3&4 (2985s, 6ch)
    s_disc3 = NormalizedDiscStructure(
        fingerprint="fp-b7-d3",
        format="dvd",
        source_type="dvd_folder",
        titles=[
            NormalizedTitle(title_index=0, duration_secs=3686, chapter_count=7, is_main_feature=True),
            NormalizedTitle(title_index=1, duration_secs=3084, chapter_count=6, is_main_feature=False),
            NormalizedTitle(title_index=2, duration_secs=3084, chapter_count=6, is_main_feature=False),
            NormalizedTitle(title_index=3, duration_secs=2985, chapter_count=6, is_main_feature=False),
            NormalizedTitle(title_index=4, duration_secs=2985, chapter_count=6, is_main_feature=False),
        ],
    )

    answers = iter(["1", "p same", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 5)

    buf = StringIO()
    con = Console(file=buf, force_terminal=False, width=200)
    layout_state: dict = {}
    upd, _, next_ep = _prompt_tv_episode_mappings(
        s_disc3, tmdb_id=777, console=con, default_starting_episode=5, layout_state_out=layout_state
    )
    assert "Detected 2 alternate-cut pair(s) (e.g. Titles 1 & 2)" in buf.getvalue()
    assert upd.titles[0].episode_number is None
    assert upd.titles[1].episode_number == 5
    assert upd.titles[2].episode_number == 5
    assert upd.titles[3].episode_number == 6
    assert upd.titles[4].episode_number == 6
    assert next_ep == 7
    assert layout_state["prefs"].alternate_cut_mode == "same_episode"

    # Also test 'p drop'
    answers_drop = iter(["1", "p drop", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(answers_drop))
    layout_state_drop: dict = {}
    upd_drop, _, next_ep_drop = _prompt_tv_episode_mappings(
        s_disc3, tmdb_id=777, console=Console(file=StringIO(), force_terminal=False, width=200),
        default_starting_episode=5, layout_state_out=layout_state_drop,
    )
    assert upd_drop.titles[0].episode_number is None
    assert upd_drop.titles[1].episode_number == 5
    assert upd_drop.titles[2].episode_number is None
    assert upd_drop.titles[3].episode_number == 6
    assert upd_drop.titles[4].episode_number is None
    assert next_ep_drop == 7
    assert layout_state_drop["prefs"].alternate_cut_mode == "drop_alternate"


def test_season_final_disc_shows_unmapped_episode_length_titles(monkeypatch) -> None:
    """Season-final disc with 6 episode-length titles and 3 remaining episodes shows Titles 3-5 as (unmapped)."""
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 45, "tmdb_episode_id": 7000 + i}
        for i in range(1, 14)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    structure = NormalizedDiscStructure(
        fingerprint="fp-season-final",
        format="dvd",
        source_type="dvd_folder",
        titles=[
            NormalizedTitle(title_index=i, duration_secs=2700, chapter_count=8, is_main_feature=False)
            for i in range(6)
        ],
    )

    answers = iter(["1", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 11)

    buf = StringIO()
    con = Console(file=buf, force_terminal=False, width=200)
    upd, season, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=888, console=con, default_starting_episode=11
    )

    out = buf.getvalue()
    assert season == 1
    assert next_ep == 14
    assert "S01E11" in out
    assert "S01E12" in out
    assert "S01E13" in out
    assert out.count("(unmapped)") == 3
    assert "Other disc titles not shown" not in out
    assert upd.titles[0].episode_number == 11
    assert upd.titles[1].episode_number == 12
    assert upd.titles[2].episode_number == 13
    assert upd.titles[3].episode_number is None
    assert upd.titles[4].episode_number is None
    assert upd.titles[5].episode_number is None


def test_short_unmapped_bonus_titles_summary_and_list_command(monkeypatch) -> None:
    """Short unmapped bonus titles (<10m) show a 1-line dim summary; 'l' lists all titles without mutating mappings."""
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")
    episodes = [
        {"episode_number": i, "name": f"Ep {i}", "runtime": 45, "tmdb_episode_id": 8000 + i}
        for i in range(1, 5)
    ]
    monkeypatch.setattr("ovid.tmdb.get_tv_season", lambda tid, s: episodes)

    titles = [
        NormalizedTitle(title_index=0, duration_secs=2700, chapter_count=8, is_main_feature=True),
        NormalizedTitle(title_index=1, duration_secs=2700, chapter_count=8, is_main_feature=False),
    ] + [
        NormalizedTitle(title_index=2 + i, duration_secs=120 + i * 60, chapter_count=2, is_main_feature=False)
        for i in range(7)
    ]
    structure = NormalizedDiscStructure(
        fingerprint="fp-bonus-short",
        format="dvd",
        source_type="dvd_folder",
        titles=titles,
    )

    answers = iter(["1", "?", "l", "a"])
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda *args, **kwargs: next(answers))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *args, **kwargs: 1)

    buf = StringIO()
    con = Console(file=buf, force_terminal=False, width=200)
    upd, season, next_ep = _prompt_tv_episode_mappings(
        structure, tmdb_id=999, console=con, default_starting_episode=1
    )

    out = buf.getvalue()
    assert season == 1
    assert next_ep == 3
    assert "[l] list all" in out
    assert "list all disc titles" in out
    assert (
        "Other disc titles not shown: 2 (02:00), 3 (03:00), 4 (04:00), "
        "5 (05:00), 6 (06:00), 7 (07:00) ... (+1 more) — enter 'l' to list all titles."
    ) in out
    # After entering 'l', all 7 unmapped titles (2..8) are rendered in the table as (unmapped)
    assert out.count("(unmapped)") == 7
    assert "08:00" in out
    # Mappings were not mutated by 'l'
    assert upd.titles[0].episode_number == 1
    assert upd.titles[1].episode_number == 2
    for idx in range(2, 9):
        assert upd.titles[idx].episode_number is None


@pytest.mark.parametrize(
    ("wizard", "dry_run", "eject", "no_eject", "expected_eject"),
    [
        (True, False, False, False, True),   # single-disc wizard auto-ejects at completion
        (True, False, False, True, False),   # --no-eject suppresses wizard auto-eject
        (True, True, False, False, False),   # --dry-run does not auto-eject
        (False, False, False, False, False), # non-wizard requires explicit --eject
    ],
)
def test_run_scan_single_disc_wizard_eject_policy(
    monkeypatch,
    wizard: bool,
    dry_run: bool,
    eject: bool,
    no_eject: bool,
    expected_eject: bool,
) -> None:
    """Single-disc wizard sessions auto-eject after submission unless --no-eject or --dry-run."""
    from ovid.disc import Disc
    from ovid.mount import MountHandle
    from ovid.scan import WizardSessionContext, run_scan
    from ovid.submission import ContributorMetadata

    handle = MountHandle(
        read_path="/Volumes/BRIGADOON",
        mounted_by_us=True,
        mount_point="/Volumes/BRIGADOON",
        device="/dev/disk20",
    )
    disc = MagicMock(spec=Disc)
    disc.fingerprint = "dvdread1-889518623c5b3bd01b9adf83add8957d"
    disc.format = "DVD"
    disc.disc_label = "BRIGADOON"
    disc.structure = NormalizedDiscStructure(
        fingerprint="dvdread1-889518623c5b3bd01b9adf83add8957d",
        format="DVD",
        source_type="dvd_folder",
        titles=[],
    )

    events: list[str] = []
    eject_flags: list[bool] = []

    mock_client = MagicMock()
    mock_client.token = "tok"
    mock_client.web_base_url = "https://oviddb.org"
    mock_client.lookup.return_value = None
    mock_client.submit.side_effect = lambda payload: (events.append("submit"), {"fingerprint": payload["fingerprint"]})[1]
    mock_client.register.side_effect = lambda payload: (events.append("register"), {"fingerprint": payload["fingerprint"]})[1]

    wizard_ctx = WizardSessionContext(
        metadata=ContributorMetadata(
            title="Brigadoon",
            year=1954,
            tmdb_id=1234,
            imdb_id="",
            edition_name=None,
            disc_number=1,
            total_discs=1,
        ),
        disc_set_id=None,
    )

    monkeypatch.setattr("ovid.scan.select_drive", lambda *a, **kw: "/dev/disk20")
    monkeypatch.setattr("ovid.scan.mount_device", lambda *a, **kw: handle)
    monkeypatch.setattr("ovid.scan.normalize_disc_structure", lambda *a, **kw: disc.structure)
    monkeypatch.setattr("ovid.scan._open_disc_for_scan", lambda *a, **kw: disc)
    monkeypatch.setattr(
        "ovid.scan._run_wizard_with_context",
        lambda *a, **kw: (mock_client.submit({"fingerprint": disc.fingerprint, "format": "DVD"}), wizard_ctx),
    )
    monkeypatch.setattr(
        "ovid.scan.unmount_and_eject",
        lambda h, eject=False: (events.append(f"eject:{eject}"), eject_flags.append(eject)),
    )

    run_scan(
        None,
        mock_client,
        dry_run=dry_run,
        drive="/dev/disk20",
        eject=eject,
        no_eject=no_eject,
        wizard=wizard,
    )

    assert eject_flags == [expected_eject]
    if wizard and not dry_run:
        assert events == ["submit", f"eject:{expected_eject}"]
