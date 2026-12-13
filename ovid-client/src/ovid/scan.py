"""Scan, wizard, and batch orchestration for `ovid scan` and `ovid submit` (Phase 5)."""

from __future__ import annotations

import copy
import os
import platform
import re
import statistics
from dataclasses import dataclass, field, replace
from typing import Any, Callable

import click

from ovid.client import OVIDClient
from ovid.config import DEFAULT_WEB_URL
from ovid.disc_identity import DiscIdentitySet
from ovid.disc_structure import NormalizedDiscStructure, normalize_disc_structure
from ovid.errors import (
    EXIT_BATCH_HAD_FAILURES,
    EXIT_OK,
    DataDiscError,
    ScanError,
    UnparseableBDError,
    UnreadableDiscError,
    error_envelope,
)
from ovid.mount import (
    MountHandle,
    eject_device,
    is_block_device,
    mount_device,
    select_drive,
    unmount_and_eject,
)
from ovid.submission import ContributorMetadata, build_submit_payload, format_episode_code
from ovid.tmdb import SeriesLayoutPrefs


@dataclass
class ScanOutcome:
    status: str  # "known" | "miss_submitted" | "dry_run" | "pending_login"
    fingerprint: str
    format: str
    disc: dict[str, Any] | None = None
    payload: dict[str, Any] | None = None
    submitted: dict[str, Any] | None = None
    url: str | None = None
    set_outcomes: list[ScanOutcome] | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "ok": True,
            "status": self.status,
            "fingerprint": self.fingerprint,
            "format": self.format,
        }
        if self.url:
            out["url"] = self.url
        if self.disc is not None:
            out["disc"] = self.disc
        if self.payload is not None:
            out["payload"] = self.payload
        if self.submitted is not None:
            out["submitted"] = self.submitted
        if self.set_outcomes is not None:
            out["discs"] = [o.to_dict() for o in self.set_outcomes]
        return out


@dataclass(frozen=True)
class WizardSessionContext:
    """Shared metadata and set linkage carried across a sequential multi-disc import."""

    metadata: ContributorMetadata
    disc_set_id: str | None = None
    season_number: int | None = None
    next_starting_episode: int = 1
    tmdb_episodes_cache: dict[int, list[dict[str, Any]]] = field(default_factory=dict)
    existing_slots: set[int] = field(default_factory=set)
    layout_prefs: SeriesLayoutPrefs | None = None
    layout_prefs_confirmed: bool = False


def _open_disc_for_scan(source_path: str) -> Any:
    """Open a folder or ISO, classifying pure-UDF Blu-ray ISOs as UnparseableBDError."""
    from ovid.cli import _open_disc

    try:
        return _open_disc(source_path)
    except FileNotFoundError as exc:
        if os.path.isdir(source_path):
            for entry in os.listdir(source_path):
                audio_dir = os.path.join(source_path, entry)
                if entry.upper() == "AUDIO_TS" and os.path.isdir(audio_dir) and any(
                    os.path.isfile(os.path.join(audio_dir, f))
                    for f in os.listdir(audio_dir)
                ):
                    raise DataDiscError(
                        f"AUDIO_TS-only DVD-Audio disc at {source_path} has no VIDEO_TS directory.",
                        fix=(
                            "OVID fingerprints DVD-Video (VIDEO_TS/) structures. Pure AUDIO_TS-only "
                            "DVD-Audio discs belong in MusicBrainz/Discogs; hybrid DVD-Audio discs "
                            "with a VIDEO_TS/ zone are supported as content_type='special'."
                        ),
                    ) from exc
        raise UnreadableDiscError(str(exc)) from exc
    except ValueError as exc:
        msg = str(exc)
        low = msg.lower()
        if os.path.isfile(source_path) and source_path.lower().endswith(".iso") and (
            "udf" in low or "pvd" in low or "primary volume descriptor" in low or "bdmv" in low
        ):
            raise UnparseableBDError(msg) from exc
        if "video_ts" in low or "bdmv" in low or "not a video" in low:
            raise DataDiscError(msg) from exc
        raise UnreadableDiscError(msg) from exc
    except PermissionError as exc:
        if platform.system() == "Darwin" and source_path.startswith("/Volumes/"):
            raise UnreadableDiscError(
                str(exc),
                fix=(
                    "macOS blocked access to this removable volume. Enable Removable Volumes "
                    "for your terminal app in System Settings -> Privacy & Security -> "
                    "Files & Folders (or grant Full Disk Access), then restart your terminal."
                ),
            ) from exc
        raise UnreadableDiscError(str(exc)) from exc
    except OSError as exc:
        raise UnreadableDiscError(str(exc)) from exc


def _dvd_side_and_aspect(disc: Any) -> tuple[int | None, str | None]:
    """Safely extract (disc_side, main_feature_aspect_ratio) from a DVD Disc or mock."""
    from ovid.ifo_parser import VMGInfo, main_feature_aspect_ratio

    raw_vmg = getattr(disc, "_vmg", None)
    disc_side = raw_vmg.disc_side if isinstance(raw_vmg, VMGInfo) else None
    vts_list = getattr(disc, "_vts_list", None)
    aspect = main_feature_aspect_ratio(vts_list) if isinstance(vts_list, list) else None
    return disc_side, aspect


def _format_dvd_side_aspect(disc_side: int | None, aspect_ratio: str | None) -> str | None:
    """Format human-readable summary like 'Side B · Full Screen (4:3)'."""
    parts: list[str] = []
    if disc_side == 1:
        parts.append("Side A")
    elif disc_side == 2:
        parts.append("Side B")
    if aspect_ratio == "16:9":
        parts.append("Widescreen (16:9)")
    elif aspect_ratio == "4:3":
        parts.append("Full Screen (4:3)")
    return " · ".join(parts) if parts else None


def _suggested_flipper_edition(disc_side: int | None, aspect_ratio: str | None) -> str:
    """Pre-fill suggested edition name only when Side B (flipper disc) is detected."""
    if disc_side != 2:
        return ""
    if aspect_ratio == "16:9":
        return "Widescreen (Side B)"
    if aspect_ratio == "4:3":
        return "Full Screen (Side B)"
    return "Side B"


def _format_duration(seconds: int | float | None) -> str:
    """Format duration in seconds as H:MM:SS or MM:SS."""
    if seconds is None:
        return "unknown"
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def _parse_episode_range(raw: str) -> tuple[int, int | None] | None:
    """Parse '1' -> (1, None) or '1-2' -> (1, 2); empty returns None."""
    cleaned = raw.strip()
    if not cleaned:
        return None
    if "-" in cleaned:
        parts = cleaned.split("-", 1)
        start = int(parts[0].strip())
        end = int(parts[1].strip().lstrip("eE"))
        if start < 1 or end < start:
            raise ValueError("Invalid episode range")
        return start, end
    ep = int(cleaned)
    if ep < 1:
        raise ValueError("Episode number must be >= 1")
    return ep, None


CANONICAL_TITLE_TYPES: tuple[str, ...] = (
    "extra",
    "documentary",
    "featurette",
    "commentary",
    "deleted_scenes",
    "interview",
    "behind_the_scenes",
    "trailer",
    "menu",
    "special",
    "main_feature",
)

TITLE_TYPE_ALIASES: dict[str, str] = {
    "extra": "extra",
    "extras": "extra",
    "bonus": "extra",
    "doc": "documentary",
    "documentary": "documentary",
    "feat": "featurette",
    "featurette": "featurette",
    "comm": "commentary",
    "commentary": "commentary",
    "deleted": "deleted_scenes",
    "deleted_scene": "deleted_scenes",
    "deleted_scenes": "deleted_scenes",
    "interview": "interview",
    "interviews": "interview",
    "bts": "behind_the_scenes",
    "behind_the_scenes": "behind_the_scenes",
    "trailer": "trailer",
    "trailers": "trailer",
    "menu": "menu",
    "special": "special",
    "main": "main_feature",
    "main_feature": "main_feature",
}


def normalize_title_type(raw: str | None) -> str:
    """Normalize a user-supplied title type string to a canonical slug."""
    cleaned = re.sub(r"[\s\-]+", "_", (raw or "").strip().lower())
    slug = re.sub(r"[^a-z0-9_]+", "", cleaned).strip("_")
    if not slug:
        return "extra"
    if slug in TITLE_TYPE_ALIASES:
        return TITLE_TYPE_ALIASES[slug]
    return slug[:30] or "extra"


def _parse_inline_title_label(raw: str) -> tuple[str, str]:
    """Parse ``'[type:] <display_name>'`` into ``(title_type, display_name)``.

    Only treats a leading ``prefix: `` as a title type when ``prefix`` is a known
    ``TITLE_TYPE_ALIASES`` key, preserving colons in ordinary titles like
    ``"Doctor Who: Studio Footage"``.
    """
    text = raw.strip()
    m = re.fullmatch(r"([A-Za-z][A-Za-z0-9_\- ]{0,24}):\s+(.+)", text)
    if m:
        key = re.sub(r"[\s\-]+", "_", m.group(1).strip().lower())
        if key in TITLE_TYPE_ALIASES:
            return TITLE_TYPE_ALIASES[key], m.group(2).strip()[:200]
    return "extra", text[:200]


def _apply_episode_mappings(
    structure: NormalizedDiscStructure,
    mappings_by_index: dict[int, dict[str, Any]],
    labels_by_index: dict[int, dict[str, Any]] | None = None,
) -> NormalizedDiscStructure:
    """Return a copy of *structure* with episode metadata and title labels applied."""
    if not mappings_by_index and not labels_by_index:
        return structure
    updated_titles = []
    for t in structure.titles:
        m = mappings_by_index.get(t.title_index)
        if m is not None:
            updated_titles.append(
                replace(
                    t,
                    season_number=m["season_number"],
                    episode_number=m["episode_number"],
                    episode_end_number=m.get("episode_end_number"),
                    episode_name=m.get("episode_name"),
                    tmdb_episode_id=m.get("tmdb_episode_id"),
                    title_type=m.get("title_type", t.title_type),
                )
            )
        elif labels_by_index and t.title_index in labels_by_index:
            lbl = labels_by_index[t.title_index]
            updated_titles.append(
                replace(
                    t,
                    display_name=lbl.get("display_name", t.display_name),
                    title_type=lbl.get("title_type", t.title_type),
                )
            )
        else:
            updated_titles.append(t)
    return replace(structure, titles=updated_titles)


def _infer_season_and_next_ep(discs: list[dict[str, Any]]) -> tuple[int | None, int]:
    """Infer (season_number, next_starting_episode) from existing set discs' episode_ranges."""
    best: tuple[int, int] | None = None
    pattern = re.compile(r"S(\d+)E(\d+)(?:-E(\d+))?", re.IGNORECASE)
    for d in discs:
        raw_ranges = d.get("episode_ranges") or d.get("episode_range") or []
        if isinstance(raw_ranges, str):
            raw_ranges = [raw_ranges]
        if not isinstance(raw_ranges, list):
            continue
        for item in raw_ranges:
            if not isinstance(item, str):
                continue
            for m in pattern.finditer(item):
                season = int(m.group(1))
                ep_start = int(m.group(2))
                ep_end = int(m.group(3)) if m.group(3) else ep_start
                candidate = (season, ep_end)
                if best is None or candidate > best:
                    best = candidate
    if best is None:
        return None, 1
    return best[0], best[1] + 1


_SEASON_WORD_TO_INT: dict[str, int] = {
    "one": 1, "first": 1,
    "two": 2, "second": 2,
    "three": 3, "third": 3,
    "four": 4, "fourth": 4,
    "five": 5, "fifth": 5,
    "six": 6, "sixth": 6,
    "seven": 7, "seventh": 7,
    "eight": 8, "eighth": 8,
    "nine": 9, "ninth": 9,
    "ten": 10, "tenth": 10,
    "eleven": 11, "eleventh": 11,
    "twelve": 12, "twelfth": 12,
    "thirteen": 13, "thirteenth": 13,
    "fourteen": 14, "fourteenth": 14,
    "fifteen": 15, "fifteenth": 15,
    "sixteen": 16, "sixteenth": 16,
    "seventeen": 17, "seventeenth": 17,
    "eighteen": 18, "eighteenth": 18,
    "nineteen": 19, "nineteenth": 19,
    "twenty": 20, "twentieth": 20,
}
_SEASON_WORDS_PATTERN = "|".join(sorted(_SEASON_WORD_TO_INT, key=len, reverse=True))


