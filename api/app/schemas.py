"""Pydantic request/response schemas for OVID API — tech spec §4."""

from __future__ import annotations

import math
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


def episode_mapping_validation_error(
    season_number: int | None,
    episode_number: int | None,
    episode_end_number: int | None,
) -> str | None:
    """Return a validation error message for inconsistent episode fields, or None."""
    if episode_number is not None and season_number is None:
        return "season_number is required when episode_number is set"
    if episode_end_number is not None:
        if episode_number is None:
            return "episode_number is required when episode_end_number is set"
        if episode_end_number < episode_number:
            return "episode_end_number must be >= episode_number"
    return None


def validate_episode_mapping(
    season_number: int | None,
    episode_number: int | None,
    episode_end_number: int | None,
) -> None:
    """Validate consistency of optional episode mapping fields."""
    err = episode_mapping_validation_error(
        season_number, episode_number, episode_end_number
    )
    if err is not None:
        raise ValueError(err)


def _round_optional_secs(value: Any) -> Any:
    if isinstance(value, float) and not isinstance(value, bool):
        if not math.isfinite(value):
            raise ValueError("Duration/timestamp must be a finite number")
        return int(round(value))
    return value

FingerprintString = Annotated[str, Field(min_length=1)]

# ---------------------------------------------------------------------------
# Confidence mapping: disc.status → human-readable confidence level
# ---------------------------------------------------------------------------
STATUS_CONFIDENCE: dict[str, str] = {
    "verified": "high",
    "unverified": "medium",
    "disputed": "medium",
}


# ---------------------------------------------------------------------------
# Response schemas (read)
# ---------------------------------------------------------------------------
class TrackResponse(BaseModel):
    index: int
    language: str | None = None
    codec: str | None = None
    channels: int | None = None
    is_default: bool = False


class ChapterResponse(BaseModel):
    chapter_index: int
    name: str | None = None
    start_time_secs: int | None = None


class TitleResponse(BaseModel):
    title_index: int
    is_main_feature: bool = False
    title_type: str | None = None
    display_name: str | None = None
    duration_secs: int | None = None
    chapter_count: int | None = None
    season_number: int | None = None
    episode_number: int | None = None
    episode_end_number: int | None = None
    episode_name: str | None = None
    tmdb_episode_id: int | None = None
    audio_tracks: list[TrackResponse] = Field(default_factory=list)
    subtitle_tracks: list[TrackResponse] = Field(default_factory=list)
    chapters: list[ChapterResponse] = Field(default_factory=list)


class ReleaseResponse(BaseModel):
    title: str
    year: int | None = None
    content_type: str
    tmdb_id: int | None = None
    imdb_id: str | None = None


class FingerprintAliasResponse(BaseModel):
    """One known Disc Identity string for a pressing (IDENT-01).

    ``method`` is derived from the fingerprint prefix by the serializer
    (see ``_method_of`` in ``routes/disc.py``) — there is no ``method``
    column and this is not backed by a migration.
    """

    fingerprint: str
    method: str
    is_primary: bool = False


class DiscLookupResponse(BaseModel):
    """Public read shape for a disc (GET /v1/disc/{fingerprint}).

    Anti-echo redaction (D-09): for an ``unverified`` disc the serializer
    (``_disc_to_response``) withholds the structural payload — ``titles`` is
    returned as an empty list (and with it the per-title chapters,
    main-feature marker, and audio/subtitle tracks). ``titles`` is already
    ``Field(default_factory=list)`` and every ``TitleResponse`` field is
    optional, so an empty list is a valid, non-breaking response — redaction
    makes no field required. ``release`` and ``fingerprint_aliases`` stay
    populated for every status (D-11).
    """

    request_id: str
    fingerprint: str
    format: str
    status: str
    confidence: str
    region_code: str | None = None
    upc: str | None = None
    disc_label: str | None = None
    disc_side: int | None = None
    aspect_ratio: str | None = None
    edition_name: str | None = None
    disc_number: int = 1
    total_discs: int = 1
    submitted_by: str | None = None
    verified_by: str | None = None
    release: ReleaseResponse | None = None
    titles: list[TitleResponse] = Field(default_factory=list)
    fingerprint_aliases: list[FingerprintAliasResponse] = Field(default_factory=list)
    disc_set: "DiscSetNested | None" = None  # Phase 2: null when not in a set
    conflict_data: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Request schemas (write)
# ---------------------------------------------------------------------------
class TrackCreate(BaseModel):
    track_index: int = Field(ge=0)
    language_code: str | None = None
    codec: str | None = None
    channels: int | None = Field(default=None, ge=0)
    is_default: bool = False


