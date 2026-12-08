"""Build API submission payloads from normalized disc structure."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ovid.disc_identity import DiscIdentitySet
from ovid.disc_structure import NormalizedDiscStructure, NormalizedTitle


@dataclass(frozen=True)
class ContributorMetadata:
    """Contributor-supplied metadata for a disc submission."""

    title: str
    year: int | None
    tmdb_id: int | None
    imdb_id: str
    edition_name: str | None
    disc_number: int
    total_discs: int
    content_type: str = "movie"


def build_submit_payload(
    structure: NormalizedDiscStructure,
    metadata: ContributorMetadata,
    identity_set: DiscIdentitySet | None = None,
) -> dict[str, Any]:
    """Build the POST /v1/disc payload."""
    fingerprint = structure.fingerprint
    fingerprint_aliases: list[str] = []
    if identity_set is not None:
        fingerprint = identity_set.primary.fingerprint
        fingerprint_aliases = [
            identity.fingerprint for identity in identity_set.aliases
        ]

    release: dict[str, Any] = {
        "title": metadata.title,
        "year": metadata.year,
        "content_type": metadata.content_type,
    }
    if metadata.tmdb_id is not None:
        release["tmdb_id"] = metadata.tmdb_id
    if metadata.imdb_id:
        release["imdb_id"] = metadata.imdb_id

    payload: dict[str, Any] = {
        "fingerprint": fingerprint,
        "format": structure.format,
        "release": release,
        "titles": [_title_payload(title) for title in structure.titles],
        "disc_number": metadata.disc_number,
        "total_discs": metadata.total_discs,
    }
    if fingerprint_aliases:
        payload["fingerprint_aliases"] = fingerprint_aliases
    if metadata.edition_name:
        payload["edition_name"] = metadata.edition_name
    if structure.disc_label:
        # Disc-printed name from bdmt_*.xml (IN-01) → API Disc.disc_label.
        payload["disc_label"] = structure.disc_label
    if structure.region_code:
        # Region the bdmt variant was selected with (IN-02) → Disc.region_code.
        payload["region_code"] = structure.region_code
    if structure.disc_side is not None:
        payload["disc_side"] = structure.disc_side
    if structure.aspect_ratio is not None:
        payload["aspect_ratio"] = structure.aspect_ratio
    return payload


def _title_payload(title: NormalizedTitle) -> dict[str, Any]:
    result: dict[str, Any] = {
        "title_index": title.title_index,
        "is_main_feature": title.is_main_feature,
        "duration_secs": int(round(title.duration_secs)) if title.duration_secs is not None else None,
        "chapter_count": title.chapter_count,
        "audio_tracks": [
            {
                "track_index": track.track_index,
                "language_code": track.language_code,
                "codec": track.codec,
                "channels": track.channels,
            }
            for track in title.audio_tracks
        ],
        "subtitle_tracks": [
            {
                "track_index": track.track_index,
                "language_code": track.language_code,
            }
            for track in title.subtitle_tracks
        ],
    }
    if title.title_type is not None:
        result["title_type"] = title.title_type
    if title.display_name is not None:
        result["display_name"] = title.display_name
    if title.chapters:
        result["chapters"] = [
            {
                "chapter_index": chapter.chapter_index,
                "name": chapter.name,
                "start_time_secs": int(round(chapter.start_time_secs)) if chapter.start_time_secs is not None else None,
            }
            for chapter in title.chapters
        ]
    return result