def parse_season_number(text: str | None) -> int | None:
    """Parse a season number from free text such as 'Season Five', 'S05', '5', or 'Complete Fifth Season'."""
    if not text or not isinstance(text, str):
        return None
    cleaned = re.sub(r"[_\-]+", " ", text).strip()
    if not cleaned:
        return None
    low = cleaned.lower()

    if re.fullmatch(r"\d{1,3}", low):
        return int(low)
    if low in _SEASON_WORD_TO_INT:
        return _SEASON_WORD_TO_INT[low]

    m = re.fullmatch(r"s0*(\d{1,3})", low)
    if m:
        return int(m.group(1))

    m = re.search(r"\bseason\s*[:#]?\s*0*(\d{1,3})\b", low)
    if m:
        return int(m.group(1))

    m = re.search(rf"\bseason\s+({_SEASON_WORDS_PATTERN})\b", low)
    if m:
        return _SEASON_WORD_TO_INT[m.group(1)]

    m = re.search(rf"\b({_SEASON_WORDS_PATTERN})\s+season\b", low)
    if m:
        return _SEASON_WORD_TO_INT[m.group(1)]

    m = re.search(r"\b0*(\d{1,3})(?:st|nd|rd|th)\s+season\b", low)
    if m:
        return int(m.group(1))

    return None


def canonical_season_label(season_number: int) -> str:
    """Return the canonical edition label for a season number."""
    return f"Season {season_number}"


def format_tv_edition_name(raw_edition: str, season_number: int | None) -> str:
    """Normalize a TV series edition name given an optional chosen season number."""
    cleaned = raw_edition.strip()
    if season_number is None:
        return cleaned
    if not cleaned:
        return canonical_season_label(season_number)
    if re.fullmatch(r"\d{1,3}", cleaned):
        return canonical_season_label(int(cleaned))
    if parse_season_number(cleaned) is not None:
        return cleaned
    return f"{canonical_season_label(season_number)} ({cleaned})"


def extract_volume_label_hints(volume_label: str | None) -> tuple[int | None, int | None]:
    """Extract optional (season_number, disc_number) hints from a disc volume label."""
    if not volume_label or not isinstance(volume_label, str):
        return None, None
    normalized = re.sub(r"[_\-\.]+", " ", volume_label).strip()
    if not normalized:
        return None, None

    season: int | None = None
    disc_num: int | None = None

    m_compact = re.search(r"\bS0*(\d{1,2})D0*(\d{1,2})\b", normalized, re.IGNORECASE)
    if m_compact:
        season = int(m_compact.group(1))
        d_val = int(m_compact.group(2))
        disc_num = d_val if d_val >= 1 else None
        return season, disc_num

    m_season = re.search(r"\bS0*(\d{1,2})\b", normalized, re.IGNORECASE)
    if m_season:
        season = int(m_season.group(1))
    else:
        m_season_word = re.search(
            rf"\bSEASON\s+(?:0*(\d{{1,2}})|({_SEASON_WORDS_PATTERN}))\b",
            normalized,
            re.IGNORECASE,
        )
        if m_season_word:
            if m_season_word.group(1):
                season = int(m_season_word.group(1))
            elif m_season_word.group(2):
                season = _SEASON_WORD_TO_INT[m_season_word.group(2).lower()]

    m_disc = re.search(r"\b(?:DISC|D)\s*0*(\d{1,2})\b", normalized, re.IGNORECASE)
    if m_disc:
        d_val = int(m_disc.group(1))
        if d_val >= 1:
            disc_num = d_val

    return season, disc_num


_GENERIC_VOLUME_LABELS = frozenset({
    "DVD",
    "DVD VIDEO",
    "DVDVIDEO",
    "DVD ROM",
    "DVDROM",
    "VIDEO TS",
    "AUDIO TS",
    "BDMV",
    "CDROM",
    "CD ROM",
    "DISC",
    "DISK",
    "NEW",
    "UNTITLED",
    "VOLUME",
    "MY DVD",
    "MY DISC",
    "LOGICAL VOLUME ID",
    "UDF VOLUME",
    "DVD VR",
    "VR MOVIE",
    "MOVIE",
    "VIDEO",
    "DATA",
    "UNKNOWN",
    "SONYDADC",
    "NONE",
})

_STRIP_ANYWHERE_RE = re.compile(
    rf"\b(?:"
    rf"S0*\d{{1,2}}D0*\d{{1,2}}"
    rf"|(?:SEASON|SERIES)\s+(?:0*\d{{1,2}}|(?:{_SEASON_WORDS_PATTERN}))"
    rf"|(?:DISC|DISK)\s*0*\d{{1,2}}"
    rf"|SIDE\s*[AB12]"
    rf")\b",
    re.IGNORECASE,
)

_TRAILING_NOISE_RE = re.compile(
    r"(?:\s+|\b)(?:"
    r"FULL\s+SCREEN|SPECIAL\s+EDITION|COLLECTOR(?:'?S)?\s+EDITION"
    r"|DIRECTOR(?:'?S)?\s+CUT|EXTENDED\s+(?:EDITION|CUT)"
    r"|DVD\s+VIDEO|BLU\s+RAY|BONUS\s+(?:DISC|FEATURES)"
    r"|S0*\d{1,2}|D0*\d{1,2}|VOL(?:UME)?\s*0*\d{1,2}"
    r"|WS|FS|WIDESCREEN|FULLSCREEN|LBX|ANAMORPHIC|LETTERBOX"
    r"|16X9|4X3|NTSC|PAL|R[1-6]|DVD|DVDVIDEO|DVDROM|BLURAY|UHD|4K"
    r"|SE|CE|UNRATED|THEATRICAL|REMASTERED|BONUS|EXTRAS"
    r")\s*$",
    re.IGNORECASE,
)


def _humanize_volume_title(text: str) -> str:
    """Format a cleaned volume label for use as a TMDB search query."""
    if any(c.islower() for c in text) and any(c.isupper() for c in text):
        return text
    words = []
    for w in text.split():
        if re.fullmatch(r"\d+[A-Za-z]", w):
            words.append(w.upper())
        else:
            words.append(w[0].upper() + w[1:].lower())
    return " ".join(words)


def extract_volume_title_hint(volume_label: str | None) -> str | None:
    """Extract a human-readable title search hint from a disc volume label."""
    if not volume_label or not isinstance(volume_label, str):
        return None

    text = re.sub(r"[_\-\.]+", " ", volume_label).strip()
    if not text:
        return None

    text = _STRIP_ANYWHERE_RE.sub(" ", text).strip()

    while text:
        updated = _TRAILING_NOISE_RE.sub("", text).strip()
        if updated == text:
            break
        text = updated

    cleaned = " ".join(text.split()).strip()
    if not cleaned or len(cleaned) < 2:
        return None
    if cleaned.upper() in _GENERIC_VOLUME_LABELS:
        return None
    if re.fullmatch(r"\d{5,}", cleaned):
        return None
    if re.fullmatch(r"(?=.*\d)[0-9A-Fa-f]{8,}", cleaned):
        return None
    if not re.search(r"[A-Za-z0-9]", cleaned):
        return None

    return _humanize_volume_title(cleaned)


_GENERIC_VOLUME_LABELS = frozenset({
    "DVD",
    "DVD VIDEO",
    "DVDVIDEO",
    "DVD ROM",
    "DVDROM",
    "VIDEO TS",
    "AUDIO TS",
    "BDMV",
    "CDROM",
    "CD ROM",
    "DISC",
    "DISK",
    "NEW",
    "UNTITLED",
    "VOLUME",
    "MY DVD",
    "MY DISC",
    "LOGICAL VOLUME ID",
    "UDF VOLUME",
    "DVD VR",
    "VR MOVIE",
    "MOVIE",
    "VIDEO",
    "DATA",
    "UNKNOWN",
    "SONYDADC",
    "NONE",
})

_STRIP_ANYWHERE_RE = re.compile(
    rf"\b(?:"
    rf"S0*\d{{1,2}}D0*\d{{1,2}}"
    rf"|(?:SEASON|SERIES)\s+(?:0*\d{{1,2}}|(?:{_SEASON_WORDS_PATTERN}))"
    rf"|(?:DISC|DISK)\s*0*\d{{1,2}}"
    rf"|SIDE\s*[AB12]"
    rf")\b",
    re.IGNORECASE,
)

_TRAILING_NOISE_RE = re.compile(
    r"(?:\s+|\b)(?:"
    r"FULL\s+SCREEN|SPECIAL\s+EDITION|COLLECTOR(?:'?S)?\s+EDITION"
    r"|DIRECTOR(?:'?S)?\s+CUT|EXTENDED\s+(?:EDITION|CUT)"
    r"|DVD\s+VIDEO|BLU\s+RAY|BONUS\s+(?:DISC|FEATURES)"
    r"|S0*\d{1,2}|D0*\d{1,2}|VOL(?:UME)?\s*0*\d{1,2}"
    r"|WS|FS|WIDESCREEN|FULLSCREEN|LBX|ANAMORPHIC|LETTERBOX"
    r"|16X9|4X3|NTSC|PAL|R[1-6]|DVD|DVDVIDEO|DVDROM|BLURAY|UHD|4K"
    r"|SE|CE|UNRATED|THEATRICAL|REMASTERED|BONUS|EXTRAS"
    r")\s*$",
    re.IGNORECASE,
)


def _humanize_volume_title(text: str) -> str:
    """Format a cleaned volume label for use as a TMDB search query."""
    if any(c.islower() for c in text) and any(c.isupper() for c in text):
        return text
    words = []
    for w in text.split():
        if re.fullmatch(r"\d+[A-Za-z]", w):
            words.append(w.upper())
        else:
            words.append(w[0].upper() + w[1:].lower())
    return " ".join(words)


def extract_volume_title_hint(volume_label: str | None) -> str | None:
    """Extract a human-readable title search hint from a disc volume label."""
    if not volume_label or not isinstance(volume_label, str):
        return None

    text = re.sub(r"[_\-\.]+", " ", volume_label).strip()
    if not text:
        return None

    text = _STRIP_ANYWHERE_RE.sub(" ", text).strip()

    while text:
        updated = _TRAILING_NOISE_RE.sub("", text).strip()
        if updated == text:
            break
        text = updated

    cleaned = " ".join(text.split()).strip()
    if not cleaned or len(cleaned) < 2:
        return None
    if cleaned.upper() in _GENERIC_VOLUME_LABELS:
        return None
    if re.fullmatch(r"\d{5,}", cleaned):
        return None
    if re.fullmatch(r"(?=.*\d)[0-9A-Fa-f]{8,}", cleaned):
        return None
    if not re.search(r"[A-Za-z0-9]", cleaned):
        return None

    return _humanize_volume_title(cleaned)


def filter_matching_sets(
    sets: list[dict[str, Any]],
    *,
    requested_season: int | None = None,
    requested_edition: str | None = None,
) -> list[dict[str, Any]]:
    """Exclude full sets and sets whose season conflicts with the requested season/edition."""
    target_season = (
        requested_season
        if requested_season is not None
        else parse_season_number(requested_edition)
    )
    filtered: list[dict[str, Any]] = []
    for s in sets:
        discs_list = s.get("discs") or []
        total = s.get("total_discs") or 0
        if isinstance(total, int) and total > 0 and len(discs_list) >= total:
            continue

        set_season = parse_season_number(s.get("edition_name"))
        if set_season is None and discs_list:
            set_season, _ = _infer_season_and_next_ep(discs_list)

        if target_season is not None and set_season is not None and set_season != target_season:
            continue

        filtered.append(s)
    return filtered


def _render_mappings_table(
    console: Any,
    titles: list[Any],
    mappings_by_idx: dict[int, dict[str, Any]],
    season_number: int,
    *,
    show_all_titles: bool = False,
    labels_by_idx: dict[int, dict[str, Any]] | None = None,
    table_title: str | None = None,
) -> None:
    """Render the Rich table of proposed/current episode mappings."""
    from rich.table import Table

    title_by_idx = {t.title_index: t for t in titles}
    mapped_durs = [
        title_by_idx[idx].duration_secs
        for idx in mappings_by_idx
        if idx in title_by_idx and title_by_idx[idx].duration_secs is not None
    ]
    if mapped_durs:
        threshold = max(180.0, min(600.0, 0.5 * statistics.median(mapped_durs)))
    else:
        has_long = any(
            t.duration_secs is not None and t.duration_secs >= 600.0 for t in titles
        )
        threshold = 600.0 if has_long else 180.0

    resolved_title = (
        table_title
        if table_title is not None
        else f"Proposed Season {season_number} Episode Mappings"
    )
    table = Table(title=resolved_title)
    table.add_column("Title", justify="right")
    table.add_column("Duration", justify="right")
    table.add_column("Chapters", justify="right")
    table.add_column("Audio", justify="right")
    table.add_column("Episode")
    table.add_column("Name")

    hidden_unmapped: list[Any] = []
    all_indices = sorted(
        set(title_by_idx.keys())
        | set(mappings_by_idx.keys())
        | set((labels_by_idx or {}).keys())
    )
    for t_idx in all_indices:
        t = title_by_idx.get(t_idx)
        dur = t.duration_secs if t is not None else None
        ch = str(t.chapter_count) if t is not None and t.chapter_count is not None else "-"
        aud = str(len(t.audio_tracks)) if t is not None else "0"
        if t_idx in mappings_by_idx:
            m = mappings_by_idx[t_idx]
            ep_code = m.get("episode_code") or format_episode_code(
                m["season_number"], m["episode_number"], m.get("episode_end_number")
            )
            t_type = m.get("title_type")
            if t_type == "play_all":
                ep_code = f"{ep_code} [play_all]"
            elif t_type == "combined_episode":
                ep_code = f"{ep_code} [combined]"
            table.add_row(
                str(t_idx),
                _format_duration(dur),
                ch,
                aud,
                ep_code,
                m.get("episode_name") or "",
            )
        elif labels_by_idx and t_idx in labels_by_idx:
            lbl = labels_by_idx[t_idx]
            t_type = lbl.get("title_type") or "extra"
            table.add_row(
                str(t_idx),
                _format_duration(dur),
                ch,
                aud,
                f"[cyan]\\[{t_type}][/cyan]",
                lbl.get("display_name") or "",
            )
        elif t is not None:
            if show_all_titles or (dur is not None and dur >= threshold):
                table.add_row(
                    f"[dim]{t_idx}[/dim]",
                    f"[dim]{_format_duration(dur)}[/dim]",
                    f"[dim]{ch}[/dim]",
                    f"[dim]{aud}[/dim]",
                    "[dim](unmapped)[/dim]",
                    f"[dim]{t.display_name}[/dim]" if t.display_name else "",
                )
            else:
                hidden_unmapped.append(t)

    console.print(table)
    if not show_all_titles and hidden_unmapped:
        preview = ", ".join(
            f"{t.title_index} ({_format_duration(t.duration_secs)})"
            for t in hidden_unmapped[:6]
        )
        more = (
            f" ... (+{len(hidden_unmapped) - 6} more)"
            if len(hidden_unmapped) > 6
            else ""
        )
        console.print(
            f"[dim]Other disc titles not shown: {preview}{more} — enter 'l' to list all titles.[/dim]"
        )