class ChapterCreate(BaseModel):
    chapter_index: int = Field(ge=1)
    name: str | None = Field(default=None, max_length=200)
    start_time_secs: int | None = Field(default=None, ge=0)

    @field_validator("start_time_secs", mode="before")
    @classmethod
    def _coerce_start_time_secs(cls, value: Any) -> Any:
        return _round_optional_secs(value)


class TitleCreate(BaseModel):
    title_index: int = Field(ge=0)
    title_type: str | None = None
    duration_secs: int | None = Field(default=None, ge=0)
    chapter_count: int | None = Field(default=None, ge=0)
    is_main_feature: bool = False
    display_name: str | None = None
    season_number: int | None = Field(default=None, ge=0)
    episode_number: int | None = Field(default=None, ge=1)
    episode_end_number: int | None = Field(default=None, ge=1)
    episode_name: str | None = Field(default=None, max_length=200)
    tmdb_episode_id: int | None = Field(default=None, ge=1)
    audio_tracks: list[TrackCreate] = Field(default_factory=list)
    subtitle_tracks: list[TrackCreate] = Field(default_factory=list)
    chapters: list[ChapterCreate] = Field(default_factory=list)

    @field_validator("duration_secs", mode="before")
    @classmethod
    def _coerce_duration_secs(cls, value: Any) -> Any:
        return _round_optional_secs(value)

    @model_validator(mode="after")
    def _validate_episodes(self) -> "TitleCreate":
        validate_episode_mapping(
            self.season_number, self.episode_number, self.episode_end_number
        )
        return self


class ReleaseCreate(BaseModel):
    title: str = Field(min_length=1)
    year: int | None = None
    content_type: str = Field(min_length=1)
    tmdb_id: int | None = None
    imdb_id: str | None = None
    original_language: str | None = None


class UpcLookupResponse(BaseModel):
    request_id: str
    results: list[DiscLookupResponse] = Field(default_factory=list)


class DisputeResolveRequest(BaseModel):
    action: Literal["verify", "reject"]
    reason: str | None = Field(default=None, max_length=1000)


class DisputeFlagRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class DiscVoteRequest(BaseModel):
    vote: Literal["approve", "reject", "abstain"]
    rationale: str | None = Field(default=None, max_length=1000)


class DiscVoteItem(BaseModel):
    user_id: str
    username: str
    display_name: str | None = None
    role: str
    vote: str
    weight: int
    rationale: str | None = None
    created_at: str
    updated_at: str


class DiscVoteSummaryResponse(BaseModel):
    request_id: str
    fingerprint: str
    status: str
    quorum_required: int = 3
    weight_threshold: int = 4
    approve_count: int = 0
    reject_count: int = 0
    abstain_count: int = 0
    approve_weight: int = 0
    reject_weight: int = 0
    total_voters: int = 0
    auto_resolved: bool = False
    resolved_action: Literal["verify", "reject"] | None = None
    votes: list[DiscVoteItem] = Field(default_factory=list)


class DiscPatchRequest(BaseModel):
    edition_name: str | None = None
    region_code: str | None = None
    upc: str | None = None
    disc_label: str | None = None
    disc_side: int | None = Field(default=None, ge=1, le=2)
    aspect_ratio: Literal["16:9", "4:3"] | None = None
    disc_number: int | None = Field(default=None, ge=1)
    total_discs: int | None = Field(default=None, ge=1)
    disc_set_id: str | None = None
    edit_note: str | None = Field(default=None, max_length=500)


class DiscTitlePatchItem(BaseModel):
    title_index: int = Field(ge=0)
    title_type: str | None = Field(default=None, max_length=30)
    display_name: str | None = Field(default=None, max_length=200)
    season_number: int | None = Field(default=None, ge=0)
    episode_number: int | None = Field(default=None, ge=1)
    episode_end_number: int | None = Field(default=None, ge=1)
    episode_name: str | None = Field(default=None, max_length=200)
    tmdb_episode_id: int | None = Field(default=None, ge=1)


class DiscTitlesPatchRequest(BaseModel):
    titles: list[DiscTitlePatchItem] = Field(max_length=500)
    edit_note: str | None = Field(default=None, max_length=500)


class DiscSetPatchRequest(BaseModel):
    edition_name: str | None = None
    total_discs: int | None = Field(default=None, ge=1)
    add_disc_fingerprint: str | None = None
    disc_number: int | None = Field(default=None, ge=1)


class DisputedDiscsResponse(BaseModel):
    request_id: str
    total: int
    limit: int
    offset: int
    results: list[DiscLookupResponse] = Field(default_factory=list)


