"""Tests for DVD volume label reading, title hint extraction, and wizard pre-fill (#90)."""

from __future__ import annotations

import io
from io import StringIO
from unittest.mock import MagicMock

import pycdlib
import pytest
from rich.console import Console

from conftest import make_test_iso, make_vmg_ifo, make_vts_ifo
from ovid.cli import _tmdb_search_flow
from ovid.readers.drive import DriveReader
from ovid.readers.iso import ISOReader
from ovid.scan import _run_wizard_with_context, extract_volume_title_hint


def _make_iso_with_vol_ident(tmp_path, filename: str, vol_ident: str) -> str:
    """Master a minimal DVD ISO with a custom ISO 9660 volume_identifier."""
    vmg = make_vmg_ifo(vts_count=1, title_entries=1)
    vts = make_vts_ifo(
        pgcs=[(1, 30, 0, 10)],
        audio_streams=[(0, "en", 6)],
        subtitle_streams=["en"],
    )

    iso = pycdlib.PyCdlib()
    iso.new(interchange_level=3, udf="2.60", joliet=3, vol_ident=vol_ident)
    iso.add_directory("/VIDEO_TS", udf_path="/VIDEO_TS", joliet_path="/VIDEO_TS")
    iso.add_fp(
        io.BytesIO(vmg),
        len(vmg),
        "/VIDEO_TS/VIDEO_TS.IFO;1",
        udf_path="/VIDEO_TS/VIDEO_TS.IFO",
        joliet_path="/VIDEO_TS/VIDEO_TS.IFO",
    )
    iso.add_fp(
        io.BytesIO(vts),
        len(vts),
        "/VIDEO_TS/VTS_01_0.IFO;1",
        udf_path="/VIDEO_TS/VTS_01_0.IFO",
        joliet_path="/VIDEO_TS/VTS_01_0.IFO",
    )
    out = tmp_path / filename
    iso.write(str(out))
    iso.close()
    return str(out)


@pytest.mark.parametrize(
    ("raw_label", "expected"),
    [
        ("BRIGADOON", "Brigadoon"),
        ("PEANUTS_1960_COLLECTION_DISC_2", "Peanuts 1960 Collection"),
        ("STAR TREK TNG S3 D4", "Star Trek Tng"),
        ("I_HEART_MINNIE", "I Heart Minnie"),
        ("SEINFELD_S1_D1", "Seinfeld"),
        ("SHOW_S05D02", "Show"),
        ("TNG_SEASON_FIVE_DISC_4", "Tng"),
        ("THE_MATRIX_16X9_WS", "The Matrix"),
        ("BRIGADOON_SIDE_B_FULLSCREEN", "Brigadoon"),
        ("3D_MOVIE_2015", "3D Movie 2015"),
        ("Star Wars", "Star Wars"),
        ("300", "300"),
        ("1984", "1984"),
        ("DON'T_LOOK_UP", "Don't Look Up"),
    ],
)
def test_extract_volume_title_hint_valid(raw_label: str, expected: str) -> None:
    assert extract_volume_title_hint(raw_label) == expected


@pytest.mark.parametrize(
    "raw_label",
    [
        None,
        "",
        "DVD_VIDEO",
        "DVDVIDEO",
        "CDROM",
        "UNTITLED",
        "LOGICAL_VOLUME_ID",
        "DISC_1",
        "20040312",
        "DEADBEEF12",
        MagicMock(),
    ],
)
def test_extract_volume_title_hint_generic_or_invalid(raw_label) -> None:
    assert extract_volume_title_hint(raw_label) is None


def test_iso_reader_volume_label_custom(tmp_path) -> None:
    iso_path = _make_iso_with_vol_ident(tmp_path, "brigadoon.iso", "BRIGADOON")
    with ISOReader(iso_path) as reader:
        assert reader.volume_label() == "BRIGADOON"


def test_iso_reader_volume_label_default_empty(tmp_path) -> None:
    iso_path = make_test_iso(tmp_path)
    with ISOReader(iso_path) as reader:
        assert reader.volume_label() is None


def test_iso_reader_volume_label_generic_ignored(tmp_path) -> None:
    iso_path = _make_iso_with_vol_ident(tmp_path, "generic.iso", "DVD_VIDEO")
    with ISOReader(iso_path) as reader:
        assert reader.volume_label() is None


def test_drive_reader_delegates_volume_label(tmp_path) -> None:
    disc_dir = tmp_path / "BRIGADOON"
    video_ts = disc_dir / "VIDEO_TS"
    video_ts.mkdir(parents=True)
    (video_ts / "VIDEO_TS.IFO").write_bytes(make_vmg_ifo(vts_count=1, title_entries=1))
    (video_ts / "VTS_01_0.IFO").write_bytes(
        make_vts_ifo(pgcs=[(1, 30, 0, 10)], audio_streams=[(0, "en", 6)], subtitle_streams=["en"])
    )

    with DriveReader(str(disc_dir)) as reader:
        assert reader.volume_label() == "BRIGADOON"