def _resolve_tmdb_episode_meta(
    ep_by_num: dict[int, dict[str, Any]],
    season_number: int,
    ep_num: int,
    end_ep: int | None,
) -> tuple[str, str | None, int | None]:
    """Return ``(episode_code, episode_name, tmdb_episode_id)`` from TMDB episode lookup."""
    code = format_episode_code(season_number, ep_num, end_ep)
    ep_info = ep_by_num.get(ep_num)
    end_info = ep_by_num.get(end_ep) if end_ep is not None else None
    if end_ep is not None:
        if ep_info is not None and end_info is not None:
            name = f"{ep_info.get('name') or ''} / {end_info.get('name') or ''}".strip(" /")
        elif ep_info is not None:
            name = (ep_info.get("name") or "").strip()
        else:
            name = ""
    else:
        name = (ep_info.get("name") or "").strip() if ep_info is not None else ""
    tmdb_ep_id = ep_info.get("tmdb_episode_id") if ep_info is not None else None
    return code, (name[:200] or None), tmdb_ep_id


def _recascade_mappings(
    mappings_by_idx: dict[int, dict[str, Any]],
    *,
    after_title_idx: int,
    next_episode: int,
    season_number: int,
    ep_by_num: dict[int, dict[str, Any]],
) -> None:
    """Shift subsequent non-composite mapped titles sequentially and refresh TMDB metadata."""
    cursor = next_episode
    for idx in sorted(mappings_by_idx):
        if idx <= after_title_idx:
            continue
        entry = mappings_by_idx[idx]
        if entry.get("is_composite"):
            continue
        old_start = entry["episode_number"]
        old_end = entry.get("episode_end_number")
        span = (old_end - old_start) if old_end is not None and old_end >= old_start else 0
        new_start = cursor
        new_end = (new_start + span) if span > 0 else None
        code, name, tmdb_ep_id = _resolve_tmdb_episode_meta(
            ep_by_num, season_number, new_start, new_end
        )
        entry["episode_number"] = new_start
        entry["episode_end_number"] = new_end
        entry["episode_code"] = code
        entry["episode_name"] = name
        entry["tmdb_episode_id"] = tmdb_ep_id
        cursor = (new_end + 1) if new_end is not None else (new_start + 1)


def _tag_overlapping_composites(mappings_by_idx: dict[int, dict[str, Any]]) -> None:
    """Mark multi-episode entries as composite duplicates when all their episodes are covered individually."""
    single_episodes_by_title: dict[int, int] = {}
    for t_idx, entry in mappings_by_idx.items():
        if entry.get("episode_end_number") is None and isinstance(entry.get("episode_number"), int):
            single_episodes_by_title[t_idx] = entry["episode_number"]

    for t_idx, entry in mappings_by_idx.items():
        ep_start = entry.get("episode_number")
        ep_end = entry.get("episode_end_number")
        if not isinstance(ep_start, int) or not isinstance(ep_end, int) or ep_end <= ep_start:
            continue
        other_singles = {
            ep for other_idx, ep in single_episodes_by_title.items() if other_idx != t_idx
        }
        if all(ep in other_singles for ep in range(ep_start, ep_end + 1)):
            entry["is_composite"] = True
            entry["title_type"] = (
                "play_all" if (ep_end - ep_start + 1) >= 3 else "combined_episode"
            )


def _infer_layout_prefs_from_mappings(
    structure: NormalizedDiscStructure,
    suggestions: list[dict[str, Any]],
    final_by_idx: dict[int, dict[str, Any]],
) -> SeriesLayoutPrefs | None:
    """Infer reusable series layout preferences from a user's accepted Disc 1 mappings."""
    from ovid.tmdb import detect_alternate_cut_pairs

    suggestions_by_idx = {m["title_index"]: m for m in suggestions}
    ep_titles = [
        t for t in structure.titles
        if (t.duration_secs is not None and t.duration_secs >= 600)
        or t.title_index in suggestions_by_idx
        or t.title_index in final_by_idx
    ]
    pairs = detect_alternate_cut_pairs(ep_titles)

    alt_mode: str | None = None
    has_same_ep = False
    has_dropped_alt = False
    for a_idx, b_idx in pairs:
        m_a = final_by_idx.get(a_idx)
        m_b = final_by_idx.get(b_idx)
        if m_a is not None and m_b is not None:
            if (
                m_a.get("episode_number") == m_b.get("episode_number")
                and m_a.get("episode_end_number") == m_b.get("episode_end_number")
                and not m_a.get("is_composite")
                and not m_b.get("is_composite")
            ):
                has_same_ep = True
        elif (m_a is not None) != (m_b is not None):
            if a_idx in suggestions_by_idx or b_idx in suggestions_by_idx:
                has_dropped_alt = True

    if has_same_ep:
        alt_mode = "same_episode"
    elif has_dropped_alt:
        alt_mode = "drop_alternate"

    comb_mode: str | None = None
    for t_idx, sug_m in suggestions_by_idx.items():
        if sug_m.get("is_composite"):
            continue
        if sug_m.get("episode_end_number") is None:
            continue
        fin_m = final_by_idx.get(t_idx)
        if fin_m is None:
            comb_mode = "drop"
            break
        if fin_m.get("is_composite") or fin_m.get("title_type") == "combined_episode":
            comb_mode = "combined_duplicate"
            break

    if comb_mode is None:
        has_non_composite = any(not m.get("is_composite") for m in final_by_idx.values())
        if has_non_composite:
            for t_idx, fin_m in final_by_idx.items():
                sug_m = suggestions_by_idx.get(t_idx)
                if (
                    (fin_m.get("is_composite") or fin_m.get("title_type") == "combined_episode")
                    and fin_m.get("title_type") != "play_all"
                    and (sug_m is None or not sug_m.get("is_composite"))
                ):
                    comb_mode = "combined_duplicate"
                    break

    prefs = SeriesLayoutPrefs(alternate_cut_mode=alt_mode, combined_cut_mode=comb_mode)
    return None if prefs.is_empty() else prefs