class DiscSubmitRequest(BaseModel):
    fingerprint: FingerprintString
    fingerprint_aliases: list[FingerprintString] = Field(default_factory=list, max_length=32)
    format: str = Field(min_length=1)
    region_code: str | None = None
    upc: str | None = None
    disc_label: str | None = None
    disc_side: int | None = Field(default=None, ge=1, le=2)
    aspect_ratio: Literal["16:9", "4:3"] | None = None
    edition_name: str | None = None
    disc_number: int = Field(default=1, ge=1)
    total_discs: int = Field(default=1, ge=1)
    disc_set_id: str | None = None  # Phase 2: optional link to existing set
    release: ReleaseCreate
    titles: list[TitleCreate] = Field(default_factory=list, max_length=500)


class DiscSubmitResponse(BaseModel):
    request_id: str
    fingerprint: str
    status: str
    message: str


class DiscRegisterRequest(BaseModel):
    """Register a disc fingerprint without release metadata.

    Used by automated rippers (ARM) to record that a disc exists.
    The disc is created with status ``pending_identification`` — a human
    must later attach release metadata via the web UI or CLI.
    """
    fingerprint: FingerprintString
    fingerprint_aliases: list[FingerprintString] = Field(default_factory=list, max_length=32)
    format: str = Field(min_length=1)
    disc_label: str | None = None


# ---------------------------------------------------------------------------
# Edit history schemas (R015)
# ---------------------------------------------------------------------------
class DiscEditResponse(BaseModel):
    edit_type: str | None = None
    field_changed: str | None = None
    old_value: str | None = None
    new_value: str | None = None
    edit_note: str | None = None
    created_at: str
    user_id: str | None = None
    username: str | None = None
    display_name: str | None = None


class DiscEditsListResponse(BaseModel):
    request_id: str
    fingerprint: str
    edits: list[DiscEditResponse] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Search schemas
# ---------------------------------------------------------------------------
class SearchDiscSummary(BaseModel):
    fingerprint: str
    format: str
    edition_name: str | None = None
    disc_number: int = 1
    status: str


class SearchResultRelease(BaseModel):
    id: str
    title: str
    year: int | None = None
    content_type: str
    tmdb_id: int | None = None
    disc_count: int = 0
    discs: list[SearchDiscSummary] = Field(default_factory=list)


class SearchResponse(BaseModel):
    request_id: str
    results: list[SearchResultRelease] = Field(default_factory=list)
    page: int = 1
    total_pages: int = 0
    total_results: int = 0


# ---------------------------------------------------------------------------
# Sync feed schemas (R018)
# ---------------------------------------------------------------------------
class SyncTrackRecord(BaseModel):
    """Track data for sync diff records — mirrors TrackResponse."""

    index: int
    track_type: str
    language: str | None = None
    codec: str | None = None
    channels: int | None = None
    is_default: bool = False


class SyncChapterRecord(BaseModel):
    """Chapter data for sync diff records."""

    chapter_index: int
    name: str | None = None
    start_time_secs: int | None = None


class SyncTitleRecord(BaseModel):
    """Title data for sync diff records — includes all tracks unsplit."""

    title_index: int
    is_main_feature: bool = False
    title_type: str | None = None
    display_name: str | None = None
    duration_secs: int | None = None
    chapter_count: int | None = None
    season_number: int | None = None
    episode_number: int | None = None
    episode_end_number: int | None = None
    episode_name: str | None = None
    tmdb_episode_id: int | None = None
    tracks: list[SyncTrackRecord] = Field(default_factory=list)
    chapters: list[SyncChapterRecord] = Field(default_factory=list)


class SyncReleaseRecord(BaseModel):
    """Release data for sync diff records."""

    title: str
    year: int | None = None
    content_type: str
    tmdb_id: int | None = None
    imdb_id: str | None = None
    original_language: str | None = None


class SyncDiscSetRecord(BaseModel):
    """Disc-set data nested in sync diff records (owner decision 1, Phase 4).

    Mirrors the DiscSet model fields the mirror needs to reconstruct set
    membership.  ``id`` is the canonical UUID — mirrors upsert by it.
    """

    id: str
    edition_name: str | None = None
    total_discs: int = 1


