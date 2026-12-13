"""Format-neutral disc structure projection."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ovid.disc_identity import DiscIdentitySet
from ovid.ifo_parser import VMGInfo, main_feature_aspect_ratio


@dataclass(frozen=True)
class NormalizedTrack:
    """Format-neutral audio or subtitle track."""

    track_index: int
    language_code: str | None
    codec: str | None = None
    channels: int | None = None
    is_default: bool = False


@dataclass(frozen=True)
class NormalizedChapter:
    """Format-neutral chapter."""

    chapter_index: int
    name: str | None = None
    start_time_secs: int | None = None


@dataclass(frozen=True)
class NormalizedTitle:
    """Format-neutral playable title or playlist."""

    title_index: int
    duration_secs: int | float | None
    chapter_count: int | None
    is_main_feature: bool
    title_type: str | None = None
    display_name: str | None = None
    season_number: int | None = None
    episode_number: int | None = None
    episode_end_number: int | None = None
    episode_name: str | None = None
    tmdb_episode_id: int | None = None
    audio_tracks: list[NormalizedTrack] = field(default_factory=list)
    subtitle_tracks: list[NormalizedTrack] = field(default_factory=list)
    chapters: list[NormalizedChapter] = field(default_factory=list)
    clip_names: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class NormalizedDiscStructure:
    """Format-neutral structure for a fingerprinted physical disc."""

    fingerprint: str
    format: str
    source_type: str
    titles: list[NormalizedTitle]
    tier: int | None = None
    legacy_structure: dict[str, Any] = field(default_factory=dict)
    # Disc-printed name from bdmt_*.xml (IN-01); maps to the API's
    # Disc.disc_label column. None for DVDs and BDs without readable bdmt.
    disc_label: str | None = None
    # Region code the bdmt variant was selected with (IN-02); maps to the
    # API's Disc.region_code column. None when no --region was given.
    region_code: str | None = None
    disc_side: int | None = None
    aspect_ratio: str | None = None
    is_dvd_audio_hybrid: bool = False


def normalize_disc_structure(
    disc: Any, region_code: str | None = None
) -> NormalizedDiscStructure:
    """Project a DVD ``Disc`` or Blu-ray ``BDDisc`` to normalized structure.

    ``region_code`` (A/B/C) selects the bdmt language variant for Blu-rays
    (D-09); ignored for DVDs.
    """
    from ovid.bd_disc import BDDisc

    if isinstance(disc, BDDisc):
        return normalize_bd_disc(disc, region_code=region_code)
    return normalize_dvd_disc(disc)


def normalize_dvd_disc(disc: Any) -> NormalizedDiscStructure:
    """Project a DVD disc to normalized structure."""
    titles: list[NormalizedTitle] = []
    title_index = 0
    first_title = True
    vts_list = []

    for vts in disc._vts_list:
        audio_tracks = [
            NormalizedTrack(
                track_index=index,
                language_code=stream.language,
                codec=stream.codec,
                channels=stream.channels,
            )
            for index, stream in enumerate(vts.audio_streams)
        ]
        subtitle_tracks = [
            NormalizedTrack(
                track_index=index,
                language_code=stream.language,
            )
            for index, stream in enumerate(vts.subtitle_streams)
        ]

        pgcs = []
        for pgc in vts.pgc_list:
            pgcs.append({
                "duration_seconds": pgc.duration_seconds,
                "chapter_count": pgc.chapter_count,
            })
            chapters = [
                NormalizedChapter(
                    chapter_index=i + 1,
                    name=None,
                    start_time_secs=int(round(t)),
                )
                for i, t in enumerate(pgc.chapter_start_times)
            ]
            titles.append(
                NormalizedTitle(
                    title_index=title_index,
                    duration_secs=pgc.duration_seconds,
                    chapter_count=pgc.chapter_count,
                    is_main_feature=first_title,
                    audio_tracks=audio_tracks,
                    subtitle_tracks=subtitle_tracks,
                    chapters=chapters,
                )
            )
            title_index += 1
            first_title = False

        vts_entry: dict[str, Any] = {
            "pgcs": pgcs,
            "audio_streams": [
                {
                    "codec": track.codec,
                    "language": track.language_code,
                    "channels": track.channels,
                }
                for track in audio_tracks
            ],
            "subtitle_streams": [
                {"language": track.language_code}
                for track in subtitle_tracks
            ],
        }
        if vts.aspect_ratio is not None:
            vts_entry["aspect_ratio"] = vts.aspect_ratio
        vts_list.append(vts_entry)

    raw_vmg = getattr(disc, "_vmg", None)
    disc_side = raw_vmg.disc_side if isinstance(raw_vmg, VMGInfo) else None
    aspect_ratio = main_feature_aspect_ratio(disc._vts_list)
    is_dvd_audio_hybrid = getattr(disc, "has_audio_ts", False) is True
    raw_label = getattr(disc, "volume_label", None)
    disc_label = raw_label[:100] if isinstance(raw_label, str) and raw_label else None

    return NormalizedDiscStructure(
        fingerprint=disc.fingerprint,
        format="DVD",
        source_type=disc.source_type,
        titles=titles,
        legacy_structure={
            "vts_count": disc.vts_count,
            "title_count": disc.title_count,
            "vts": vts_list,
        },
        disc_label=disc_label,
        disc_side=disc_side,
        aspect_ratio=aspect_ratio,
        is_dvd_audio_hybrid=is_dvd_audio_hybrid,
    )


def normalize_bd_disc(
    bd_disc: Any, region_code: str | None = None
) -> NormalizedDiscStructure:
    """Project a Blu-ray or UHD disc to normalized structure.

    ``region_code`` (A/B/C) selects the bdmt language variant (D-09).
    """
    from pathlib import Path

    from ovid.bdmt_parser import (
        extract_bd_chapters,
        find_bdmt_file,
        parse_bdmt,
    )

    disc_format = "UHD" if bd_disc.format_type == "uhd" else "Blu-ray"
    longest_index = _longest_playlist_index(bd_disc.playlists)
    titles: list[NormalizedTitle] = []
    playlists = []

    # Attempt bdmt parsing for disc title and per-title names
    # (D-08: silent skip on missing). Runs before the titles loop so
    # title_names can annotate playlists with display_name.
    disc_label: str | None = None
    title_names: dict[str, str] = {}
    try:
        meta_dir = Path(bd_disc.reader.meta_path())
        bdmt_path = find_bdmt_file(meta_dir, region_code=region_code)
        if bdmt_path is not None:
            bdmt_data = parse_bdmt(bdmt_path)
            if bdmt_data is not None:
                # Disc-printed name (IN-01): truncate to the API's
                # Disc.disc_label String(100) column width.
                raw_label = bdmt_data.get("disc_title")
                if raw_label:
                    disc_label = raw_label[:100]
                title_names = bdmt_data.get("title_names", {})
    except (AttributeError, OSError):
        pass

    for title_index, playlist in enumerate(bd_disc.playlists):
        total_duration = sum(item.duration_seconds for item in playlist.play_items)
        chapter_count = len([
            mark for mark in playlist.chapter_marks
            if mark.mark_type == 1
        ])
        chapters = [
            NormalizedChapter(
                chapter_index=c["chapter_index"],
                name=c["name"],
                start_time_secs=c["start_time_secs"],
            )
            for c in extract_bd_chapters(playlist.chapter_marks)
        ]
        audio_tracks = [
            NormalizedTrack(
                track_index=index,
                language_code=stream.language,
                codec=stream.codec,
                channels=stream.channels,
            )
            for index, stream in enumerate(playlist.audio_streams)
        ]
        subtitle_tracks = [
            NormalizedTrack(
                track_index=index,
                language_code=stream.language,
                codec=stream.codec,
            )
            for index, stream in enumerate(playlist.subtitle_streams)
        ]

        # Per-title bdmt name (CHAP-10): matched case-insensitively against
        # the playlist's source MPLS filename; truncated to the
        # DiscTitle.display_name String(200) column width. No hit → no name.
        display_name = None
        if playlist.mpls_name:
            bdmt_name = title_names.get(playlist.mpls_name.lower())
            if bdmt_name:
                display_name = bdmt_name[:200]

        clip_names = [
            str(name)
            for item in playlist.play_items
            if (name := getattr(item, "clip_name", None) or getattr(item, "clip_id", None))
        ]
        titles.append(
            NormalizedTitle(
                title_index=title_index,
                duration_secs=total_duration,
                chapter_count=chapter_count,
                is_main_feature=title_index == longest_index,
                audio_tracks=audio_tracks,
                subtitle_tracks=subtitle_tracks,
                chapters=chapters,
                display_name=display_name,
                clip_names=clip_names,
            )
        )
        playlists.append(_legacy_playlist_structure(playlist))

    return NormalizedDiscStructure(
        fingerprint=bd_disc.fingerprint,
        format=disc_format,
        source_type=bd_disc.source_type,
        titles=titles,
        tier=bd_disc.tier,
        legacy_structure={"playlists": playlists},
        disc_label=disc_label,
        region_code=region_code,
    )


def to_fingerprint_json(
    structure: NormalizedDiscStructure,
    identity_set: DiscIdentitySet | None = None,
) -> dict[str, Any]:
    """Build the current ``ovid fingerprint --json`` output shape."""
    fingerprint = structure.fingerprint
    fingerprint_aliases: list[str] = []
    if identity_set is not None:
        fingerprint = identity_set.primary.fingerprint
        fingerprint_aliases = [
            identity.fingerprint for identity in identity_set.aliases
        ]

    result: dict[str, Any] = {
        "fingerprint": fingerprint,
        "format": structure.format,
        "source_type": structure.source_type,
        "structure": structure.legacy_structure,
        "titles": [
            {
                "title_index": title.title_index,
                "duration_secs": title.duration_secs,
                "chapter_count": title.chapter_count,
                "is_main_feature": title.is_main_feature,
                "title_type": title.title_type,
                "display_name": title.display_name,
                "audio_tracks": [
                    {
                        "track_index": t.track_index,
                        "language_code": t.language_code,
                        "codec": t.codec,
                        "channels": t.channels,
                        "is_default": t.is_default,
                    }
                    for t in title.audio_tracks
                ],
                "subtitle_tracks": [
                    {
                        "track_index": t.track_index,
                        "language_code": t.language_code,
                        "codec": t.codec,
                        "is_default": t.is_default,
                    }
                    for t in title.subtitle_tracks
                ],
                "chapters": [
                    {
                        "chapter_index": c.chapter_index,
                        "name": c.name,
                        "start_time_secs": c.start_time_secs,
                    }
                    for c in title.chapters
                ],
            }
            for title in structure.titles
        ],
    }
    if structure.disc_label is not None:
        result["disc_label"] = structure.disc_label
    if structure.region_code is not None:
        result["region_code"] = structure.region_code
    if structure.disc_side is not None:
        result["disc_side"] = structure.disc_side
    if structure.aspect_ratio is not None:
        result["aspect_ratio"] = structure.aspect_ratio
    if fingerprint_aliases:
        result["fingerprint_aliases"] = fingerprint_aliases
    if structure.tier is not None:
        result["tier"] = structure.tier
    return result


def _longest_playlist_index(playlists: list[Any]) -> int:
    longest_index = 0
    longest_duration = 0.0
    for index, playlist in enumerate(playlists):
        duration = sum(item.duration_seconds for item in playlist.play_items)
        if duration > longest_duration:
            longest_duration = duration
            longest_index = index
    return longest_index


def _legacy_playlist_structure(playlist: Any) -> dict[str, Any]:
    return {
        "version": playlist.header.version,
        "play_items": [
            {
                "clip_id": item.clip_id,
                "in_time": item.in_time,
                "out_time": item.out_time,
                "duration_seconds": item.duration_seconds,
            }
            for item in playlist.play_items
        ],
        "audio_streams": [
            {
                "codec": stream.codec,
                "language": stream.language,
                "channels": stream.channels,
            }
            for stream in playlist.audio_streams
        ],
        "subtitle_streams": [
            {
                "codec": stream.codec,
                "language": stream.language,
            }
            for stream in playlist.subtitle_streams
        ],
        "chapters": [
            {
                "mark_type": chapter.mark_type,
                "play_item_ref": chapter.play_item_ref,
                "timestamp": chapter.timestamp,
                "duration_seconds": chapter.duration_seconds,
            }
            for chapter in playlist.chapter_marks
        ],
    }