def _prompt_tv_episode_mappings(
    structure: NormalizedDiscStructure,
    *,
    tmdb_id: int | None,
    console: Any,
    default_season: int | None = None,
    default_starting_episode: int = 1,
    episodes_cache: dict[int, list[dict[str, Any]]] | None = None,
    layout_prefs: SeriesLayoutPrefs | None = None,
    confirm_layout_prefs: bool = False,
    layout_state_out: dict[str, Any] | None = None,
) -> tuple[NormalizedDiscStructure, int | None, int]:
    """Prompt for TV season and episode-to-title mappings (TMDB-assisted or manual).

    Returns ``(updated_structure, chosen_season, next_starting_episode)``.
    """
    import requests
    from rich.prompt import IntPrompt, Prompt

    from ovid.tmdb import (
        TMDBAuthError,
        detect_alternate_cut_pairs,
        get_tv_season,
        has_tmdb_credentials,
        suggest_episode_mappings,
    )

    if not structure.titles:
        return structure, default_season, default_starting_episode

    season_default = str(default_season) if default_season is not None else ""
    while True:
        season_raw = Prompt.ask(
            "Season number (blank or 's' to skip episode mapping)",
            default=season_default,
        ).strip()
        if not season_raw or season_raw.lower() in ("s", "skip"):
            return structure, default_season, default_starting_episode
        try:
            season_number = int(season_raw)
        except ValueError:
            console.print(
                "[yellow]Enter a non-negative integer for season number (0 for Specials).[/yellow]"
            )
            continue
        if season_number < 0:
            console.print("[yellow]Season number must be 0 or greater.[/yellow]")
            continue
        break

    episodes: list[dict[str, Any]] = []
    if episodes_cache is not None and season_number in episodes_cache:
        episodes = episodes_cache[season_number]
    elif has_tmdb_credentials() and tmdb_id is not None:
        try:
            episodes = get_tv_season(tmdb_id, season_number)
            if episodes_cache is not None:
                episodes_cache[season_number] = episodes
        except (TMDBAuthError, requests.RequestException) as exc:
            console.print(
                f"[yellow]Could not fetch TMDB season {season_number} ({exc}); falling back to manual entry.[/yellow]"
            )
            episodes = []

    active_prefs: SeriesLayoutPrefs | None = (
        layout_prefs if (layout_prefs is not None and not layout_prefs.is_empty()) else None
    )

    starting_episode: int = default_starting_episode
    suggestions: list[dict[str, Any]] = []
    if episodes:
        starting_episode = IntPrompt.ask(
            "Starting episode number", default=default_starting_episode
        )
        if active_prefs is not None and confirm_layout_prefs:
            if click.confirm(
                f"Apply Disc 1 layout pattern ({active_prefs.describe()})?",
                default=True,
            ):
                if layout_state_out is not None:
                    layout_state_out["prefs"] = active_prefs
                    layout_state_out["confirmed"] = True
            else:
                active_prefs = None
                if layout_state_out is not None:
                    layout_state_out["prefs"] = None
                    layout_state_out["confirmed"] = True
        if active_prefs is None:
            tip_candidates = [
                t for t in structure.titles
                if t.duration_secs is not None and t.duration_secs >= 600
            ]
            pairs = detect_alternate_cut_pairs(tip_candidates)
            if pairs:
                first_a, first_b = pairs[0]
                console.print(
                    f"[dim]Detected {len(pairs)} alternate-cut pair(s) "
                    f"(e.g. Titles {first_a} & {first_b}) — enter 'p same' to map twins to the same episode or 'p drop' to drop alternates.[/dim]"
                )
        suggestions = suggest_episode_mappings(
            structure.titles,
            episodes,
            season_number,
            starting_episode=starting_episode,
            layout_prefs=active_prefs,
        )
        if not suggestions:
            console.print(
                "[yellow]No playable episode-length titles matched automatically; entering manual mapping.[/yellow]"
            )
    else:
        if not click.confirm(
            f"Map episodes manually for Season {season_number}?", default=True
        ):
            return structure, season_number, default_starting_episode

    ep_by_num = {ep["episode_number"]: ep for ep in episodes}
    candidate_titles = [
        t for t in structure.titles
        if t.duration_secs is not None and t.duration_secs >= 180
    ] or list(structure.titles)

    def _compute_next_ep(mapped: dict[int, dict[str, Any]]) -> int:
        max_ep = 0
        for m in mapped.values():
            ep_end = m.get("episode_end_number") or m.get("episode_number")
            if isinstance(ep_end, int) and ep_end > max_ep:
                max_ep = ep_end
        return (max_ep + 1) if max_ep > 0 else default_starting_episode

    def _run_edit_loop(
        seed_by_idx: dict[int, dict[str, Any]],
        labels_out: dict[int, dict[str, Any]] | None = None,
    ) -> dict[int, dict[str, Any]]:
        manual_by_idx: dict[int, dict[str, Any]] = {}
        cascade_next: int | None = None
        cascaded_from_edit = False
        idx = 0
        while idx < len(candidate_titles):
            t = candidate_titles[idx]
            existing_m = manual_by_idx.get(t.title_index)
            s = seed_by_idx.get(t.title_index)

            if existing_m is not None:
                default_ep = (
                    f"{existing_m['episode_number']}-{existing_m['episode_end_number']}"
                    if existing_m.get("episode_end_number")
                    else str(existing_m["episode_number"])
                )
            elif cascaded_from_edit and cascade_next is not None and not (s and s.get("is_composite")):
                default_ep = str(cascade_next)
            elif s is not None:
                default_ep = (
                    f"{s['episode_number']}-{s['episode_end_number']}"
                    if s.get("episode_end_number")
                    else str(s["episode_number"])
                )
            elif cascade_next is not None:
                default_ep = str(cascade_next)
            else:
                default_ep = ""

            while True:
                ep_raw = Prompt.ask(
                    f"Title {t.title_index} ({_format_duration(t.duration_secs)}) episode # "
                    "(e.g. 1 or 1-2, 'n <name>' for extra, 's'/'-' to skip, 'b' back)",
                    default=default_ep,
                ).strip()
                low = ep_raw.lower()
                if low in ("b", "back"):
                    if idx > 0:
                        idx -= 1
                    else:
                        console.print("[yellow]Already at the first title.[/yellow]")
                    ep_raw = "__BACK__"
                    break
                if not ep_raw or low in ("s", "skip", "-"):
                    manual_by_idx.pop(t.title_index, None)
                    ep_raw = "__SKIP__"
                    break
                m_edit_name = re.fullmatch(
                    r"(?:n|name|label|extra)(?:\s+(.+))?", ep_raw, re.IGNORECASE
                )
                if m_edit_name:
                    raw_label = (m_edit_name.group(1) or "").strip()
                    if not raw_label:
                        existing_lbl = (labels_out or {}).get(t.title_index) or {}
                        existing_name = existing_lbl.get("display_name") or t.display_name or ""
                        existing_type = existing_lbl.get("title_type") or "extra"
                        name_raw = Prompt.ask(
                            f"  Label/name for Title {t.title_index} ('-' to clear)",
                            default=existing_name,
                        ).strip()
                        if not name_raw or name_raw.lower() in ("-", "clear", "none"):
                            if labels_out is not None:
                                labels_out.pop(t.title_index, None)
                        else:
                            type_raw = Prompt.ask("  Title type", default=existing_type).strip()
                            if labels_out is not None:
                                labels_out[t.title_index] = {
                                    "display_name": name_raw[:200],
                                    "title_type": normalize_title_type(type_raw),
                                }
                    elif raw_label.lower() in ("-", "clear", "none"):
                        if labels_out is not None:
                            labels_out.pop(t.title_index, None)
                    else:
                        t_type, name = _parse_inline_title_label(raw_label)
                        if labels_out is not None:
                            labels_out[t.title_index] = {
                                "display_name": name,
                                "title_type": t_type,
                            }
                    manual_by_idx.pop(t.title_index, None)
                    ep_raw = "__SKIP__"
                    break
                try:
                    parsed = _parse_episode_range(ep_raw)
                    break
                except ValueError:
                    console.print(
                        "[yellow]Enter a positive episode number (e.g. 1) or range (e.g. 1-2), 'n <name>' for extra, 's' to skip, or 'b' to go back.[/yellow]"
                    )

            if ep_raw == "__BACK__":
                continue
            if ep_raw == "__SKIP__" or parsed is None:
                if s is not None and not s.get("is_composite"):
                    if cascade_next is None:
                        cascade_next = s["episode_number"]
                    cascaded_from_edit = True
                idx += 1
                continue

            ep_num, end_ep = parsed
            if labels_out is not None:
                labels_out.pop(t.title_index, None)
            code, tmdb_name, tmdb_ep_id = _resolve_tmdb_episode_meta(
                ep_by_num, season_number, ep_num, end_ep
            )
            if s is not None and s["episode_number"] == ep_num and s.get("episode_end_number") == end_ep:
                default_name = s.get("episode_name") or ""
                tmdb_ep_id = s.get("tmdb_episode_id")
            else:
                default_name = tmdb_name or ""

            ep_name_raw = Prompt.ask(
                f"  Episode name for {code} (optional)", default=default_name
            ).strip()
            entry: dict[str, Any] = {
                "title_index": t.title_index,
                "season_number": season_number,
                "episode_number": ep_num,
                "episode_end_number": end_ep,
                "episode_name": ep_name_raw[:200] or None,
                "tmdb_episode_id": tmdb_ep_id,
                "episode_code": code,
            }
            if s is not None and s["episode_number"] == ep_num and s.get("episode_end_number") == end_ep:
                if s.get("title_type"):
                    entry["title_type"] = s["title_type"]
                if s.get("is_composite"):
                    entry["is_composite"] = s["is_composite"]
            manual_by_idx[t.title_index] = entry

            if not (s and s.get("is_composite")):
                cascade_next = (end_ep + 1) if end_ep is not None else (ep_num + 1)
                if s is None or s["episode_number"] != ep_num or s.get("episode_end_number") != end_ep:
                    cascaded_from_edit = True
            idx += 1

        return manual_by_idx

    current_by_idx: dict[int, dict[str, Any]] = {m["title_index"]: dict(m) for m in suggestions}
    labels_by_idx: dict[int, dict[str, Any]] = {}
    if not current_by_idx:
        manual_by_idx = _run_edit_loop({}, labels_out=labels_by_idx)
        if layout_state_out is not None and active_prefs is None:
            layout_state_out["prefs"] = _infer_layout_prefs_from_mappings(
                structure, suggestions, manual_by_idx
            )
        updated = _apply_episode_mappings(
            structure, manual_by_idx, labels_by_index=labels_by_idx
        )
        return updated, season_number, _compute_next_ep(manual_by_idx)

    title_by_idx = {t.title_index: t for t in structure.titles}

    def _parse_combine_title_idx(raw_arg: str, *, cmd: str = "c") -> int | None:
        if re.fullmatch(r"\d+", raw_arg):
            if raw_arg.startswith("0") and len(raw_arg) > 1:
                stripped = raw_arg.lstrip("0") or "0"
                if cmd == "c":
                    console.print(
                        f"[yellow]Ambiguous title index '{raw_arg}' — enter 'c 0' to toggle Title 0 "
                        f"or 'c {stripped}' to toggle Title {stripped}. ('c #' toggles a single title "
                        "between 1-ep and 2-ep; to set an explicit range on Title 0 enter '0=1-2'.)[/yellow]"
                    )
                else:
                    console.print(
                        f"[yellow]Ambiguous title index '{raw_arg}' — enter '{cmd} 0' to toggle Title 0 "
                        f"or '{cmd} {stripped}' to toggle Title {stripped}.[/yellow]"
                    )
                return None
            return int(raw_arg)
        if len(re.findall(r"\d+", raw_arg)) >= 2 or re.search(
            r"\d+\s*[-–—,\s.+&/]\s*\d+", raw_arg
        ):
            if cmd == "c":
                console.print(
                    "[yellow]'c #' takes ONE Title # to toggle it between 1-ep and 2-ep "
                    "(e.g. 'c 0'). To set an explicit episode range on a title, use "
                    "'<title>=<ep-range>' (e.g. '0=1-2').[/yellow]"
                )
            else:
                console.print(
                    f"[yellow]'{cmd} #' takes ONE Title # (e.g. '{cmd} 0').[/yellow]"
                )
            return None
        console.print(f"[yellow]Invalid title index: {raw_arg}[/yellow]")
        return None

    def _set_title_label(
        t_idx: int,
        raw_label: str,
        explicit_type: str | None = None,
    ) -> None:
        undo_stack.append((copy.deepcopy(current_by_idx), copy.deepcopy(labels_by_idx)))
        if raw_label.strip().lower() in ("", "-", "clear", "none"):
            labels_by_idx.pop(t_idx, None)
            return
        if explicit_type is not None:
            t_type = normalize_title_type(explicit_type)
            name = raw_label.strip()[:200]
        else:
            t_type, name = _parse_inline_title_label(raw_label)
        if t_idx in current_by_idx:
            dropped = current_by_idx.pop(t_idx)
            if not dropped.get("is_composite"):
                _recascade_mappings(
                    current_by_idx,
                    after_title_idx=t_idx,
                    next_episode=dropped["episode_number"],
                    season_number=season_number,
                    ep_by_num=ep_by_num,
                )
        labels_by_idx[t_idx] = {"display_name": name, "title_type": t_type}

    def _apply_title_ep_spec(t_idx: int, ep_spec: str) -> bool:
        """Apply an episode spec ('1', '1-2', or 's'/'skip'/'-') to ``t_idx``.

        Returns True if the spec was valid and applied (table should re-render),
        False if the spec was invalid.
        """
        spec_low = ep_spec.strip().lower()
        existing = current_by_idx.get(t_idx)
        if not spec_low or spec_low in ("s", "skip", "-"):
            if t_idx in current_by_idx:
                undo_stack.append((copy.deepcopy(current_by_idx), copy.deepcopy(labels_by_idx)))
                dropped = current_by_idx.pop(t_idx)
                if not dropped.get("is_composite"):
                    _recascade_mappings(
                        current_by_idx,
                        after_title_idx=t_idx,
                        next_episode=dropped["episode_number"],
                        season_number=season_number,
                        ep_by_num=ep_by_num,
                    )
            return True
        try:
            ep_num, end_ep = _parse_episode_range(ep_spec)
        except ValueError:
            return False

        undo_stack.append((copy.deepcopy(current_by_idx), copy.deepcopy(labels_by_idx)))
        labels_by_idx.pop(t_idx, None)
        code, tmdb_name, tmdb_ep_id = _resolve_tmdb_episode_meta(
            ep_by_num, season_number, ep_num, end_ep
        )
        if tmdb_name:
            ep_name: str | None = tmdb_name
        else:
            ep_name = (
                Prompt.ask(f"  Episode name for {code} (optional)", default="")
                .strip()[:200]
                or None
            )
        entry: dict[str, Any] = {
            "title_index": t_idx,
            "season_number": season_number,
            "episode_number": ep_num,
            "episode_end_number": end_ep,
            "episode_name": ep_name,
            "tmdb_episode_id": tmdb_ep_id,
            "episode_code": code,
        }
        if existing is not None:
            if existing.get("title_type"):
                entry["title_type"] = existing["title_type"]
            if existing.get("is_composite"):
                entry["is_composite"] = existing["is_composite"]
        current_by_idx[t_idx] = entry
        if not entry.get("is_composite"):
            next_ep = (end_ep + 1) if end_ep is not None else (ep_num + 1)
            _recascade_mappings(
                current_by_idx,
                after_title_idx=t_idx,
                next_episode=next_ep,
                season_number=season_number,
                ep_by_num=ep_by_num,
            )
        return True

    initial_by_idx: dict[int, dict[str, Any]] = copy.deepcopy(current_by_idx)
    undo_stack: list[tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]]]] = []

    while True:
        _tag_overlapping_composites(current_by_idx)
        if current_by_idx or labels_by_idx:
            _render_mappings_table(
                console,
                structure.titles,
                current_by_idx,
                season_number,
                labels_by_idx=labels_by_idx,
            )
        else:
            console.print("[dim]No episode mappings currently selected.[/dim]")
        console.print(
            "[dim]Commands: \\[a] accept  \\[c #] toggle Title # 1-ep <-> 2-ep (e.g. 'c 0')  "
            "\\[m #] mark combined dup  \\[p same|drop] twin pairs  \\[#=1-2] set range  "
            "\\[x #] drop (e.g. 'x 0 2' or 'x 0-2')  \\[n # <name>] name extra  "
            "\\[#] edit Title #  \\[u] undo  \\[r] reset  \\[e] edit all  "
            "\\[l] list all  \\[s] skip  \\[?] help[/dim]"
        )

        while True:
            action_raw = Prompt.ask(
                "Accept proposed mappings, combine/split, edit, skip, or Title # \\[a/c/m/e/s/u/#]",
                default="a",
            ).strip()
            action_low = action_raw.lower()

            if not action_low or action_low == "a":
                _tag_overlapping_composites(current_by_idx)
                if layout_state_out is not None and active_prefs is None:
                    layout_state_out["prefs"] = _infer_layout_prefs_from_mappings(
                        structure, suggestions, current_by_idx
                    )
                updated = _apply_episode_mappings(
                    structure, current_by_idx, labels_by_index=labels_by_idx
                )
                return updated, season_number, _compute_next_ep(current_by_idx)
            if action_low in ("s", "skip"):
                return structure, season_number, default_starting_episode
            if action_low in ("?", "h", "help"):
                console.print(
                    "[dim]Examples:\n"
                    "  a         accept current mappings\n"
                    "  c 0       toggle Title 0 between 1-ep and 2-ep (aliases: combine 0, split 0, toggle 0)\n"
                    "  m 0       toggle Title 0 as non-consuming combined duplicate (aliases: dup 0, composite 0)\n"
                    "  p same    map alternate-cut twin pairs to the same episode (or 'p drop' to drop alternates; aliases: pairs same/drop)\n"
                    "  0=1-2     set Title 0 to episodes 1-2 (or 0 1-2, 2 1, 0=s / 0 s to drop)\n"
                    "  0         edit Title 0 interactively\n"
                    "  x 0       drop Title 0 (or multi-drop: 'x 0 2 4', 'x 0,2,4', 'x 3-4') and shift subsequent titles\n"
                    "  n 0 Name  label Title 0 as an extra (or 'n 0 doc: Making Of', 'n 0 bts: ...', 'n 0' interactive, 'n 0 -' clear)\n"
                    "  l         list all disc titles (including short/bonus unmapped titles; alias: list)\n"
                    "  u / r     undo last change / reset to initial proposals\n"
                    "  e / s     edit all titles row-by-row / skip episode mapping[/dim]"
                )
                continue
            if action_low in ("l", "list"):
                _render_mappings_table(
                    console,
                    structure.titles,
                    current_by_idx,
                    season_number,
                    show_all_titles=True,
                    labels_by_idx=labels_by_idx,
                )
                continue
            if action_low in ("u", "undo"):
                if not undo_stack:
                    console.print("[yellow]Nothing to undo.[/yellow]")
                    continue
                current_by_idx, labels_by_idx = undo_stack.pop()
                console.print("[dim]Undid last change.[/dim]")
                break
            if action_low in ("r", "reset"):
                undo_stack.append((copy.deepcopy(current_by_idx), copy.deepcopy(labels_by_idx)))
                current_by_idx = copy.deepcopy(initial_by_idx)
                labels_by_idx = {}
                console.print("[dim]Reset mappings to initial proposals.[/dim]")
                break
            if action_low in ("e", "edit"):
                undo_stack.append((copy.deepcopy(current_by_idx), copy.deepcopy(labels_by_idx)))
                current_by_idx = _run_edit_loop(current_by_idx, labels_out=labels_by_idx)
                break

            m_name = re.fullmatch(
                r"(?:n|name|label|extra)(?:\s+(\d+)(?:\s+(.*))?)?",
                action_raw,
                re.IGNORECASE,
            )
            if m_name:
                raw_idx = m_name.group(1)
                if raw_idx is None:
                    raw_idx = Prompt.ask("Title # to label as extra / non-TMDB").strip()
                    if not re.fullmatch(r"\d+", raw_idx):
                        console.print(f"[yellow]Invalid title index: {raw_idx}[/yellow]")
                        continue
                if raw_idx.startswith("0") and len(raw_idx) > 1:
                    stripped = raw_idx.lstrip("0") or "0"
                    console.print(
                        f"[yellow]Ambiguous title index '{raw_idx}' — enter 'n 0' or 'n {stripped}'.[/yellow]"
                    )
                    continue
                t_idx = int(raw_idx)
                if t_idx not in title_by_idx:
                    console.print(f"[yellow]Unknown title #{t_idx}.[/yellow]")
                    continue
                inline_text = (m_name.group(2) or "").strip()
                if inline_text:
                    _set_title_label(t_idx, inline_text)
                    lbl = labels_by_idx.get(t_idx)
                    if lbl is None:
                        console.print(f"[dim]Cleared label for Title {t_idx}.[/dim]")
                    else:
                        console.print(
                            f"[dim]Title {t_idx} -> \\[{lbl['title_type']}] {lbl['display_name']}[/dim]"
                        )
                else:
                    existing_lbl = labels_by_idx.get(t_idx) or {}
                    existing_name = (
                        existing_lbl.get("display_name")
                        or title_by_idx[t_idx].display_name
                        or ""
                    )
                    existing_type = existing_lbl.get("title_type") or "extra"
                    name_raw = Prompt.ask(
                        f"Label/name for Title {t_idx} ({_format_duration(title_by_idx[t_idx].duration_secs)}) ('-' to clear)",
                        default=existing_name,
                    ).strip()
                    if not name_raw or name_raw.lower() in ("-", "clear", "none"):
                        _set_title_label(t_idx, "-")
                        console.print(f"[dim]Cleared label for Title {t_idx}.[/dim]")
                    else:
                        type_raw = Prompt.ask(
                            "Title type (extra/documentary/featurette/commentary/deleted_scenes/interview/behind_the_scenes/trailer/menu/special)",
                            default=existing_type,
                        ).strip()
                        _set_title_label(t_idx, name_raw, explicit_type=type_raw)
                        lbl = labels_by_idx.get(t_idx)
                        if lbl is not None:
                            console.print(
                                f"[dim]Title {t_idx} -> \\[{lbl['title_type']}] {lbl['display_name']}[/dim]"
                            )
                break

            m_pairs = re.fullmatch(r"(?:p|pairs)\s+(same|drop)", action_low)
            if m_pairs:
                if not episodes:
                    console.print("[yellow]No TMDB episode list loaded; map manually.[/yellow]")
                    continue
                mode = "same_episode" if m_pairs.group(1) == "same" else "drop_alternate"
                undo_stack.append((copy.deepcopy(current_by_idx), copy.deepcopy(labels_by_idx)))
                comb_mode = active_prefs.combined_cut_mode if active_prefs is not None else None
                active_prefs = SeriesLayoutPrefs(
                    alternate_cut_mode=mode,
                    combined_cut_mode=comb_mode,
                )
                if layout_state_out is not None:
                    layout_state_out["prefs"] = active_prefs
                new_suggestions = suggest_episode_mappings(
                    structure.titles,
                    episodes,
                    season_number,
                    starting_episode=starting_episode,
                    layout_prefs=active_prefs,
                )
                current_by_idx = {m["title_index"]: dict(m) for m in new_suggestions}
                console.print(f"[dim]Applied {active_prefs.describe()} to proposed mappings.[/dim]")
                break

            m_combine = re.fullmatch(r"(?:c|combine|split|toggle)(?:\s+(.*))?", action_low)
            if m_combine:
                if not current_by_idx:
                    console.print("[yellow]No mapped titles to combine or split.[/yellow]")
                    continue
                raw_arg = (m_combine.group(1) or "").strip()
                if not raw_arg:
                    raw_arg = Prompt.ask(
                        "Title # to combine as two episodes (or split back to one)",
                        default=str(min(current_by_idx)),
                    ).strip()
                t_idx = _parse_combine_title_idx(raw_arg)
                if t_idx is None:
                    continue
                if t_idx not in current_by_idx:
                    console.print(f"[yellow]Title {t_idx} is not currently mapped.[/yellow]")
                    continue
                undo_stack.append((copy.deepcopy(current_by_idx), copy.deepcopy(labels_by_idx)))
                entry = current_by_idx[t_idx]
                ep_num = entry["episode_number"]
                new_end = None if entry.get("episode_end_number") is not None else (ep_num + 1)
                code, name, tmdb_ep_id = _resolve_tmdb_episode_meta(
                    ep_by_num, season_number, ep_num, new_end
                )
                entry["episode_end_number"] = new_end
                entry["episode_code"] = code
                entry["episode_name"] = name
                entry["tmdb_episode_id"] = tmdb_ep_id
                if not entry.get("is_composite"):
                    next_ep = (new_end + 1) if new_end is not None else (ep_num + 1)
                    _recascade_mappings(
                        current_by_idx,
                        after_title_idx=t_idx,
                        next_episode=next_ep,
                        season_number=season_number,
                        ep_by_num=ep_by_num,
                    )
                if new_end is not None:
                    console.print(f"[dim]Title {t_idx} -> {code} (combined 2-ep)[/dim]")
                else:
                    console.print(f"[dim]Title {t_idx} -> {code} (split to 1-ep)[/dim]")
                break

            m_dup = re.fullmatch(r"(?:m|dup|composite)(?:\s+(.*))?", action_low)
            if m_dup:
                if not current_by_idx:
                    console.print("[yellow]No mapped titles to mark as composite duplicate.[/yellow]")
                    continue
                raw_arg = (m_dup.group(1) or "").strip()
                if not raw_arg:
                    raw_arg = Prompt.ask(
                        "Title # to toggle as non-consuming combined duplicate",
                        default=str(min(current_by_idx)),
                    ).strip()
                t_idx = _parse_combine_title_idx(raw_arg, cmd="m")
                if t_idx is None:
                    continue
                if t_idx not in current_by_idx:
                    console.print(f"[yellow]Title {t_idx} is not currently mapped.[/yellow]")
                    continue
                undo_stack.append((copy.deepcopy(current_by_idx), copy.deepcopy(labels_by_idx)))
                entry = current_by_idx[t_idx]
                ep_num = entry["episode_number"]
                if not entry.get("is_composite"):
                    cur_end = entry.get("episode_end_number")
                    new_end = cur_end if (cur_end is not None and cur_end >= ep_num + 1) else (ep_num + 1)
                    code, name, tmdb_ep_id = _resolve_tmdb_episode_meta(
                        ep_by_num, season_number, ep_num, new_end
                    )
                    entry["episode_end_number"] = new_end
                    entry["episode_code"] = code
                    entry["episode_name"] = name
                    entry["tmdb_episode_id"] = tmdb_ep_id
                    entry["is_composite"] = True
                    entry["title_type"] = (
                        "play_all" if (new_end - ep_num + 1) >= 3 else "combined_episode"
                    )
                    _recascade_mappings(
                        current_by_idx,
                        after_title_idx=t_idx,
                        next_episode=ep_num,
                        season_number=season_number,
                        ep_by_num=ep_by_num,
                    )
                    console.print(
                        f"[dim]Title {t_idx} -> {code} \\[{entry['title_type']}] (non-consuming duplicate)[/dim]"
                    )
                else:
                    entry.pop("is_composite", None)
                    entry.pop("title_type", None)
                    cur_end = entry.get("episode_end_number")
                    next_ep = (cur_end + 1) if cur_end is not None else (ep_num + 1)
                    _recascade_mappings(
                        current_by_idx,
                        after_title_idx=t_idx,
                        next_episode=next_ep,
                        season_number=season_number,
                        ep_by_num=ep_by_num,
                    )
                    console.print(
                        f"[dim]Title {t_idx} -> {entry['episode_code']} (standard episode)[/dim]"
                    )
                break

            m_drop = re.fullmatch(r"[xd]\s+(.+)", action_low)
            if m_drop:
                drop_spec = m_drop.group(1).strip()
                tokens = [tok for tok in re.split(r"[\s,]+", drop_spec) if tok]
                drop_indices: list[int] = []
                parse_ok = True
                for tok in tokens:
                    if re.fullmatch(r"\d+", tok):
                        if tok.startswith("0") and len(tok) > 1:
                            stripped = tok.lstrip("0") or "0"
                            console.print(
                                f"[yellow]Ambiguous title index '{tok}' — enter 'x 0' or 'x {stripped}'.[/yellow]"
                            )
                            parse_ok = False
                            break
                        drop_indices.append(int(tok))
                    else:
                        m_range = re.fullmatch(r"(\d+)\s*-\s*(\d+)", tok)
                        if m_range:
                            r_start_raw, r_end_raw = m_range.group(1), m_range.group(2)
                            for r_tok in (r_start_raw, r_end_raw):
                                if r_tok.startswith("0") and len(r_tok) > 1:
                                    stripped = r_tok.lstrip("0") or "0"
                                    console.print(
                                        f"[yellow]Ambiguous title index '{r_tok}' — enter 'x 0' or 'x {stripped}'.[/yellow]"
                                    )
                                    parse_ok = False
                                    break
                            if not parse_ok:
                                break
                            r_start, r_end = int(r_start_raw), int(r_end_raw)
                            if r_end < r_start:
                                console.print(
                                    f"[yellow]Invalid title range '{tok}' — end must be >= start.[/yellow]"
                                )
                                parse_ok = False
                                break
                            drop_indices.extend(range(r_start, r_end + 1))
                        else:
                            console.print(f"[yellow]Invalid title index or range: {tok}[/yellow]")
                            parse_ok = False
                            break
                if not parse_ok:
                    continue
                target_indices = sorted(set(drop_indices))
                mapped_targets = [
                    idx
                    for idx in target_indices
                    if idx in current_by_idx or idx in labels_by_idx
                ]
                if not mapped_targets:
                    if len(target_indices) == 1:
                        console.print(
                            f"[yellow]Title {target_indices[0]} is not currently mapped or labeled.[/yellow]"
                        )
                    else:
                        console.print(
                            "[yellow]None of the specified titles are currently mapped or labeled.[/yellow]"
                        )
                    continue
                undo_stack.append((copy.deepcopy(current_by_idx), copy.deepcopy(labels_by_idx)))
                lowest_non_comp_idx: int | None = None
                lowest_non_comp_ep: int | None = None
                for idx in mapped_targets:
                    labels_by_idx.pop(idx, None)
                    dropped = current_by_idx.pop(idx, None)
                    if (
                        dropped is not None
                        and not dropped.get("is_composite")
                        and lowest_non_comp_idx is None
                    ):
                        lowest_non_comp_idx = idx
                        lowest_non_comp_ep = dropped["episode_number"]
                if lowest_non_comp_idx is not None and lowest_non_comp_ep is not None:
                    _recascade_mappings(
                        current_by_idx,
                        after_title_idx=lowest_non_comp_idx,
                        next_episode=lowest_non_comp_ep,
                        season_number=season_number,
                        ep_by_num=ep_by_num,
                    )
                break

            m_assign = re.fullmatch(r"(\d+)(?:\s*=\s*(.*)|\s+(\S.*))", action_low)
            if m_assign:
                raw_idx = m_assign.group(1)
                if raw_idx.startswith("0") and len(raw_idx) > 1:
                    stripped = raw_idx.lstrip("0") or "0"
                    console.print(
                        f"[yellow]Ambiguous title index '{raw_idx}' — enter '0=...' or '{stripped}=...'.[/yellow]"
                    )
                    continue
                t_idx = int(raw_idx)
                if t_idx not in title_by_idx:
                    console.print(f"[yellow]Unknown title #{t_idx}.[/yellow]")
                    continue
                ep_spec = (m_assign.group(2) if m_assign.group(2) is not None else m_assign.group(3)).strip()
                if not ep_spec:
                    console.print(
                        "[yellow]Specify an episode number, range, or 's' after '=' "
                        "(e.g. '0=1-2' or '0=s').[/yellow]"
                    )
                    continue
                if not _apply_title_ep_spec(t_idx, ep_spec):
                    console.print(
                        "[yellow]Enter a positive episode number (e.g. 0=1 or 0 1), "
                        "range (e.g. 0=1-2 or 0 1-2), or '0=s' / '0 s' to drop.[/yellow]"
                    )
                    continue
                break

            m_title = re.fullmatch(r"(?:t\s+)?(\d+)", action_low)
            if m_title:
                raw_idx = m_title.group(1)
                if raw_idx.startswith("0") and len(raw_idx) > 1:
                    stripped = raw_idx.lstrip("0") or "0"
                    console.print(
                        f"[yellow]Ambiguous title index '{raw_idx}' — enter '0' or '{stripped}'.[/yellow]"
                    )
                    continue
                t_idx = int(raw_idx)
                if t_idx not in title_by_idx:
                    console.print(f"[yellow]Unknown title #{t_idx}.[/yellow]")
                    continue
                t = title_by_idx[t_idx]
                existing = current_by_idx.get(t_idx)
                default_ep = (
                    f"{existing['episode_number']}-{existing['episode_end_number']}"
                    if existing is not None and existing.get("episode_end_number")
                    else (str(existing["episode_number"]) if existing is not None else "")
                )
                while True:
                    ep_raw = Prompt.ask(
                        f"Title {t_idx} ({_format_duration(t.duration_secs)}) episode # "
                        "(e.g. 1, 1-2, or 's' to skip)",
                        default=default_ep,
                    ).strip()
                    if _apply_title_ep_spec(t_idx, ep_raw):
                        break
                    console.print(
                        "[yellow]Enter a positive episode number (e.g. 1) or range (e.g. 1-2), or 's' to skip.[/yellow]"
                    )
                break

            console.print(
                "[yellow]Enter 'a' to accept, 'c #' to combine/split (e.g. 'c 0'), "
                "'m #' to mark combined duplicate, '#=1-2' to set range, 'x #' to drop, "
                "'#' to edit a title, 'u' undo, 'r' reset, 'e' edit all, 's' skip, or '?' for help.[/yellow]"
            )