class SyncDiffRecord(BaseModel):
    """A single disc record in a sync diff response.

    Includes enough data for a mirror to reconstruct the disc locally.
    The ``type`` discriminator enables future extension to non-disc records.
    """

    type: str = "disc"
    seq_num: int
    fingerprint: str
    format: str
    status: str
    region_code: str | None = None
    upc: str | None = None
    disc_label: str | None = None
    disc_side: int | None = Field(default=None, ge=1, le=2)
    aspect_ratio: Literal["16:9", "4:3"] | None = None
    edition_name: str | None = None
    disc_number: int = 1
    total_discs: int = 1
    disc_set_id: str | None = None  # Phase 2: set link for sync
    disc_set: SyncDiscSetRecord | None = None  # Phase 4: nested set payload (D-14 additive)
    titles: list[SyncTitleRecord] = Field(default_factory=list)
    release: SyncReleaseRecord | None = None


class SyncDiffResponse(BaseModel):
    """Response for GET /v1/sync/diff — paginated change feed."""

    records: list[SyncDiffRecord] = Field(default_factory=list)
    next_since: int
    has_more: bool


class SyncHeadCounts(BaseModel):
    """Row-count parity reference for mirror drift checks (D-18, Phase 4).

    Counted with the same rejected-exclusion rule as snapshots so mirrors
    can compare against their local non-rejected rows.
    """

    discs: int
    titles: int
    chapters: int


class SyncHeadResponse(BaseModel):
    """Response for GET /v1/sync/head — current sequence position."""

    seq: int
    timestamp: str
    protocol_version: int = 1  # D-21: version-mismatched mirrors refuse the feed
    counts: SyncHeadCounts | None = None  # D-18: additive, computed same-request
    schema_revision: str | None = None
    min_schema_revision: str | None = None
    node_id: str | None = None


class SyncSnapshotResponse(BaseModel):
    """Response for GET /v1/sync/snapshot — latest CC0 dump metadata."""

    snapshot_seq: int
    url: str
    size_bytes: int
    record_count: int
    sha256: str
    generated_at: str | None = None  # D-14 staleness support (sixth sync_state key)


# ---------------------------------------------------------------------------
# Disc Set schemas (Phase 2)
# ---------------------------------------------------------------------------
class SiblingDiscSummary(BaseModel):
    fingerprint: str
    disc_number: int
    format: str
    edition_name: str | None = None
    disc_label: str | None = None
    disc_side: int | None = None
    aspect_ratio: str | None = None
    main_title: str | None = None
    duration_secs: int | None = None
    track_count: int | None = None
    season_number: int | None = None
    episode_range: str | None = None


class DiscSetNested(BaseModel):
    id: str
    edition_name: str | None = None
    total_discs: int
    siblings: list[SiblingDiscSummary] = Field(default_factory=list)


class DiscSetCreate(BaseModel):
    release_id: str = Field(min_length=1)
    edition_name: str | None = None
    total_discs: int = Field(ge=1)


class DiscSetResponse(BaseModel):
    request_id: str
    id: str
    release_id: str
    edition_name: str | None = None
    total_discs: int
    created_at: str


class DiscSetDetailResponse(BaseModel):
    request_id: str
    id: str
    release_id: str
    release_title: str | None = None
    release_year: int | None = None
    edition_name: str | None = None
    total_discs: int
    discs: list[SiblingDiscSummary] = Field(default_factory=list)


class DiscSetSearchResponse(BaseModel):
    request_id: str
    results: list[DiscSetDetailResponse] = Field(default_factory=list)
    page: int = 1
    total_pages: int = 0
    total_results: int = 0


# ---------------------------------------------------------------------------
# Error schema
# ---------------------------------------------------------------------------
class ErrorResponse(BaseModel):
    request_id: str
    error: str
    message: str


class StatsResponse(BaseModel):
    request_id: str
    movies_count: int
    tv_shows_count: int
    specials_count: int
    total_discs: int
    total_sets: int
    total_titles: int
    total_tracks: int
    total_chapters: int
    total_edits: int
    total_lookups: int
    disc_lookups: int
    disc_lookup_hits: int
    upc_lookups: int
    discs_by_format: dict[str, int]
    discs_by_status: dict[str, int]


# ---------------------------------------------------------------------------
# Federation outbox schemas (ADR-0004)
# ---------------------------------------------------------------------------
class FederationOutboxItem(BaseModel):
    id: str
    disc_id: str | None = None
    fingerprint: str
    source_node_id: str
    status: str
    attempts: int
    upstream_status_code: int | None = None
    last_error: str | None = None
    created_at: str
    updated_at: str
    synced_at: str | None = None


class FederationOutboxListResponse(BaseModel):
    request_id: str
    mode: str
    source_node_id: str
    total: int
    pending_count: int
    conflict_count: int
    synced_count: int
    items: list[FederationOutboxItem] = Field(default_factory=list)
