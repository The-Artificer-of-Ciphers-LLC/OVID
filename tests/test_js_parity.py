"""Cross-language bit-for-bit fingerprint parity tests: Python ovid-client vs js-client.

Verifies that ``js-client/dist/index.js`` (``@oviddb/client``) produces
bit-for-bit identical fingerprints, canonical strings, format classifications,
and disc metadata as Python ``ovid-client`` across synthetic DVD, Blu-ray,
and UHD discs constructed with ``ovid-client/tests/conftest.py`` and
``ovid-client/tests/conftest_bd.py``.

Skip behavior:
    Skips cleanly ONLY when ``OVID_SKIP_JS_PARITY=1``. Otherwise asserts that
    ``js-client/dist/index.js`` exists so CI never silently skips parity.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ovid.bd_disc import BDDisc
from ovid.disc import Disc

REPO_ROOT = Path(__file__).resolve().parent.parent
JS_DIST = REPO_ROOT / "js-client" / "dist" / "index.js"

pytestmark = pytest.mark.skipif(
    os.environ.get("OVID_SKIP_JS_PARITY") == "1",
    reason="OVID_SKIP_JS_PARITY=1",
)


# ---------------------------------------------------------------------------
# Import binary fixture builders from ovid-client/tests without conftest clash
# ---------------------------------------------------------------------------


def _load_module(name: str, rel_path: str) -> Any:
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec is not None and spec.loader is not None, f"Cannot load {path}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_dvd_conftest = _load_module("ovid_client_dvd_conftest", "ovid-client/tests/conftest.py")
_bd_conftest = _load_module("ovid_client_bd_conftest", "ovid-client/tests/conftest_bd.py")

make_vmg_ifo = _dvd_conftest.make_vmg_ifo
make_vts_ifo = _dvd_conftest.make_vts_ifo
make_mpls_file = _bd_conftest.make_mpls_file


# ---------------------------------------------------------------------------
# Filesystem & Node.js helpers
# ---------------------------------------------------------------------------


def _write_video_ts(
    root: Path,
    vmg_bytes: bytes,
    vts_files: dict[str, bytes],
    *,
    with_audio_ts: bool = False,
) -> Path:
    video_ts = root / "VIDEO_TS"
    video_ts.mkdir(parents=True, exist_ok=True)
    (video_ts / "VIDEO_TS.IFO").write_bytes(vmg_bytes)
    for name, data in vts_files.items():
        (video_ts / name).write_bytes(data)

    if with_audio_ts:
        audio_ts = root / "AUDIO_TS"
        audio_ts.mkdir(parents=True, exist_ok=True)
        (audio_ts / "AUDIO_TS.IFO").write_bytes(b"DVDAUDIO-AMG" + b"\x00" * 116)

    return root


def _write_bdmv(
    root: Path,
    mpls_files: dict[str, bytes],
    *,
    unit_key_bytes: bytes | None = None,
) -> Path:
    playlist_dir = root / "BDMV" / "PLAYLIST"
    playlist_dir.mkdir(parents=True, exist_ok=True)
    for name, data in mpls_files.items():
        (playlist_dir / name).write_bytes(data)

    if unit_key_bytes is not None:
        aacs_dir = root / "AACS"
        aacs_dir.mkdir(parents=True, exist_ok=True)
        (aacs_dir / "Unit_Key_RO.inf").write_bytes(unit_key_bytes)

    return root


def _run_js_fingerprint(disc_path: Path) -> dict[str, Any]:
    assert JS_DIST.exists(), (
        f"JS SDK build artifact not found at {JS_DIST}. "
        "Run `cd js-client && npm run build` or set OVID_SKIP_JS_PARITY=1."
    )

    script = (
        "const { fingerprintDisc } = await import(process.env.OVID_JS_DIST_URI);\n"
        "const result = await fingerprintDisc(process.env.OVID_DISC_PATH);\n"
        "process.stdout.write(JSON.stringify(result));\n"
    )
    env = os.environ.copy()
    env["OVID_JS_DIST_URI"] = JS_DIST.as_uri()
    env["OVID_DISC_PATH"] = str(disc_path)

    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _assert_dvd_parity(disc_path: Path) -> None:
    py_disc = Disc.from_path(str(disc_path))
    js = _run_js_fingerprint(disc_path)

    assert js["format"] == "DVD"
    assert js["fingerprint"] == py_disc.fingerprint
    assert js["canonicalString"] == py_disc.canonical_string
    assert js["discSide"] == py_disc.disc_side
    assert js["aspectRatio"] == py_disc.aspect_ratio
    assert js["isHybridDvdAudio"] == py_disc.has_audio_ts


def _assert_bd_parity(disc_path: Path) -> None:
    py_disc = BDDisc.from_path(str(disc_path))
    js = _run_js_fingerprint(disc_path)

    expected_format = "UHD" if py_disc.format_type == "uhd" else "BD"
    aacs_ids = [
        ident.fingerprint
        for ident in ([py_disc.identity.primary] + py_disc.identity.aliases)
        if ident.fingerprint_version in ("bd1-aacs", "uhd1-aacs")
    ]
    expected_aacs = aacs_ids[0] if aacs_ids else None

    assert js["format"] == expected_format
    assert js["fingerprint"] == py_disc.fingerprint
    assert js["canonicalString"] == py_disc.canonical_string
    assert js["aacsFingerprint"] == expected_aacs


# ---------------------------------------------------------------------------
# DVD (OVID-DVD-1) parity tests
# ---------------------------------------------------------------------------


def test_dvd_single_vts_parity(tmp_path: Path) -> None:
    vmg = make_vmg_ifo(vts_count=1, title_entries=1)
    vts1 = make_vts_ifo(
        pgcs=[(1, 30, 0, 12)],
        audio_streams=[(0, "en", 6), (6, "ja", 6)],
        subtitle_streams=["en", "fr"],
    )
    disc_dir = _write_video_ts(tmp_path, vmg, {"VTS_01_0.IFO": vts1})
    _assert_dvd_parity(disc_dir)


def test_dvd_multi_vts_parity(tmp_path: Path) -> None:
    vmg = make_vmg_ifo(vts_count=3, title_entries=5)
    vts1 = make_vts_ifo(
        pgcs=[(2, 16, 42, 39)],
        audio_streams=[(0, "en", 6), (2, "fr", 2), (4, "de", 2)],
        subtitle_streams=["en", "fr", "es"],
        video_attr=0x4F00,
    )
    vts2 = make_vts_ifo(
        pgcs=[(0, 5, 10, 2), (0, 12, 0, 4)],
        audio_streams=[(3, "en", 2)],
        subtitle_streams=["en"],
        video_attr=0x4300,
    )
    vts3 = make_vts_ifo(
        pgcs=[(0, 2, 30, 1), (0, 1, 45, 1)],
        audio_streams=[(6, "ja", 6)],
        subtitle_streams=[],
        video_attr=0x4300,
    )
    disc_dir = _write_video_ts(
        tmp_path,
        vmg,
        {
            "VTS_01_0.IFO": vts1,
            "VTS_02_0.IFO": vts2,
            "VTS_03_0.IFO": vts3,
        },
    )
    _assert_dvd_parity(disc_dir)


def test_dvd_empty_pgc_parity(tmp_path: Path) -> None:
    vmg = make_vmg_ifo(vts_count=2, title_entries=1)
    vts1 = make_vts_ifo(
        pgcs=[],
        audio_streams=[(0, "en", 2)],
        subtitle_streams=[],
    )
    vts2 = make_vts_ifo(
        pgcs=[(1, 0, 0, 8)],
        audio_streams=[(0, "en", 6)],
        subtitle_streams=["en"],
    )
    disc_dir = _write_video_ts(
        tmp_path,
        vmg,
        {"VTS_01_0.IFO": vts1, "VTS_02_0.IFO": vts2},
    )
    _assert_dvd_parity(disc_dir)


def test_dvd_invalid_bcd_parity(tmp_path: Path) -> None:
    vmg = make_vmg_ifo(vts_count=1, title_entries=1)
    vts_buf = bytearray(
        make_vts_ifo(
            pgcs=[(1, 23, 45, 5)],
            audio_streams=[(0, "en", 2)],
            subtitle_streams=["en"],
        )
    )
    # PGCI at sector 2 (4096); 1 search pointer (8 bytes) + header (8 bytes) -> PGC at 4112.
    # Playback time BCD is at PGC+0x04..PGC+0x08. Inject invalid BCD nibbles (> 9).
    pgc_abs = 2 * 2048 + 16
    vts_buf[pgc_abs + 0x04 : pgc_abs + 0x08] = bytes([0xFA, 0x1F, 0xAB, 0xC0])

    disc_dir = _write_video_ts(tmp_path, vmg, {"VTS_01_0.IFO": bytes(vts_buf)})
    _assert_dvd_parity(disc_dir)


@pytest.mark.parametrize(
    ("disc_side", "video_attr"),
    [
        (1, 0x4300),  # Side A, 4:3
        (2, 0x4F00),  # Side B, 16:9
        (1, 0x4F00),  # Side A, 16:9
        (2, 0x4300),  # Side B, 4:3
        (0, 0x4300),  # Unspecified side, 4:3
        (1, 0x0000),  # Side A, unspecified aspect ratio
    ],
)
def test_dvd_double_sided_and_aspect_ratio_parity(
    tmp_path: Path, disc_side: int, video_attr: int
) -> None:
    vmg = make_vmg_ifo(vts_count=1, title_entries=1, disc_side=disc_side)
    vts1 = make_vts_ifo(
        pgcs=[(1, 45, 0, 16)],
        audio_streams=[(0, "en", 6)],
        subtitle_streams=["en"],
        video_attr=video_attr,
    )
    disc_dir = _write_video_ts(tmp_path, vmg, {"VTS_01_0.IFO": vts1})
    _assert_dvd_parity(disc_dir)


def test_dvd_hybrid_dvd_audio_parity(tmp_path: Path) -> None:
    vmg = make_vmg_ifo(vts_count=1, title_entries=1)
    vts1 = make_vts_ifo(
        pgcs=[(0, 52, 15, 10)],
        audio_streams=[(4, "en", 2)],
        subtitle_streams=[],
    )
    disc_dir = _write_video_ts(
        tmp_path,
        vmg,
        {"VTS_01_0.IFO": vts1},
        with_audio_ts=True,
    )
    _assert_dvd_parity(disc_dir)


# ---------------------------------------------------------------------------
# Blu-ray / UHD (OVID-BD-2 + AACS Tier 1) parity tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("version", ["0200", "0300"])
def test_bd_and_uhd_standard_parity(tmp_path: Path, version: str) -> None:
    mpls = make_mpls_file(
        version=version,
        play_items=[
            {
                "clip_id": "00001",
                "in_time": 0.0,
                "out_time": 5400.0,
                "audio_streams": [(0x81, "eng", 6)],
                "subtitle_streams": [(0x90, "eng")],
            }
        ],
        chapter_marks=[
            {"mark_type": 1, "play_item_ref": 0, "timestamp": i * 300.0}
            for i in range(18)
        ],
    )
    disc_dir = _write_bdmv(tmp_path, {"00001.mpls": mpls})
    _assert_bd_parity(disc_dir)


def test_bd_short_menu_filtering_parity(tmp_path: Path) -> None:
    menu_5s = make_mpls_file(
        version="0200",
        play_items=[{"clip_id": "00010", "in_time": 0.0, "out_time": 5.0}],
    )
    menu_59s = make_mpls_file(
        version="0200",
        play_items=[{"clip_id": "00011", "in_time": 0.0, "out_time": 59.5}],
    )
    feature = make_mpls_file(
        version="0200",
        play_items=[
            {
                "clip_id": "00001",
                "in_time": 0.0,
                "out_time": 3600.0,
                "audio_streams": [(0x81, "eng", 6)],
                "subtitle_streams": [(0x90, "eng")],
            }
        ],
        chapter_marks=[{"mark_type": 1, "play_item_ref": 0, "timestamp": 0.0}],
    )
    disc_dir = _write_bdmv(
        tmp_path,
        {
            "00010.mpls": menu_5s,
            "00011.mpls": menu_59s,
            "00001.mpls": feature,
        },
    )
    _assert_bd_parity(disc_dir)


def test_bd_loop_padded_decoys_parity(tmp_path: Path) -> None:
    # 3 repeats of clip "00098" -> exceeds MAX_CLIP_REPEATS (2), must be filtered out
    loop_decoy = make_mpls_file(
        version="0200",
        play_items=[
            {"clip_id": "00098", "in_time": 0.0, "out_time": 30.0},
            {"clip_id": "00098", "in_time": 30.0, "out_time": 60.0},
            {"clip_id": "00098", "in_time": 60.0, "out_time": 90.0},
        ],
    )
    # 2 repeats of clip "00002" -> <= MAX_CLIP_REPEATS (2), must survive
    two_part = make_mpls_file(
        version="0200",
        play_items=[
            {"clip_id": "00002", "in_time": 0.0, "out_time": 1800.0},
            {"clip_id": "00002", "in_time": 1800.0, "out_time": 3600.0},
        ],
    )
    disc_dir = _write_bdmv(
        tmp_path,
        {"00099.mpls": loop_decoy, "00002.mpls": two_part},
    )
    _assert_bd_parity(disc_dir)


def test_bd_duplicate_clip_sequence_decoys_parity(tmp_path: Path) -> None:
    main_mpls = make_mpls_file(
        version="0200",
        play_items=[
            {
                "clip_id": "00001",
                "in_time": 0.0,
                "out_time": 7200.0,
                "audio_streams": [(0x81, "eng", 6), (0x86, "jpn", 8)],
                "subtitle_streams": [(0x90, "eng"), (0x90, "spa")],
            }
        ],
        chapter_marks=[
            {"mark_type": 1, "play_item_ref": 0, "timestamp": i * 360.0}
            for i in range(20)
        ],
    )
    # Identical clip sequence under renumbered filename + loop decoy + short menus
    loop_decoy = make_mpls_file(
        version="0200",
        play_items=[
            {"clip_id": "00098", "in_time": 0.0, "out_time": 30.0},
            {"clip_id": "00098", "in_time": 30.0, "out_time": 60.0},
            {"clip_id": "00098", "in_time": 60.0, "out_time": 90.0},
        ],
    )
    short_menu = make_mpls_file(
        version="0200",
        play_items=[{"clip_id": "00110", "in_time": 0.0, "out_time": 25.0}],
    )
    disc_dir = _write_bdmv(
        tmp_path,
        {
            "00001.mpls": main_mpls,
            "00050.mpls": main_mpls,
            "00099.mpls": loop_decoy,
            "00010.mpls": short_menu,
        },
    )
    _assert_bd_parity(disc_dir)


def test_bd_tie_break_ordering_parity(tmp_path: Path) -> None:
    # Equal duration (1800s), reverse filename vs clip_sequence order
    pl_clip_b = make_mpls_file(
        version="0200",
        play_items=[
            {
                "clip_id": "00020",
                "in_time": 0.0,
                "out_time": 1800.0,
                "audio_streams": [(0x81, "eng", 6)],
            }
        ],
        chapter_marks=[{"mark_type": 1, "play_item_ref": 0, "timestamp": 0.0}],
    )
    pl_clip_a = make_mpls_file(
        version="0200",
        play_items=[
            {
                "clip_id": "00010",
                "in_time": 0.0,
                "out_time": 1800.0,
                "audio_streams": [(0x86, "jpn", 8)],
            }
        ],
        chapter_marks=[
            {"mark_type": 1, "play_item_ref": 0, "timestamp": 0.0},
            {"mark_type": 1, "play_item_ref": 0, "timestamp": 900.0},
        ],
    )
    disc_dir = _write_bdmv(
        tmp_path,
        {
            "00001.mpls": pl_clip_b,
            "00002.mpls": pl_clip_a,
        },
    )
    _assert_bd_parity(disc_dir)


def test_bd_multi_language_streams_parity(tmp_path: Path) -> None:
    mpls = make_mpls_file(
        version="0200",
        play_items=[
            {
                "clip_id": "00001",
                "in_time": 0.0,
                "out_time": 4200.0,
                "audio_streams": [
                    (0x80, "eng", 2),   # LPCM
                    (0x81, "fra", 6),   # AC3
                    (0x82, "deu", 6),   # DTS
                    (0x83, "jpn", 8),   # TrueHD
                    (0x86, "spa", 8),   # DTS-HD MA
                ],
                "subtitle_streams": [
                    (0x90, "eng"),
                    (0x90, "jpn"),
                    (0x90, ""),         # empty language code (count disambiguation)
                    (0x92, "spa"),
                ],
            }
        ],
        chapter_marks=[
            {"mark_type": 1, "play_item_ref": 0, "timestamp": 0.0},
            {"mark_type": 2, "play_item_ref": 0, "timestamp": 600.0},  # non-chapter mark
        ],
    )
    disc_dir = _write_bdmv(tmp_path, {"00001.mpls": mpls})
    _assert_bd_parity(disc_dir)


@pytest.mark.parametrize("version", ["0200", "0300"])
def test_bd_and_uhd_aacs_tier1_parity(tmp_path: Path, version: str) -> None:
    unit_key = b"AACS_UNIT_KEY_RO_TEST_PAYLOAD_" + version.encode("ascii")

    # 1. Standard disc with Tier 2 primary + Tier 1 AACS alias
    with_tier2 = tmp_path / f"tier2_{version}"
    _write_bdmv(
        with_tier2,
        {
            "00001.mpls": make_mpls_file(
                version=version,
                play_items=[
                    {
                        "clip_id": "00001",
                        "in_time": 0.0,
                        "out_time": 3600.0,
                        "audio_streams": [(0x81, "eng", 6)],
                    }
                ],
            )
        },
        unit_key_bytes=unit_key,
    )
    _assert_bd_parity(with_tier2)

    # 2. Degenerate disc (all playlists < 60s) falling back to Tier 1 AACS primary
    degenerate = tmp_path / f"tier1_only_{version}"
    _write_bdmv(
        degenerate,
        {
            "00001.mpls": make_mpls_file(
                version=version,
                play_items=[
                    {"clip_id": "00001", "in_time": 0.0, "out_time": 10.0}
                ],
            )
        },
        unit_key_bytes=unit_key,
    )
    _assert_bd_parity(degenerate)