def _prompt_title_labels(
    structure: NormalizedDiscStructure,
    *,
    console: Any,
) -> NormalizedDiscStructure:
    """Interactively label non-TMDB titles (extras, documentaries, etc.) on a disc."""
    from rich.prompt import Prompt

    if not structure.titles:
        return structure

    title_by_idx = {t.title_index: t for t in structure.titles}
    labels_by_idx: dict[int, dict[str, Any]] = {}
    undo_stack: list[dict[int, dict[str, Any]]] = []

    def _set_label(
        t_idx: int,
        raw_label: str,
        explicit_type: str | None = None,
    ) -> None:
        undo_stack.append(copy.deepcopy(labels_by_idx))
        if raw_label.strip().lower() in ("", "-", "clear", "none"):
            labels_by_idx.pop(t_idx, None)
            return
        if explicit_type is not None:
            t_type = normalize_title_type(explicit_type)
            name = raw_label.strip()[:200]
        else:
            t_type, name = _parse_inline_title_label(raw_label)
        labels_by_idx[t_idx] = {"display_name": name, "title_type": t_type}

    while True:
        _render_mappings_table(
            console,
            structure.titles,
            {},
            0,
            labels_by_idx=labels_by_idx,
            table_title="Disc Titles (Non-TMDB Labeling)",
            show_all_titles=False,
        )
        console.print(
            "[dim]Commands: \\[a] accept  \\[n # <name>] label title  "
            "\\[x #] clear label  \\[l] list all  \\[u] undo  "
            "\\[r] reset  \\[s] skip  \\[?] help[/dim]"
        )

        while True:
            action_raw = Prompt.ask(
                "Accept title labels, label Title #, or skip \\[a/n/x/l/u/r/s]",
                default="a",
            ).strip()
            action_low = action_raw.lower()

            if not action_low or action_low == "a":
                return _apply_episode_mappings(structure, {}, labels_by_index=labels_by_idx)
            if action_low in ("s", "skip"):
                return structure
            if action_low in ("?", "h", "help"):
                console.print(
                    "[dim]Examples:\n"
                    "  a         accept current title labels\n"
                    "  n 0 Name  label Title 0 as an extra (or 'n 0 doc: Making Of', 'n 0' interactive, 'n 0 -' clear)\n"
                    "  x 0       clear label on Title 0 (supports multiple: 'x 0 2', 'x 0-2')\n"
                    "  l         list all disc titles (including short titles)\n"
                    "  u / r     undo last change / reset all labels\n"
                    "  s         skip title labeling[/dim]"
                )
                continue
            if action_low in ("l", "list"):
                _render_mappings_table(
                    console,
                    structure.titles,
                    {},
                    0,
                    labels_by_idx=labels_by_idx,
                    table_title="Disc Titles (Non-TMDB Labeling)",
                    show_all_titles=True,
                )
                continue
            if action_low in ("u", "undo"):
                if not undo_stack:
                    console.print("[yellow]Nothing to undo.[/yellow]")
                    continue
                labels_by_idx = undo_stack.pop()
                console.print("[dim]Undid last change.[/dim]")
                break
            if action_low in ("r", "reset"):
                undo_stack.append(copy.deepcopy(labels_by_idx))
                labels_by_idx = {}
                console.print("[dim]Reset all title labels.[/dim]")
                break

            m_name = re.fullmatch(
                r"(?:n|name|label|extra)(?:\s+(\d+)(?:\s+(.*))?)?",
                action_raw,
                re.IGNORECASE,
            )
            if m_name:
                raw_idx = m_name.group(1)
                if raw_idx is None:
                    raw_idx = Prompt.ask("Title # to label as extra / non-TMDB").strip()
                    if not re.fullmatch(r"\d+", raw_idx):
                        console.print(f"[yellow]Invalid title index: {raw_idx}[/yellow]")
                        continue
                if raw_idx.startswith("0") and len(raw_idx) > 1:
                    stripped = raw_idx.lstrip("0") or "0"
                    console.print(
                        f"[yellow]Ambiguous title index '{raw_idx}' — enter 'n 0' or 'n {stripped}'.[/yellow]"
                    )
                    continue
                t_idx = int(raw_idx)
                if t_idx not in title_by_idx:
                    console.print(f"[yellow]Unknown title #{t_idx}.[/yellow]")
                    continue
                inline_text = (m_name.group(2) or "").strip()
                if inline_text:
                    _set_label(t_idx, inline_text)
                else:
                    existing_lbl = labels_by_idx.get(t_idx) or {}
                    existing_name = (
                        existing_lbl.get("display_name")
                        or title_by_idx[t_idx].display_name
                        or ""
                    )
                    existing_type = existing_lbl.get("title_type") or "extra"
                    name_raw = Prompt.ask(
                        f"Label/name for Title {t_idx} ({_format_duration(title_by_idx[t_idx].duration_secs)}) ('-' to clear)",
                        default=existing_name,
                    ).strip()
                    if not name_raw or name_raw.lower() in ("-", "clear", "none"):
                        _set_label(t_idx, "-")
                    else:
                        type_raw = Prompt.ask(
                            "Title type (extra/documentary/featurette/commentary/deleted_scenes/interview/behind_the_scenes/trailer/menu/special)",
                            default=existing_type,
                        ).strip()
                        _set_label(t_idx, name_raw, explicit_type=type_raw)
                break

            m_drop = re.fullmatch(r"[xd]\s+(.+)", action_low)
            if m_drop:
                drop_spec = m_drop.group(1).strip()
                tokens = [tok for tok in re.split(r"[\s,]+", drop_spec) if tok]
                drop_indices: list[int] = []
                parse_ok = True
                for tok in tokens:
                    if re.fullmatch(r"\d+", tok):
                        drop_indices.append(int(tok))
                    else:
                        m_range = re.fullmatch(r"(\d+)\s*-\s*(\d+)", tok)
                        if m_range:
                            r_start, r_end = int(m_range.group(1)), int(m_range.group(2))
                            if r_end < r_start:
                                parse_ok = False
                                break
                            drop_indices.extend(range(r_start, r_end + 1))
                        else:
                            parse_ok = False
                            break
                if not parse_ok:
                    console.print(f"[yellow]Invalid title index or range: {drop_spec}[/yellow]")
                    continue
                targets = [idx for idx in sorted(set(drop_indices)) if idx in labels_by_idx]
                if not targets:
                    console.print("[yellow]None of the specified titles are currently labeled.[/yellow]")
                    continue
                undo_stack.append(copy.deepcopy(labels_by_idx))
                for idx in targets:
                    labels_by_idx.pop(idx, None)
                break

            console.print(
                "[yellow]Enter 'a' to accept, 'n # <name>' to label a title, 'x #' to clear, 'l' to list all, 'u' undo, 'r' reset, 's' skip, or '?' for help.[/yellow]"
            )


