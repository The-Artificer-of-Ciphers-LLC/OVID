"""Tests for submission payload construction."""

from __future__ import annotations

from ovid.disc_identity import (
    DiscIdentity,
    DiscIdentityDiagnostic,
    DiscIdentitySet,
)
from ovid.disc_structure import (
    NormalizedChapter,
    NormalizedDiscStructure,
    NormalizedTitle,
    NormalizedTrack,
)
from ovid.submission import ContributorMetadata, build_submit_payload


def test_build_submit_payload_from_normalized_disc_structure() -> None:
    structure = NormalizedDiscStructure(
        fingerprint="bd2-abc123",
        format="Blu-ray",
        source_type="BDFolderReader",
        tier=2,
        titles=[
            NormalizedTitle(
                title_index=0,
                duration_secs=7200.0,
                chapter_count=20,
                is_main_feature=True,
                audio_tracks=[
                    NormalizedTrack(
                        track_index=0,
                        language_code="eng",
                        codec="AC3",
                        channels=6,
                    )
                ],
                subtitle_tracks=[
                    NormalizedTrack(
                        track_index=0,
                        language_code="spa",
                        codec="PGS",
                    )
                ],
            )
        ],
    )
    metadata = ContributorMetadata(
        title="Test Movie",
        year=2024,
        tmdb_id=12345,
        imdb_id="tt9999999",
        edition_name="Collector's Edition",
        disc_number=1,
        total_discs=2,
    )

    payload = build_submit_payload(structure, metadata)

    assert payload["fingerprint"] == "bd2-abc123"
    assert payload["format"] == "Blu-ray"
    assert payload["disc_number"] == 1
    assert payload["total_discs"] == 2
    assert payload["edition_name"] == "Collector's Edition"
    assert payload["release"] == {
        "title": "Test Movie",
        "year": 2024,
        "content_type": "movie",
        "tmdb_id": 12345,
        "imdb_id": "tt9999999",
    }
    assert payload["titles"][0]["is_main_feature"] is True
    assert payload["titles"][0]["audio_tracks"][0]["language_code"] == "eng"
    assert payload["titles"][0]["subtitle_tracks"][0]["language_code"] == "spa"


def test_build_submit_payload_omits_empty_optional_fields() -> None:
    structure = NormalizedDiscStructure(
        fingerprint="dvd1-abc123",
        format="DVD",
        source_type="FolderReader",
        titles=[
            NormalizedTitle(
                title_index=0,
                duration_secs=120,
                chapter_count=3,
                is_main_feature=True,
            )
        ],
    )
    metadata = ContributorMetadata(
        title="DVD Movie",
        year=None,
        tmdb_id=None,
        imdb_id="",
        edition_name=None,
        disc_number=1,
        total_discs=1,
    )

    payload = build_submit_payload(structure, metadata)

    assert "edition_name" not in payload
    assert "tmdb_id" not in payload["release"]
    assert "imdb_id" not in payload["release"]
    assert "fingerprint_aliases" not in payload


def test_build_submit_payload_uses_disc_identity_set() -> None:
    structure = NormalizedDiscStructure(
        fingerprint="dvd1-from-structure",
        format="DVD",
        source_type="FolderReader",
        titles=[],
    )
    identity_set = DiscIdentitySet(
        primary=DiscIdentity(
            fingerprint="dvd1-primary",
            method="ovid-dvd-1",
            fingerprint_version="dvd1",
        ),
        aliases=[
            DiscIdentity(
                fingerprint="dvdread1-00112233445566778899aabbccddeeff",
                method="libdvdread-disc-id",
                fingerprint_version="dvdread1",
            )
        ],
        diagnostics=[
            DiscIdentityDiagnostic(code="libdvdread_disc_id_available")
        ],
    )
    metadata = ContributorMetadata(
        title="DVD Movie",
        year=2026,
        tmdb_id=None,
        imdb_id="",
        edition_name=None,
        disc_number=1,
        total_discs=1,
    )

    payload = build_submit_payload(structure, metadata, identity_set)

    assert payload["fingerprint"] == "dvd1-primary"
    assert payload["fingerprint_aliases"] == [
        "dvdread1-00112233445566778899aabbccddeeff"
    ]
    assert "diagnostics" not in payload


def test_build_submit_payload_rounds_float_durations_and_chapter_starts() -> None:
    structure = NormalizedDiscStructure(
        fingerprint="bd2-floattest",
        format="Blu-ray",
        source_type="BDFolderReader",
        tier=2,
        titles=[
            NormalizedTitle(
                title_index=0,
                duration_secs=2732.123,
                chapter_count=2,
                is_main_feature=True,
                chapters=[
                    NormalizedChapter(chapter_index=1, name="Ch1", start_time_secs=0.0),
                    NormalizedChapter(chapter_index=2, name="Ch2", start_time_secs=120.7),
                ],
            ),
            NormalizedTitle(
                title_index=1,
                duration_secs=2732.6,
                chapter_count=1,
                is_main_feature=False,
            ),
        ],
    )
    metadata = ContributorMetadata(
        title="Alice in Wonderland",
        year=2010,
        tmdb_id=12155,
        imdb_id="tt1014759",
        edition_name=None,
        disc_number=1,
        total_discs=3,
    )

    payload = build_submit_payload(structure, metadata)

    assert payload["titles"][0]["duration_secs"] == 2732
    assert isinstance(payload["titles"][0]["duration_secs"], int)
    assert payload["titles"][1]["duration_secs"] == 2733
    assert isinstance(payload["titles"][1]["duration_secs"], int)
    assert payload["titles"][0]["chapters"][0]["start_time_secs"] == 0
    assert isinstance(payload["titles"][0]["chapters"][0]["start_time_secs"], int)
    assert payload["titles"][0]["chapters"][1]["start_time_secs"] == 121
    assert isinstance(payload["titles"][0]["chapters"][1]["start_time_secs"], int)


def test_build_submit_payload_includes_disc_side_and_aspect_ratio() -> None:
    structure = NormalizedDiscStructure(
        fingerprint="dvd1-flipper",
        format="DVD",
        source_type="FolderReader",
        titles=[],
        disc_side=2,
        aspect_ratio="4:3",
    )
    metadata = ContributorMetadata(
        title="Blade Runner",
        year=1982,
        tmdb_id=78,
        imdb_id="tt0083658",
        edition_name="The Director's Cut",
        disc_number=2,
        total_discs=2,
    )

    payload = build_submit_payload(structure, metadata)
    assert payload["disc_side"] == 2
    assert payload["aspect_ratio"] == "4:3"
