/**
 * Shared TypeScript types for @oviddb/client.
 */

// ---------------------------------------------------------------------------
// DVD (OVID-DVD-1) types
// ---------------------------------------------------------------------------

export interface DvdAudioStream {
  codec: string;
  language: string;
  channels: number;
}

export interface DvdSubtitleStream {
  language: string;
}

export interface PgcInfo {
  durationSeconds: number;
  chapterCount: number;
  chapterStartTimes: number[];
}

export interface VtsInfo {
  pgcList: PgcInfo[];
  audioStreams: DvdAudioStream[];
  subtitleStreams: DvdSubtitleStream[];
  aspectRatio: "4:3" | "16:9" | null;
}

export interface VmgInfo {
  vtsCount: number;
  titleCount: number;
  discSide: number | null;
}

export interface DvdFingerprintResult {
  fingerprint: string;
  canonicalString: string;
  format: "DVD";
  discSide: number | null;
  aspectRatio: "4:3" | "16:9" | null;
  isHybridDvdAudio: boolean;
  vmg: VmgInfo;
  vtsList: VtsInfo[];
}

// ---------------------------------------------------------------------------
// Blu-ray / UHD (OVID-BD-2 + AACS Tier 1) types
// ---------------------------------------------------------------------------

export interface MplsHeader {
  version: string;
  playlistStart: number;
  markStart: number;
}

export interface BdStreamEntry {
  streamType: string;
  codec: string;
  language: string;
  channels: number;
}

export interface PlayItem {
  clipId: string;
  inTime: number;
  outTime: number;
  durationSeconds: number;
}

export interface ChapterMark {
  markType: number;
  playItemRef: number;
  timestamp: number;
  durationSeconds: number;
}

export interface MplsPlaylist {
  header: MplsHeader;
  playItems: PlayItem[];
  audioStreams: BdStreamEntry[];
  subtitleStreams: BdStreamEntry[];
  chapterMarks: ChapterMark[];
  mplsName?: string | null;
}

export interface SelectedPlaylist {
  filename: string;
  playlist: MplsPlaylist;
  durationSeconds: number;
}

export interface BdFingerprintResult {
  fingerprint: string;
  canonicalString: string;
  format: "BD" | "UHD";
  aacsFingerprint: string | null;
  fingerprintAliases: string[];
  playlists: MplsPlaylist[];
}

export type DiscFingerprintResult = DvdFingerprintResult | BdFingerprintResult;

// ---------------------------------------------------------------------------
// OVID REST API types
// ---------------------------------------------------------------------------

export interface TrackResponse {
  index: number;
  language?: string | null;
  codec?: string | null;
  channels?: number | null;
  is_default?: boolean;
}

export interface ChapterResponse {
  chapter_index: number;
  name?: string | null;
  start_time_secs?: number | null;
}

export interface TitleResponse {
  title_index: number;
  is_main_feature?: boolean;
  title_type?: string | null;
  display_name?: string | null;
  duration_secs?: number | null;
  chapter_count?: number | null;
  season_number?: number | null;
  episode_number?: number | null;
  episode_end_number?: number | null;
  episode_name?: string | null;
  tmdb_episode_id?: number | null;
  audio_tracks?: TrackResponse[];
  subtitle_tracks?: TrackResponse[];
  chapters?: ChapterResponse[];
}

export interface ReleaseResponse {
  title: string;
  year?: number | null;
  content_type: string;
  tmdb_id?: number | null;
  imdb_id?: string | null;
}

export interface FingerprintAliasResponse {
  fingerprint: string;
  method: string;
  is_primary?: boolean;
}

export interface SiblingDiscSummary {
  fingerprint: string;
  disc_number: number;
  format: string;
  edition_name?: string | null;
  disc_label?: string | null;
  disc_side?: number | null;
  aspect_ratio?: string | null;
  main_title?: string | null;
  duration_secs?: number | null;
  track_count?: number | null;
  season_number?: number | null;
  episode_range?: string | null;
}

export interface DiscSetNested {
  id: string;
  edition_name?: string | null;
  total_discs: number;
  siblings?: SiblingDiscSummary[];
}