def _run_wizard_with_context(
    disc: Any,
    client: OVIDClient,
    *,
    region: str | None = None,
    console: Any | None = None,
    tv_layout: SeriesLayoutPrefs | None = None,
    label_titles: bool = False,
) -> tuple[dict[str, Any], WizardSessionContext]:
    """Interactive TMDB + edition + disc-set submission wizard returning (submitted, context)."""
    import requests
    from rich.console import Console
    from rich.prompt import IntPrompt, Prompt

    from ovid.cli import _disc_identity_set, _tmdb_search_flow
    from ovid.tmdb import get_movie, get_tv, search_movies

    con = console or Console()
    from ovid.bd_disc import BDDisc as _BDDisc

    is_bd = isinstance(disc, _BDDisc)
    disc_side: int | None = None
    aspect_ratio: str | None = None
    is_dvd_audio_hybrid = not is_bd and getattr(disc, "has_audio_ts", False) is True
    raw_vol_label = getattr(disc, "volume_label", None)
    volume_label = (
        raw_vol_label.strip()
        if isinstance(raw_vol_label, str) and raw_vol_label.strip()
        else None
    )
    con.print(f"\n[bold]Disc fingerprint:[/bold] {disc.fingerprint}")
    if is_bd:
        fmt_label = "UHD" if disc.format_type == "uhd" else "Blu-ray"
        con.print(f"  Format: {fmt_label}  ·  Tier: {disc.tier}  ·  Playlists: {len(disc.playlists)}")
    else:
        disc_side, aspect_ratio = _dvd_side_and_aspect(disc)
        hint = _format_dvd_side_aspect(disc_side, aspect_ratio)
        summary = f"  VTS count: {disc.vts_count}  ·  Title count: {disc.title_count}"
        if hint:
            summary += f"  ·  {hint}"
        if is_dvd_audio_hybrid:
            summary += "  ·  DVD-Audio hybrid"
        if volume_label:
            summary += f"  ·  Volume: {volume_label}"
        con.print(summary)

    tmdb_id: int | None = None
    imdb_id = ""
    title = ""
    year = ""

    search_hint = None if is_bd else extract_volume_title_hint(volume_label)
    selected_media_type = "movie"
    results = (
        _tmdb_search_flow(con, search_movies, default_query=search_hint)
        if search_hint
        else _tmdb_search_flow(con, search_movies)
    )
    if results is not None:
        tmdb_id = results["id"]
        title = results["title"]
        year = results["year"]
        selected_media_type = results.get("media_type", "movie")
        try:
            details = get_tv(tmdb_id) if selected_media_type == "tv" else get_movie(tmdb_id)
            if details:
                imdb_id = details.get("imdb_id", "")
        except requests.RequestException as exc:
            con.print(f"[yellow]Could not fetch TMDB details ({exc}); continuing without IMDb ID.[/yellow]")
    else:
        title = (
            Prompt.ask("\nMovie title", default=search_hint)
            if search_hint
            else Prompt.ask("\nMovie title")
        )
        year = Prompt.ask("Release year")

    vol_season, vol_disc = extract_volume_label_hints(getattr(disc, "volume_label", None))

    default_content_type = (
        "special"
        if is_dvd_audio_hybrid
        else ("tv_series" if selected_media_type == "tv" else "movie")
    )
    content_type = Prompt.ask(
        "Content type",
        choices=["movie", "tv_series", "special"],
        default=default_content_type,
    )

    chosen_upfront_season: int | None = None
    tv_complete_selected = False
    if content_type == "tv_series":
        season_default = str(vol_season) if vol_season is not None else ""
        while True:
            season_raw = Prompt.ask(
                "Season (e.g. 5, 'complete', or blank to skip)",
                default=season_default,
            ).strip()
            low_season = season_raw.lower()
            if not season_raw or low_season in ("s", "skip"):
                break
            if low_season in ("complete", "complete series"):
                tv_complete_selected = True
                break
            parsed_season = parse_season_number(season_raw)
            if parsed_season is not None and parsed_season >= 0:
                chosen_upfront_season = parsed_season
                break
            con.print(
                "[yellow]Enter a season number (e.g. 1, 5, 'Season 5'), 'complete', or leave blank.[/yellow]"
            )

    suggested_edition = "" if is_bd else _suggested_flipper_edition(disc_side, aspect_ratio)
    if suggested_edition:
        con.print(
            "[dim]Flipper disc Side B detected — suggested edition pre-filled "
            "(press Enter to accept).[/dim]"
        )
    elif is_dvd_audio_hybrid:
        suggested_edition = "DVD-Audio"
        con.print(
            "[dim]Hybrid DVD-Audio disc detected — defaulting to special / DVD-Audio.[/dim]"
        )
    elif content_type == "tv_series":
        if chosen_upfront_season is not None:
            suggested_edition = canonical_season_label(chosen_upfront_season)
        elif tv_complete_selected:
            suggested_edition = "Complete Series"

    raw_edition = Prompt.ask("Edition name (blank for standard)", default=suggested_edition)
    edition_name = (
        format_tv_edition_name(raw_edition, chosen_upfront_season)
        if content_type == "tv_series"
        else raw_edition
    )
    total_discs = IntPrompt.ask("Total discs", default=1)

    disc_set_id = None
    existing_slots: set[int] = set()
    inferred_season: int | None = None
    inferred_next_ep: int = 1
    default_disc_number = vol_disc if vol_disc is not None else 1

    def _run_set_selection(
        initial_results: dict[str, Any] | None,
        *,
        allow_no_match_create: bool,
        filter_initial: bool = True,
    ) -> None:
        nonlocal disc_set_id, total_discs, existing_slots, inferred_season, inferred_next_ep, default_disc_number
        set_results = initial_results
        if filter_initial and set_results and set_results.get("results"):
            filtered = filter_matching_sets(
                set_results["results"],
                requested_season=chosen_upfront_season,
                requested_edition=edition_name,
            )
            set_results = {**set_results, "results": filtered}
        while True:
            if set_results and set_results.get("results"):
                con.print("[bold]Matching sets:[/bold]")
                for i, s in enumerate(set_results["results"], 1):
                    rel_title = s.get("release_title")
                    edition = s.get("edition_name") or "No edition"
                    label = f"{rel_title} — {edition}" if rel_title else edition
                    discs_list = s.get("discs", [])
                    disc_count = len(discs_list)
                    total = s.get("total_discs", 0)
                    slot_nums = sorted(
                        d["disc_number"] for d in discs_list if isinstance(d.get("disc_number"), int)
                    )
                    slots_str = f": discs {', '.join(str(n) for n in slot_nums)}" if slot_nums else ""
                    con.print(f"  {i}. {label} ({disc_count}/{total} discs linked{slots_str})")
                raw_choice = str(
                    click.prompt(
                        "Select set number (0 to create new, 's' to search again)",
                        default="0",
                    )
                ).strip().lower()
                if raw_choice in ("s", "search"):
                    search_query = click.prompt(
                        "Search for existing set (release title or edition)", default=title
                    )
                    set_results = client.search_sets(search_query) if search_query.strip() else None
                    continue
                try:
                    choice = int(raw_choice)
                except ValueError:
                    con.print("[yellow]Enter a set number, 0, or 's'.[/yellow]")
                    continue
                if 1 <= choice <= len(set_results["results"]):
                    selected = set_results["results"][choice - 1]
                    disc_set_id = selected["id"]
                    total_discs = max(total_discs, selected.get("total_discs", total_discs))
                    discs_list = selected.get("discs", [])
                    existing_slots = {
                        d["disc_number"] for d in discs_list if isinstance(d.get("disc_number"), int)
                    }
                    if existing_slots:
                        imported_str = ", ".join(f"Disc {n}" for n in sorted(existing_slots))
                        con.print(f"[dim]Imported so far: {imported_str}[/dim]")
                        missing = [n for n in range(1, total_discs + 1) if n not in existing_slots]
                        if missing:
                            default_disc_number = missing[0]
                    inferred_season, inferred_next_ep = _infer_season_and_next_ep(discs_list)
                break
            if allow_no_match_create:
                con.print("[dim]No open matching set found — a new multi-disc set will be created automatically.[/dim]")
            else:
                con.print("[dim]No matching sets found.[/dim]")
            break

    if total_discs > 1:
        initial_results = client.search_sets(title) if title.strip() else None
        _run_set_selection(initial_results, allow_no_match_create=True, filter_initial=True)
    elif click.confirm("Part of a multi-disc set?", default=False):
        search_query = click.prompt("Search for existing set (release title or edition)", default=title)
        initial_results = client.search_sets(search_query) if search_query.strip() else None
        _run_set_selection(initial_results, allow_no_match_create=False, filter_initial=False)
        if disc_set_id is None and click.confirm("Create a new set?", default=True):
            if total_discs <= 1:
                total_discs = click.prompt("Total discs in set", type=int, default=2)
            con.print("[dim]A new multi-disc set will be created automatically when this disc is submitted.[/dim]")

    disc_number = IntPrompt.ask("Disc number", default=default_disc_number)

    year_int: int | None = None
    if year:
        try:
            year_int = int(year)
        except ValueError:
            year_int = None

    identity_set = _disc_identity_set(disc)
    metadata = ContributorMetadata(
        title=title,
        year=year_int,
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        edition_name=edition_name or None,
        disc_number=disc_number,
        total_discs=total_discs,
        content_type=content_type,
    )
    structure = normalize_disc_structure(disc, region_code=region)
    episodes_cache: dict[int, list[dict[str, Any]]] = {}
    default_season_for_ep = (
        chosen_upfront_season if chosen_upfront_season is not None else inferred_season
    )
    chosen_season: int | None = default_season_for_ep
    next_ep: int = inferred_next_ep
    layout_state: dict[str, Any] = {}
    if content_type == "tv_series":
        structure, chosen_season, next_ep = _prompt_tv_episode_mappings(
            structure,
            tmdb_id=tmdb_id,
            console=con,
            default_season=default_season_for_ep,
            default_starting_episode=inferred_next_ep,
            episodes_cache=episodes_cache,
            layout_prefs=tv_layout,
            confirm_layout_prefs=False,
            layout_state_out=layout_state,
        )
    elif label_titles:
        structure = _prompt_title_labels(structure, console=con)
    payload = build_submit_payload(
        structure,
        metadata,
        identity_set,
    )
    if disc_set_id:
        payload["disc_set_id"] = disc_set_id

    if tv_layout is not None and not tv_layout.is_empty():
        ctx_layout_prefs: SeriesLayoutPrefs | None = tv_layout
        ctx_layout_confirmed = True
    else:
        ctx_layout_prefs = layout_state.get("prefs")
        ctx_layout_confirmed = False

    return client.submit(payload), WizardSessionContext(
        metadata=metadata,
        disc_set_id=disc_set_id,
        season_number=chosen_season,
        next_starting_episode=next_ep,
        tmdb_episodes_cache=episodes_cache,
        existing_slots=existing_slots,
        layout_prefs=ctx_layout_prefs,
        layout_prefs_confirmed=ctx_layout_confirmed,
    )