def test_tmdb_search_flow_default_query_only_on_first_attempt(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")

    prompt_calls: list[dict] = []
    queries = iter(["Brigadoon", "Brigadoon 1954"])

    def fake_prompt(msg: str, **kwargs):
        if "Search TMDB" in msg:
            prompt_calls.append({"msg": msg, "kwargs": dict(kwargs)})
            return next(queries)
        if "Try another search" in msg:
            return "y"
        raise AssertionError(f"Unexpected Prompt.ask: {msg}")

    monkeypatch.setattr("rich.prompt.Prompt.ask", fake_prompt)
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *a, **kw: 1)

    search_fn = MagicMock(
        side_effect=[
            [],  # first attempt returns no results -> triggers retry
            [{"id": 123, "title": "Brigadoon", "year": "1954", "overview": "Musical", "media_type": "movie"}],
        ]
    )

    con = Console(file=StringIO(), force_terminal=False)
    res = _tmdb_search_flow(con, search_fn, default_query="Brigadoon")
    assert res is not None
    assert res["id"] == 123
    assert len(prompt_calls) == 2
    assert prompt_calls[0]["kwargs"].get("default") == "Brigadoon"
    assert "default" not in prompt_calls[1]["kwargs"]


def test_tmdb_search_flow_default_query_cleared_after_pick_zero(monkeypatch) -> None:
    monkeypatch.setenv("TMDB_ACCESS_TOKEN", "jwt_tok")

    prompt_calls: list[dict] = []
    queries = iter(["Brigadoon", "Brigadoon 1954"])
    picks = iter([0, 1])

    def fake_prompt(msg: str, **kwargs):
        if "Search TMDB" in msg:
            prompt_calls.append({"msg": msg, "kwargs": dict(kwargs)})
            return next(queries)
        raise AssertionError(f"Unexpected Prompt.ask: {msg}")

    monkeypatch.setattr("rich.prompt.Prompt.ask", fake_prompt)
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda *a, **kw: next(picks))

    search_fn = MagicMock(
        return_value=[
            {"id": 123, "title": "Brigadoon", "year": "1954", "overview": "Musical", "media_type": "movie"}
        ]
    )

    con = Console(file=StringIO(), force_terminal=False)
    res = _tmdb_search_flow(con, search_fn, default_query="Brigadoon")
    assert res is not None
    assert res["id"] == 123
    assert len(prompt_calls) == 2
    assert prompt_calls[0]["kwargs"].get("default") == "Brigadoon"
    assert "default" not in prompt_calls[1]["kwargs"]


def _make_dvd_disc_mock(volume_label: str | None) -> MagicMock:
    disc = MagicMock()
    disc.fingerprint = "fp-dvd-hint-test"
    disc.vts_count = 1
    disc.title_count = 1
    disc.has_audio_ts = False
    disc.volume_label = volume_label
    disc.titles = [MagicMock(duration_seconds=5400, is_main_feature=True, aspect_ratio="16:9")]
    disc.vts_list = [MagicMock(vts_number=1, aspect_ratio="16:9")]
    disc.video_ts_info = MagicMock(side_count=1)
    disc.to_submit_payload.return_value = {"fingerprint": disc.fingerprint, "titles": []}
    return disc


def test_wizard_dvd_volume_label_prefills_search_and_manual_fallback(monkeypatch) -> None:
    disc = _make_dvd_disc_mock("BRIGADOON")
    mock_client = MagicMock()
    mock_client.search_sets.return_value = {"results": []}
    mock_client.submit.return_value = {"status": "created"}

    seen_flow_defaults: list[str | None] = []

    def fake_search_flow(con, fn, *, default_query=None):
        seen_flow_defaults.append(default_query)
        return None  # trigger manual fallback

    monkeypatch.setattr("ovid.cli._tmdb_search_flow", fake_search_flow)

    seen_movie_title_default: list[str | None] = []

    def fake_prompt(msg: str, **kwargs):
        if "Movie title" in msg:
            seen_movie_title_default.append(kwargs.get("default"))
            return kwargs.get("default") or "Fallback"
        if "Release year" in msg:
            return "1954"
        if "Content type" in msg:
            return "movie"
        if "Edition name" in msg:
            return "Standard"
        if "Release notes" in msg:
            return ""
        if "Action" in msg or "Confirm" in msg:
            return "y"
        return kwargs.get("default", "")

    monkeypatch.setattr("rich.prompt.Prompt.ask", fake_prompt)
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda msg, **kw: kw.get("default", 1))
    monkeypatch.setattr("click.confirm", lambda *a, **kw: kw.get("default", False))

    buf = StringIO()
    con = Console(file=buf, force_terminal=False)
    _run_wizard_with_context(disc, mock_client, console=con)

    output = buf.getvalue()
    assert "Volume: BRIGADOON" in output
    assert seen_flow_defaults == ["Brigadoon"]
    assert seen_movie_title_default == ["Brigadoon"]


def test_wizard_generic_volume_label_does_not_pass_default_query(monkeypatch) -> None:
    disc = _make_dvd_disc_mock("DVD_VIDEO")
    mock_client = MagicMock()
    mock_client.search_sets.return_value = {"results": []}
    mock_client.submit.return_value = {"status": "created"}

    seen_flow_defaults: list[object] = []

    def fake_search_flow(con, fn, **kwargs):
        seen_flow_defaults.append(kwargs.get("default_query"))
        return {"id": 100, "title": "Some Movie", "year": "2000", "media_type": "movie"}

    monkeypatch.setattr("ovid.cli._tmdb_search_flow", fake_search_flow)
    monkeypatch.setattr("ovid.tmdb.get_movie", lambda tid: {"imdb_id": "tt0000100"})
    monkeypatch.setattr("rich.prompt.Prompt.ask", lambda msg, **kw: kw.get("default", ""))
    monkeypatch.setattr("rich.prompt.IntPrompt.ask", lambda msg, **kw: kw.get("default", 1))
    monkeypatch.setattr("click.confirm", lambda *a, **kw: kw.get("default", False))

    buf = StringIO()
    con = Console(file=buf, force_terminal=False)
    _run_wizard_with_context(disc, mock_client, console=con)

    assert seen_flow_defaults == [None]
