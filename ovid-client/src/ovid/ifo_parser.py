"""Pure-Python IFO binary parser for DVD VIDEO_TS.IFO (VMG) and VTS_XX_0.IFO files.

Extracts the structural metadata needed for OVID-DVD-1 fingerprinting:
VTS count, title count, PGC durations, chapter counts, audio/subtitle streams.

Reference: DVD-Video specification (ECMA-267 / ISO 9660 + UDF bridge).
IFO files use big-endian byte order throughout.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

SECTOR_SIZE = 2048

AUDIO_CODEC_MAP = {
    0: "AC3",
    2: "MPEG-1",
    3: "MPEG-2",
    4: "LPCM",
    6: "DTS",
}


@dataclass(frozen=True)
class AudioStream:
    """A single audio stream from VTS attributes."""
    codec: str
    language: str
    channels: int


@dataclass(frozen=True)
class SubtitleStream:
    """A single subtitle stream from VTS attributes."""
    language: str


@dataclass(frozen=True)
class PGCInfo:
    """A single Program Chain: playback duration and chapter count."""
    duration_seconds: int
    chapter_count: int
    chapter_start_times: list[float] = field(default_factory=list)


@dataclass(frozen=True)
class VTSInfo:
    """Parsed content of a VTS_XX_0.IFO file."""
    pgc_list: list[PGCInfo] = field(default_factory=list)
    audio_streams: list[AudioStream] = field(default_factory=list)
    subtitle_streams: list[SubtitleStream] = field(default_factory=list)
    aspect_ratio: str | None = None


@dataclass(frozen=True)
class VMGInfo:
    """Parsed content of VIDEO_TS.IFO (Video Manager)."""
    vts_count: int
    title_count: int
    disc_side: int | None = None


# ---------------------------------------------------------------------------
# BCD time decoding
# ---------------------------------------------------------------------------

def _decode_bcd_byte(b: int) -> int:
    """Decode a single BCD-encoded byte.  Invalid nibbles (>9) are clamped to 0
    to avoid crashes on malformed data."""
    hi = (b >> 4) & 0x0F
    lo = b & 0x0F
    # Defensive: clamp invalid BCD nibbles rather than crashing.
    if hi > 9:
        hi = 0
    if lo > 9:
        lo = 0
    return hi * 10 + lo


def decode_bcd_time(b: bytes) -> int:
    """Decode a 4-byte BCD-encoded PGC playback time to total seconds.

    Layout (bytes 0-3):
        byte 0: hours   (BCD)
        byte 1: minutes (BCD)
        byte 2: seconds (BCD)
        byte 3: frames  (BCD low 6 bits) + frame-rate flag (high 2 bits)
                frame-rate flag: 01 = 25 fps, 11 = 29.97 fps (ignored for whole-second rounding)

    Returns total whole seconds (frames are dropped per spec §2.1).
    """
    if len(b) < 4:
        raise ValueError(f"BCD time requires 4 bytes, got {len(b)}")

    hours = _decode_bcd_byte(b[0])
    minutes = _decode_bcd_byte(b[1])
    seconds = _decode_bcd_byte(b[2])
    # byte 3: frames — ignored per spec (round to whole seconds)
    return hours * 3600 + minutes * 60 + seconds


# ---------------------------------------------------------------------------
# VMG parser  (VIDEO_TS.IFO)
# ---------------------------------------------------------------------------

_VMG_ID = b"DVDVIDEO-VMG"
_VTS_ID = b"DVDVIDEO-VTS"


def parse_vmg(data: bytes) -> VMGInfo:
    """Parse a VIDEO_TS.IFO (VMG) binary blob.

    Extracts:
      - Disc side (offset 0x002A, 1 byte: 1 = Side A, 2 = Side B, else None)
      - VTS count (offset 0x3E, 2 bytes BE)
      - Title count from TT_SRPT table (sector offset at 0x00C4)

    Raises ValueError on truncated or misidentified data.
    """
    if len(data) < 0x100:
        raise ValueError(
            f"VMG data too short ({len(data)} bytes); minimum ~256 bytes required"
        )

    identifier = data[0:12]
    if identifier != _VMG_ID:
        raise ValueError(
            f"Invalid VMG identifier: expected {_VMG_ID!r}, got {identifier!r}"
        )

    raw_side = data[0x002A]
    disc_side = raw_side if raw_side in (1, 2) else None
    vts_count = struct.unpack_from(">H", data, 0x3E)[0]

    # TT_SRPT sector offset lives at 0x00C4 (4 bytes BE).
    tt_srpt_sector = struct.unpack_from(">I", data, 0x00C4)[0]
    tt_srpt_offset = tt_srpt_sector * SECTOR_SIZE

    # The TT_SRPT header: first 2 bytes = number of title entries.
    if tt_srpt_offset + 2 > len(data):
        # Can't read TT_SRPT — return 0 titles as best-effort.
        return VMGInfo(vts_count=vts_count, title_count=0, disc_side=disc_side)

    title_count = struct.unpack_from(">H", data, tt_srpt_offset)[0]
    return VMGInfo(vts_count=vts_count, title_count=title_count, disc_side=disc_side)


# ---------------------------------------------------------------------------
# VTS parser  (VTS_XX_0.IFO)
# ---------------------------------------------------------------------------

def _parse_audio_streams(data: bytes) -> list[AudioStream]:
    """Parse VTS_VOB audio stream attributes from VTSI_MAT.

    DVD-Video spec (ECMA-267 / libdvdread vtsi_mat_t):
        0x0200 (2 bytes): VTS_V_ATR (video attributes — NOT audio count)
        0x0202 (2 bytes): VTS_AST_NBR (number of audio streams, max 8)
        0x0204 (8 bytes each): audio stream attribute descriptors
            byte 0 high 3 bits: coding mode
            byte 1 low 3 bits: channels - 1
            bytes 2-3: language code (ISO 639-1, 2 ASCII chars)
    """
    if len(data) < 0x0204:
        return []

    stream_count = min(struct.unpack_from(">H", data, 0x0202)[0], 8)
    if stream_count == 0:
        return []

    streams: list[AudioStream] = []
    base = 0x0204

    for i in range(stream_count):
        offset = base + i * 8
        if offset + 8 > len(data):
            break

        coding_byte = data[offset]
        coding_mode = (coding_byte >> 5) & 0x07
        codec = AUDIO_CODEC_MAP.get(coding_mode, f"unknown({coding_mode})")

        # Language code: 2 bytes at stream_offset + 2
        lang_hi = data[offset + 2]
        lang_lo = data[offset + 3]
        if 0x20 < lang_hi < 0x7F and 0x20 < lang_lo < 0x7F:
            language = chr(lang_hi) + chr(lang_lo)
        else:
            language = ""

        # Channels: low 3 bits of byte 1 = channels - 1
        channels = (data[offset + 1] & 0x07) + 1

        streams.append(AudioStream(codec=codec, language=language, channels=channels))

    return streams


def _parse_subtitle_streams(data: bytes) -> list[SubtitleStream]:
    """Parse VTS_VOB subpicture (subtitle) stream attributes from VTSI_MAT.

    DVD-Video spec (ECMA-267 / libdvdread vtsi_mat_t):
        0x0254 (2 bytes): VTS_SPST_NBR (number of subpicture streams, max 32)
        0x0256 (6 bytes each): subpicture stream attribute descriptors
            bytes 2-3: language code (ISO 639-1, 2 ASCII chars)
    """
    if len(data) < 0x0256:
        return []

    stream_count = min(struct.unpack_from(">H", data, 0x0254)[0], 32)
    if stream_count == 0:
        return []

    streams: list[SubtitleStream] = []
    base = 0x0256

    for i in range(stream_count):
        offset = base + i * 6
        if offset + 6 > len(data):
            break

        lang_hi = data[offset + 2]
        lang_lo = data[offset + 3]
        if 0x20 < lang_hi < 0x7F and 0x20 < lang_lo < 0x7F:
            language = chr(lang_hi) + chr(lang_lo)
        else:
            language = ""

        streams.append(SubtitleStream(language=language))

    return streams


def _parse_pgci(data: bytes, pgci_offset: int) -> list[PGCInfo]:
    """Parse the VTS_PGCI (Program Chain Information) table.

    The PGCI table header (at pgci_offset):
        2 bytes: number of PGCs (BE)
        2 bytes: reserved
        4 bytes: end offset relative to pgci_offset (unused here)

    Then for each PGC, an 8-byte search-pointer entry:
        1 byte:  PGC category
        3 bytes: reserved/padding
        4 bytes: byte offset of PGC block relative to pgci_offset (BE)

    Each PGC block:
        offset +0x00: 2 bytes — reserved
        offset +0x02: 1 byte  — nr_of_programs (= chapter count)
        offset +0x03: 1 byte  — nr_of_cells
        offset +0x04: 4 bytes — playback time (BCD)
    """
    if pgci_offset + 8 > len(data):
        return []

    pgc_count = struct.unpack_from(">H", data, pgci_offset)[0]
    if pgc_count == 0:
        return []

    pgcs: list[PGCInfo] = []
    search_ptr_base = pgci_offset + 8  # after header (2+2+4 bytes)

    for i in range(pgc_count):
        entry_offset = search_ptr_base + i * 8
        if entry_offset + 8 > len(data):
            break

        # PGC block offset relative to pgci_offset
        pgc_rel_offset = struct.unpack_from(">I", data, entry_offset + 4)[0]
        pgc_abs_offset = pgci_offset + pgc_rel_offset

        if pgc_abs_offset + 8 > len(data):
            break

        # nr_of_programs at PGC+0x02, nr_of_cells at PGC+0x03
        nr_of_programs = data[pgc_abs_offset + 0x02]
        # chapter_count from the task plan says "cell count" but spec §2.1 says
        # "number of chapters (cell count)".  The nr_of_programs is the chapter count
        # in DVD parlance (programs = chapters), while nr_of_cells is the cell count.
        # The spec says "number of chapters (cell count)" — use nr_of_programs as chapter count.
        chapter_count = nr_of_programs

        # Playback time: 4 bytes BCD at PGC+0x04
        time_bytes = data[pgc_abs_offset + 0x04: pgc_abs_offset + 0x08]
        duration = decode_bcd_time(time_bytes)

        # Extract chapter start times from program map + cell playback info.
        # Program map offset at PGC+0xE6 (2 bytes BE, relative to PGC start).
        # Cell playback info offset at PGC+0xE8 (2 bytes BE, relative to PGC start).
        chapter_start_times: list[float] = []
        try:
            if pgc_abs_offset + 0xEA <= len(data) and nr_of_programs > 0:
                pgm_map_rel = struct.unpack_from(">H", data, pgc_abs_offset + 0xE6)[0]
                cell_pb_rel = struct.unpack_from(">H", data, pgc_abs_offset + 0xE8)[0]

                pgm_map_abs = pgc_abs_offset + pgm_map_rel
                cell_pb_abs = pgc_abs_offset + cell_pb_rel

                for p in range(nr_of_programs):
                    if pgm_map_abs + p + 1 > len(data):
                        break
                    # Program map entry: 1-based cell index (1 byte each)
                    cell_index = data[pgm_map_abs + p]
                    # Cell playback info: 24 bytes per cell, BCD time at bytes 0-3
                    cell_entry_abs = cell_pb_abs + (cell_index - 1) * 24
                    if cell_index < 1 or cell_entry_abs < 0 or cell_entry_abs + 4 > len(data):
                        break
                    cell_time_bytes = data[cell_entry_abs: cell_entry_abs + 4]
                    chapter_start_times.append(float(decode_bcd_time(cell_time_bytes)))
        except (struct.error, IndexError, ValueError):
            chapter_start_times = []

        pgcs.append(PGCInfo(
            duration_seconds=duration,
            chapter_count=chapter_count,
            chapter_start_times=chapter_start_times,
        ))

    return pgcs


def _parse_video_aspect_ratio(data: bytes) -> str | None:
    """Parse VTS display aspect ratio from VTS_V_ATR at 0x0200 (2 bytes BE).

    Bits 3-2 of byte 0x0200 encode display_aspect_ratio:
        0 (0b00) -> "4:3"
        3 (0b11) -> "16:9"
        1, 2     -> reserved (None)

    Returns None when the header is truncated or VTS_V_ATR is all-zero
    (unpopulated synthetic header).
    """
    if len(data) < 0x0202:
        return None
    if struct.unpack_from(">H", data, 0x0200)[0] == 0:
        return None
    dar = (data[0x0200] >> 2) & 0x03
    if dar == 0:
        return "4:3"
    if dar == 3:
        return "16:9"
    return None


def main_feature_aspect_ratio(vts_list: list[VTSInfo]) -> str | None:
    """Return the aspect ratio of the VTS containing the longest PGC.

    Falls back to the first VTS with a known aspect ratio when PGCs are empty.
    Ties break toward the lower-numbered VTS.
    """
    best_ratio: str | None = None
    best_dur = -1
    for vts in vts_list:
        if vts.aspect_ratio is None:
            continue
        vts_max = max((p.duration_seconds for p in vts.pgc_list), default=0)
        if vts_max > best_dur:
            best_dur = vts_max
            best_ratio = vts.aspect_ratio
    return best_ratio


def parse_vts(data: bytes) -> VTSInfo:
    """Parse a VTS_XX_0.IFO binary blob.

    Extracts video aspect ratio, audio attributes, subtitle attributes, and PGC info.

    Raises ValueError on truncated or misidentified data.
    """
    if len(data) < 0x100:
        raise ValueError(
            f"VTS data too short ({len(data)} bytes); minimum ~256 bytes required"
        )

    identifier = data[0:12]
    if identifier != _VTS_ID:
        raise ValueError(
            f"Invalid VTS identifier: expected {_VTS_ID!r}, got {identifier!r}"
        )

    aspect_ratio = _parse_video_aspect_ratio(data)
    audio_streams = _parse_audio_streams(data)
    subtitle_streams = _parse_subtitle_streams(data)

    # VTS_PGCI sector offset at 0x00CC (4 bytes BE)
    pgci_sector = struct.unpack_from(">I", data, 0x00CC)[0]
    pgci_offset = pgci_sector * SECTOR_SIZE

    pgc_list = _parse_pgci(data, pgci_offset)

    return VTSInfo(
        pgc_list=pgc_list,
        audio_streams=audio_streams,
        subtitle_streams=subtitle_streams,
        aspect_ratio=aspect_ratio,
    )