def run_wizard(
    disc: Any,
    client: OVIDClient,
    *,
    region: str | None = None,
    console: Any | None = None,
    tv_layout: SeriesLayoutPrefs | None = None,
    label_titles: bool = False,
) -> dict[str, Any]:
    """Interactive TMDB + edition + disc-set submission wizard shared by `submit` and `scan --wizard`."""
    submitted, _ = _run_wizard_with_context(
        disc,
        client,
        region=region,
        console=console,
        tv_layout=tv_layout,
        label_titles=label_titles,
    )
    return submitted


def _prompt_disc_slot(
    expected_disc: int,
    total_discs: int,
    imported_slots: set[int],
    console: Any,
) -> int | str:
    """Confirm the expected disc number or let the user override, skip, or stop."""
    while True:
        answer = click.prompt(
            f"Is this Disc {expected_disc}? [y/n/# to change]",
            default="y",
        ).strip().lower()

        if answer in ("y", "yes", ""):
            return expected_disc
        if answer in ("s", "skip"):
            return "skip"
        if answer in ("q", "quit"):
            return "stop"
        if answer.isdigit():
            chosen = int(answer)
            if 1 <= chosen <= total_discs and chosen not in imported_slots:
                return chosen
            console.print(
                f"[yellow]Choose an unimported disc number between 1 and {total_discs}.[/yellow]"
            )
            continue
        if answer in ("n", "no"):
            while True:
                choice = click.prompt(
                    f"Enter disc number (1-{total_discs}), 's' to skip this disc, or 'q' to stop",
                    default="s",
                ).strip().lower()
                if choice in ("s", "skip"):
                    return "skip"
                if choice in ("q", "quit"):
                    return "stop"
                if choice.isdigit():
                    chosen = int(choice)
                    if 1 <= chosen <= total_discs and chosen not in imported_slots:
                        return chosen
                console.print(
                    f"[yellow]Enter an unimported disc number (1-{total_discs}), 's', or 'q'.[/yellow]"
                )
            continue

        console.print("[yellow]Please enter 'y', 'n', a disc number, 's' to skip, or 'q' to stop.[/yellow]")