export interface DiscLookupResponse {
  request_id: string;
  fingerprint: string;
  format: string;
  status: string;
  confidence: string;
  region_code?: string | null;
  upc?: string | null;
  disc_label?: string | null;
  disc_side?: number | null;
  aspect_ratio?: string | null;
  edition_name?: string | null;
  disc_number: number;
  total_discs: number;
  submitted_by?: string | null;
  verified_by?: string | null;
  release?: ReleaseResponse | null;
  titles: TitleResponse[];
  fingerprint_aliases: FingerprintAliasResponse[];
  disc_set?: DiscSetNested | null;
  conflict_data?: Record<string, unknown> | null;
}

export interface UpcLookupResponse {
  request_id: string;
  results: DiscLookupResponse[];
}

export interface TrackCreate {
  track_index: number;
  language_code?: string | null;
  codec?: string | null;
  channels?: number | null;
  is_default?: boolean;
}

export interface ChapterCreate {
  chapter_index: number;
  name?: string | null;
  start_time_secs?: number | null;
}

export interface TitleCreate {
  title_index: number;
  title_type?: string | null;
  duration_secs?: number | null;
  chapter_count?: number | null;
  is_main_feature?: boolean;
  display_name?: string | null;
  season_number?: number | null;
  episode_number?: number | null;
  episode_end_number?: number | null;
  episode_name?: string | null;
  tmdb_episode_id?: number | null;
  audio_tracks?: TrackCreate[];
  subtitle_tracks?: TrackCreate[];
  chapters?: ChapterCreate[];
}

export interface ReleaseCreate {
  title: string;
  year?: number | null;
  content_type: string;
  tmdb_id?: number | null;
  imdb_id?: string | null;
  original_language?: string | null;
}

export interface DiscSubmitRequest {
  fingerprint: string;
  fingerprint_aliases?: string[];
  format: string;
  region_code?: string | null;
  upc?: string | null;
  disc_label?: string | null;
  disc_side?: number | null;
  aspect_ratio?: "16:9" | "4:3" | null;
  edition_name?: string | null;
  disc_number?: number;
  total_discs?: number;
  disc_set_id?: string | null;
  release: ReleaseCreate;
  titles?: TitleCreate[];
}

export interface DiscSubmitResponse {
  request_id: string;
  fingerprint: string;
  status: string;
  message: string;
}

export interface DiscRegisterRequest {
  fingerprint: string;
  fingerprint_aliases?: string[];
  format: string;
  disc_label?: string | null;
}

export interface DiscPatchRequest {
  edition_name?: string | null;
  region_code?: string | null;
  upc?: string | null;
  disc_label?: string | null;
  disc_side?: number | null;
  aspect_ratio?: "16:9" | "4:3" | null;
  disc_number?: number | null;
  total_discs?: number | null;
  disc_set_id?: string | null;
  edit_note?: string | null;
}

export interface DiscTitlePatchItem {
  title_index: number;
  title_type?: string | null;
  display_name?: string | null;
  season_number?: number | null;
  episode_number?: number | null;
  episode_end_number?: number | null;
  episode_name?: string | null;
  tmdb_episode_id?: number | null;
}

export interface DiscTitlesPatchRequest {
  titles: DiscTitlePatchItem[];
  edit_note?: string | null;
}

export interface DiscEditResponse {
  edit_type?: string | null;
  field_changed?: string | null;
  old_value?: string | null;
  new_value?: string | null;
  edit_note?: string | null;
  created_at: string;
  user_id?: string | null;
  username?: string | null;
  display_name?: string | null;
}

export interface DiscEditsListResponse {
  request_id: string;
  fingerprint: string;
  edits: DiscEditResponse[];
}

export interface DiscVoteItem {
  user_id: string;
  username: string;
  display_name?: string | null;
  role: string;
  vote: string;
  weight: number;
  rationale?: string | null;
  created_at: string;
  updated_at: string;
}

export interface DiscVoteSummaryResponse {
  request_id: string;
  fingerprint: string;
  status: string;
  quorum_required: number;
  weight_threshold: number;
  approve_count: number;
  reject_count: number;
  abstain_count: number;
  approve_weight: number;
  reject_weight: number;
  total_voters: number;
  auto_resolved: boolean;
  resolved_action?: "verify" | "reject" | null;
  votes: DiscVoteItem[];
}

export interface DisputedDiscsResponse {
  request_id: string;
  total: number;
  limit: number;
  offset: number;
  results: DiscLookupResponse[];
}