def run_multidisc_wizard_followup(
    first_outcome: ScanOutcome,
    ctx: WizardSessionContext,
    client: OVIDClient,
    *,
    first_handle: MountHandle | None,
    drive: str | None = None,
    region: str | None = None,
    eject: bool = False,
    no_eject: bool = False,
    progress_cb: Callable[[str], None] | None = None,
    console: Any | None = None,
) -> list[ScanOutcome]:
    """Eject and sequentially import remaining discs in a multi-disc set."""
    import requests
    from rich.console import Console

    con = console or Console()
    web_base = os.environ.get("OVID_WEB_URL", DEFAULT_WEB_URL).rstrip("/")

    def _emit(msg: str) -> None:
        if progress_cb is not None:
            progress_cb(msg)

    disc_set_id = ctx.disc_set_id
    if not disc_set_id:
        looked = client.lookup(first_outcome.fingerprint)
        if looked and isinstance(looked.get("disc_set"), dict):
            disc_set_id = looked["disc_set"].get("id")

    total_discs = ctx.metadata.total_discs
    imported_slots: set[int] = set(ctx.existing_slots) | {ctx.metadata.disc_number}
    current_season: int | None = ctx.season_number
    current_next_ep: int = ctx.next_starting_episode
    episodes_cache: dict[int, list[dict[str, Any]]] = dict(ctx.tmdb_episodes_cache)
    current_layout_prefs: SeriesLayoutPrefs | None = ctx.layout_prefs
    layout_confirmed: bool = ctx.layout_prefs_confirmed
    outcomes: list[ScanOutcome] = [first_outcome]

    con.print(
        f"[green]✓[/green] Submitted {first_outcome.fingerprint} ({first_outcome.format}) "
        f"— {len(imported_slots)} of {total_discs} imported"
    )
    if first_outcome.url:
        con.print(f"Entry: {first_outcome.url}")
    if disc_set_id:
        con.print(f"Set: {web_base}/set/{disc_set_id}")

    if first_handle is not None:
        unmount_and_eject(first_handle, eject=not no_eject)
    elif not no_eject:
        eject_device(drive)

    while len(imported_slots) < total_discs:
        next_disc = min(n for n in range(1, total_discs + 1) if n not in imported_slots)
        con.print(
            f"\n[bold]{len(imported_slots)} of {total_discs} imported[/bold] "
            f"— insert next disc in sequence (Disc {next_disc})."
        )
        ready = click.prompt(
            "Press Enter when the next disc is inserted (or 'q' to finish)",
            default="",
            show_default=False,
        ).strip().lower()
        if ready in ("q", "quit", "n", "no"):
            break

        next_handle: MountHandle | None = None
        target_dev: str | None = drive
        try:
            _emit("Detecting optical drive...")
            target_dev = select_drive(explicit_drive=drive, wait=True)
            _emit(f"Mounting {target_dev}...")
            next_handle = mount_device(target_dev)
            _emit(f"Reading disc structure from {next_handle.read_path}...")
            disc = _open_disc_for_scan(next_handle.read_path)
        except ScanError as exc:
            con.print(f"[red]{exc.message}[/red]")
            if exc.fix:
                con.print(f"[dim]Fix: {exc.fix}[/dim]")
            action = click.prompt(
                "Retry, skip this disc, or stop? [r/s/q]",
                default="s",
            ).strip().lower()
            if action in ("q", "quit"):
                if next_handle is not None:
                    unmount_and_eject(next_handle, eject=not no_eject)
                break
            if action in ("r", "retry"):
                if next_handle is not None:
                    unmount_and_eject(next_handle, eject=False)
                continue
            if next_handle is not None:
                unmount_and_eject(next_handle, eject=True)
            else:
                eject_device(target_dev or drive)
            continue

        try:
            structure = normalize_disc_structure(disc, region_code=region)
            identity_set: DiscIdentitySet | None = getattr(disc, "_identity_set", None)
            primary_fp = identity_set.primary.fingerprint if identity_set is not None else structure.fingerprint
            hint = _format_dvd_side_aspect(structure.disc_side, structure.aspect_ratio)
            fmt_detail = f"{structure.format} · {hint}" if hint else structure.format
            con.print(f"Detected [bold]{primary_fp}[/bold] ({fmt_detail})")

            slot = _prompt_disc_slot(next_disc, total_discs, imported_slots, con)
            if slot == "skip":
                unmount_and_eject(next_handle, eject=True)
                next_handle = None
                continue
            if slot == "stop":
                unmount_and_eject(next_handle, eject=eject)
                next_handle = None
                break

            slot_num = int(slot)
            _emit(f"Looking up fingerprint {primary_fp}...")
            existing = client.lookup(primary_fp)
            if existing is not None:
                existing_set_id = (existing.get("disc_set") or {}).get("id")
                if disc_set_id and existing_set_id != disc_set_id:
                    try:
                        client.patch_set(
                            disc_set_id,
                            add_disc_fingerprint=primary_fp,
                            disc_number=slot_num,
                        )
                        con.print(
                            f"[green]✓[/green] Linked existing disc {primary_fp} ({structure.format}) as Disc {slot_num}"
                        )
                    except click.ClickException as exc:
                        con.print(f"[red]{exc.message}[/red]")
                        if click.confirm("Continue with remaining discs?", default=True):
                            unmount_and_eject(next_handle, eject=True)
                            next_handle = None
                            continue
                        unmount_and_eject(next_handle, eject=not no_eject)
                        next_handle = None
                        break
                else:
                    con.print(f"[cyan]Already in OVID:[/cyan] {primary_fp} ({structure.format})")
                imported_slots.add(slot_num)
                outcomes.append(
                    ScanOutcome(
                        status="known",
                        fingerprint=primary_fp,
                        format=structure.format,
                        disc=existing,
                        url=f"{web_base}/disc/{primary_fp}",
                    )
                )
            else:
                if ctx.metadata.content_type == "tv_series":
                    layout_state: dict[str, Any] = {}
                    should_confirm = (
                        current_layout_prefs is not None
                        and not current_layout_prefs.is_empty()
                        and not layout_confirmed
                    )
                    structure, current_season, current_next_ep = _prompt_tv_episode_mappings(
                        structure,
                        tmdb_id=ctx.metadata.tmdb_id,
                        console=con,
                        default_season=current_season,
                        default_starting_episode=current_next_ep,
                        episodes_cache=episodes_cache,
                        layout_prefs=current_layout_prefs,
                        confirm_layout_prefs=should_confirm,
                        layout_state_out=layout_state,
                    )
                    if "confirmed" in layout_state:
                        layout_confirmed = bool(layout_state["confirmed"])
                        current_layout_prefs = layout_state.get("prefs")
                    elif "prefs" in layout_state and current_layout_prefs is None:
                        current_layout_prefs = layout_state["prefs"]
                payload = build_submit_payload(
                    structure,
                    ContributorMetadata(
                        title=ctx.metadata.title,
                        year=ctx.metadata.year,
                        tmdb_id=ctx.metadata.tmdb_id,
                        imdb_id=ctx.metadata.imdb_id,
                        edition_name=ctx.metadata.edition_name,
                        disc_number=slot_num,
                        total_discs=total_discs,
                        content_type=ctx.metadata.content_type,
                    ),
                    identity_set,
                )
                if disc_set_id:
                    payload["disc_set_id"] = disc_set_id

                try:
                    _emit(f"Submitting {primary_fp}...")
                    submitted = client.submit(payload)
                except click.ClickException as exc:
                    con.print(f"[red]{exc.message}[/red]")
                    if click.confirm("Continue with remaining discs?", default=True):
                        unmount_and_eject(next_handle, eject=True)
                        next_handle = None
                        continue
                    unmount_and_eject(next_handle, eject=not no_eject)
                    next_handle = None
                    break

                imported_slots.add(slot_num)
                disc_url = f"{web_base}/disc/{primary_fp}"
                outcomes.append(
                    ScanOutcome(
                        status="miss_submitted",
                        fingerprint=primary_fp,
                        format=structure.format,
                        payload=payload,
                        submitted=submitted,
                        url=disc_url,
                    )
                )
                con.print(
                    f"[green]✓[/green] Submitted {primary_fp} ({structure.format}) "
                    f"— {len(imported_slots)} of {total_discs} imported"
                )
                con.print(f"Entry: {disc_url}")

            unmount_and_eject(next_handle, eject=not no_eject)
            next_handle = None
        finally:
            if next_handle is not None:
                unmount_and_eject(next_handle, eject=False)

    con.print(
        f"\n[bold]Multi-disc import complete:[/bold] {len(imported_slots)} of {total_discs} discs imported."
    )
    if disc_set_id:
        con.print(f"Set: {web_base}/set/{disc_set_id}")
    return outcomes


def run_scan(
    source: str | None,
    client: OVIDClient,
    *,
    dry_run: bool = False,
    region: str | None = None,
    wait: bool = False,
    drive: str | None = None,
    eject: bool = False,
    no_eject: bool = False,
    wizard: bool = False,
    progress_cb: Callable[[str], None] | None = None,
    tv_layout: SeriesLayoutPrefs | None = None,
    label_titles: bool = False,
) -> ScanOutcome:
    """Scan a disc source (folder, ISO, or optical drive), lookup, and submit on miss."""
    def _emit(msg: str) -> None:
        if progress_cb is not None:
            progress_cb(msg)

    handle: MountHandle | None = None
    if source is None or drive is not None or is_block_device(source):
        _emit("Detecting optical drive...")
        target_dev = select_drive(explicit_drive=drive or source, wait=wait)
        _emit(f"Mounting {target_dev}...")
        handle = mount_device(target_dev)
        read_path = handle.read_path
    else:
        read_path = source

    success = False
    try:
        _emit(f"Reading disc structure from {read_path}...")
        disc = _open_disc_for_scan(read_path)
        structure = normalize_disc_structure(disc, region_code=region)
        identity_set: DiscIdentitySet | None = getattr(disc, "_identity_set", None)
        primary_fp = identity_set.primary.fingerprint if identity_set is not None else structure.fingerprint
        web_base = os.environ.get("OVID_WEB_URL", DEFAULT_WEB_URL).rstrip("/")

        _emit(f"Looking up fingerprint {primary_fp}...")
        existing = client.lookup(primary_fp)
        if existing is not None:
            success = True
            return ScanOutcome(
                status="known",
                fingerprint=primary_fp,
                format=structure.format,
                disc=existing,
                url=f"{web_base}/disc/{primary_fp}",
            )

        # Auto-mode payload: use disc_label as provisional title when present;
        # otherwise register fingerprint-only via POST /v1/disc/register (D-29).
        label = (structure.disc_label or "").strip()
        payload = build_submit_payload(
            structure,
            ContributorMetadata(
                title=label,
                year=None,
                tmdb_id=None,
                imdb_id="",
                edition_name=None,
                disc_number=1,
                total_discs=1,
            ),
            identity_set,
        )

        if dry_run:
            success = True
            return ScanOutcome(
                status="dry_run",
                fingerprint=primary_fp,
                format=structure.format,
                payload=payload,
            )

        if not client.token:
            success = True
            return ScanOutcome(
                status="pending_login",
                fingerprint=primary_fp,
                format=structure.format,
                payload=payload,
            )

        wizard_ctx: WizardSessionContext | None = None
        if wizard:
            submitted, wizard_ctx = _run_wizard_with_context(
                disc,
                client,
                region=region,
                tv_layout=tv_layout,
                label_titles=label_titles,
            )
        elif label:
            _emit(f"Submitting {primary_fp}...")
            submitted = client.submit(payload)
        else:
            register_payload: dict[str, Any] = {
                "fingerprint": payload["fingerprint"],
                "format": payload["format"],
            }
            if payload.get("fingerprint_aliases"):
                register_payload["fingerprint_aliases"] = payload["fingerprint_aliases"]
            if payload.get("disc_label"):
                register_payload["disc_label"] = payload["disc_label"]
            _emit(f"Registering {primary_fp}...")
            submitted = client.register(register_payload)

        first_outcome = ScanOutcome(
            status="miss_submitted",
            fingerprint=primary_fp,
            format=structure.format,
            payload=payload,
            submitted=submitted,
            url=f"{web_base}/disc/{primary_fp}",
        )
        if wizard and wizard_ctx is not None and wizard_ctx.metadata.total_discs > 1 and handle is not None:
            first_handle = handle
            handle = None
            outcomes = run_multidisc_wizard_followup(
                first_outcome,
                wizard_ctx,
                client,
                first_handle=first_handle,
                drive=drive,
                region=region,
                eject=eject,
                no_eject=no_eject,
                progress_cb=progress_cb,
            )
            success = True
            return ScanOutcome(
                status="miss_submitted",
                fingerprint=primary_fp,
                format=structure.format,
                payload=payload,
                submitted=submitted,
                url=first_outcome.url,
                set_outcomes=outcomes,
            )

        success = True
        return first_outcome
    finally:
        # D-10 cleanup policy: unmount/eject only on success; leave mount on failure for debugging
        if handle is not None and success:
            should_eject = (eject or (wizard and not dry_run)) and not no_eject
            if should_eject and handle.device:
                _emit("Ejecting optical drive...")
            unmount_and_eject(handle, eject=should_eject)


def walk_sources(root: str, *, recursive: bool = True) -> list[str]:
    """Return sorted ISO files and disc folder roots (VIDEO_TS/BDMV) under *root*."""
    sources: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        filenames.sort()
        upper_dirs = {d.upper(): d for d in dirnames}
        if "VIDEO_TS" in upper_dirs or "BDMV" in upper_dirs:
            sources.append(dirpath)
            dirnames[:] = []  # don't descend inside a disc root
            continue
        for fname in filenames:
            if fname.lower().endswith(".iso"):
                sources.append(os.path.join(dirpath, fname))
        if not recursive:
            dirnames[:] = []
    return sorted(sources)


@dataclass
class BatchSummary:
    total: int = 0
    known: int = 0
    submitted: int = 0
    pending_login: int = 0
    dry_run: int = 0
    deduped: int = 0
    failed: int = 0
    results: list[dict[str, Any]] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return EXIT_BATCH_HAD_FAILURES if self.failed > 0 else EXIT_OK


def run_batch(
    root: str,
    client: OVIDClient,
    *,
    recursive: bool = True,
    dry_run: bool = False,
    region: str | None = None,
    progress_cb: Callable[[str, dict[str, Any]], None] | None = None,
) -> BatchSummary:
    """Sequentially scan all sources under *root*, deduping in-run and never aborting on single errors."""
    sources = walk_sources(root, recursive=recursive)
    summary = BatchSummary(total=len(sources))
    seen_fps: set[str] = set()

    for src in sources:
        try:
            outcome = run_scan(src, client, dry_run=dry_run, region=region)
            if outcome.fingerprint in seen_fps:
                summary.deduped += 1
                item = {"source": src, "ok": True, "status": "deduped", "fingerprint": outcome.fingerprint}
            else:
                seen_fps.add(outcome.fingerprint)
                if outcome.status == "known":
                    summary.known += 1
                elif outcome.status == "miss_submitted":
                    summary.submitted += 1
                elif outcome.status == "pending_login":
                    summary.pending_login += 1
                elif outcome.status == "dry_run":
                    summary.dry_run += 1
                item = {"source": src, **outcome.to_dict()}
        except ScanError as exc:
            summary.failed += 1
            item = {"source": src, **error_envelope(exc.error_class, exc.message, exc.fix), "exit_code": exc.exit_code}
        except click.ClickException as exc:
            summary.failed += 1
            item = {"source": src, **error_envelope("api_error", exc.message, ""), "exit_code": 1}

        summary.results.append(item)
        if progress_cb is not None:
            progress_cb(src, item)

    return summary