export interface SearchDiscSummary {
  fingerprint: string;
  format: string;
  edition_name?: string | null;
  disc_number: number;
  status: string;
}

export interface SearchResultRelease {
  id: string;
  title: string;
  year?: number | null;
  content_type: string;
  tmdb_id?: number | null;
  disc_count: number;
  discs: SearchDiscSummary[];
}

export interface SearchResponse {
  request_id: string;
  results: SearchResultRelease[];
  page: number;
  total_pages: number;
  total_results: number;
}

export interface DiscSetCreate {
  release_id: string;
  edition_name?: string | null;
  total_discs: number;
}

export interface DiscSetResponse {
  request_id: string;
  id: string;
  release_id: string;
  edition_name?: string | null;
  total_discs: number;
  created_at: string;
}

export interface DiscSetDetailResponse {
  request_id: string;
  id: string;
  release_id: string;
  release_title?: string | null;
  release_year?: number | null;
  edition_name?: string | null;
  total_discs: number;
  discs: SiblingDiscSummary[];
}

export interface DiscSetSearchResponse {
  request_id: string;
  results: DiscSetDetailResponse[];
  page: number;
  total_pages: number;
  total_results: number;
}

export interface DiscSetPatchRequest {
  edition_name?: string | null;
  total_discs?: number | null;
  add_disc_fingerprint?: string | null;
  disc_number?: number | null;
}

export interface StatsResponse {
  request_id: string;
  movies_count: number;
  tv_shows_count: number;
  specials_count: number;
  total_discs: number;
  total_sets: number;
  total_titles: number;
  total_tracks: number;
  total_chapters: number;
  total_edits: number;
  total_lookups: number;
  disc_lookups: number;
  disc_lookup_hits: number;
  upc_lookups: number;
  discs_by_format: Record<string, number>;
}

export interface SyncHeadCounts {
  discs: number;
  titles: number;
  chapters: number;
}

export interface SyncHeadResponse {
  seq: number;
  timestamp: string;
  protocol_version: number;
  counts?: SyncHeadCounts | null;
}

export interface SyncTrackRecord {
  index: number;
  track_type: string;
  language?: string | null;
  codec?: string | null;
  channels?: number | null;
  is_default?: boolean;
}

export interface SyncChapterRecord {
  chapter_index: number;
  name?: string | null;
  start_time_secs?: number | null;
}

export interface SyncTitleRecord {
  title_index: number;
  is_main_feature?: boolean;
  title_type?: string | null;
  display_name?: string | null;
  duration_secs?: number | null;
  chapter_count?: number | null;
  season_number?: number | null;
  episode_number?: number | null;
  episode_end_number?: number | null;
  episode_name?: string | null;
  tmdb_episode_id?: number | null;
  tracks?: SyncTrackRecord[];
  chapters?: SyncChapterRecord[];
}

export interface SyncReleaseRecord {
  title: string;
  year?: number | null;
  content_type: string;
  tmdb_id?: number | null;
  imdb_id?: string | null;
  original_language?: string | null;
}

export interface SyncDiscSetRecord {
  id: string;
  edition_name?: string | null;
  total_discs: number;
}

export interface SyncDiffRecord {
  type: string;
  seq_num: number;
  fingerprint: string;
  format: string;
  status: string;
  region_code?: string | null;
  upc?: string | null;
  disc_label?: string | null;
  disc_side?: number | null;
  aspect_ratio?: "16:9" | "4:3" | null;
  edition_name?: string | null;
  disc_number: number;
  total_discs: number;
  disc_set_id?: string | null;
  disc_set?: SyncDiscSetRecord | null;
  titles?: SyncTitleRecord[];
  release?: SyncReleaseRecord | null;
}

export interface SyncDiffResponse {
  records: SyncDiffRecord[];
  next_since: number;
  has_more: boolean;
}

export interface SyncSnapshotResponse {
  snapshot_seq: number;
  url: string;
  size_bytes: number;
  record_count: number;
  sha256: string;
  generated_at?: string | null;
}

export interface HealthResponse {
  status: string;
  [key: string]: unknown;
}

export interface AuthUserResponse {
  id: string;
  username: string;
  display_name?: string | null;
  role?: string;
  [key: string]: unknown;
}

export interface OvidClientOptions {
  baseUrl?: string;
  token?: string;
  fetch?: typeof globalThis.fetch;
  userAgent?: string;
}
