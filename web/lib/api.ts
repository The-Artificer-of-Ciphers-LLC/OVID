// OVID API client — typed fetch wrapper for both server and client components.

// ---------------------------------------------------------------------------
// Base URL resolution
// ---------------------------------------------------------------------------

export function getBaseUrl(): string {
  // Server-side: use internal Docker network URL
  if (typeof window === "undefined") {
    return process.env.API_URL || process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
  }
  // Client-side: use public URL
  return process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
}

// Extracts {error, message} from either of the two error envelope
// conventions this API uses: the flat disc/set `_error_response` shape
// ({error, message}) or FastAPI's default `HTTPException(detail={...})`
// shape, which nests everything under a `detail` key ({detail: {error,
// reason}}) — and `detail` can also be a plain string for framework-level
// errors (e.g. auth dependency failures). Falling back to `body.error`
// alone (the disc/set-only shape) silently produced `code: "api_error"` and
// an unreadable "[object Object]" message for every auth-route error.
function extractErrorDetail(
  body: unknown,
  statusText: string,
): { error: string; message: string } {
  const record = (body ?? {}) as Record<string, unknown>;
  const detail = record.detail;
  const stringDetail = typeof detail === "string" ? detail : undefined;
  const nested =
    detail && typeof detail === "object" ? (detail as Record<string, unknown>) : record;

  const error = typeof nested.error === "string" ? nested.error : "api_error";
  const message =
    (typeof nested.message === "string" && nested.message) ||
    (typeof nested.reason === "string" && nested.reason) ||
    stringDetail ||
    statusText;

  return { error, message };
}

async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const url = `${getBaseUrl()}${path}`;
  const res = await fetch(url, {
    credentials: "include",
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...options.headers,
    },
  });

  if (!res.ok) {
    const body = await res.json().catch(() => ({ error: "unknown", message: res.statusText }));
    const { error, message } = extractErrorDetail(body, res.statusText);
    throw new ApiError(res.status, error, message);
  }

  return res.json() as Promise<T>;
}

// ---------------------------------------------------------------------------
// Error class
// ---------------------------------------------------------------------------

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

// ---------------------------------------------------------------------------
// Response types (mirrors api/app/schemas.py)
// ---------------------------------------------------------------------------

export interface TrackResponse {
  index: number;
  language: string | null;
  codec: string | null;
  channels: number | null;
  is_default: boolean;
}

export interface ChapterResponse {
  chapter_index: number;
  name: string | null;
  start_time_secs: number | null;
}

export interface TitleResponse {
  title_index: number;
  is_main_feature: boolean;
  title_type: string | null;
  display_name: string | null;
  duration_secs: number | null;
  chapter_count: number | null;
  season_number?: number | null;
  episode_number?: number | null;
  episode_end_number?: number | null;
  episode_name?: string | null;
  tmdb_episode_id?: number | null;
  audio_tracks: TrackResponse[];
  subtitle_tracks: TrackResponse[];
  chapters: ChapterResponse[];
}

export interface ReleaseResponse {
  title: string;
  year: number | null;
  content_type: string;
  tmdb_id: number | null;
  imdb_id: string | null;
}

// One known Disc Identity string for a pressing (IDENT-01). Optional on
// DiscLookupResponse so existing, unmodified callers keep working (D-07).
export interface FingerprintAlias {
  fingerprint: string;
  method: string;
  is_primary: boolean;
}

// --- Disc Set types (Phase 2) ---

export interface SiblingDiscSummary {
  fingerprint: string;
  disc_number: number;
  format: string;
  edition_name?: string | null;
  disc_label?: string | null;
  disc_side?: number | null;
  aspect_ratio?: string | null;
  season_number?: number | null;
  episode_range?: string | null;
  main_title: string | null;
  duration_secs: number | null;
  track_count: number | null;
}

export interface DiscSetNested {
  id: string;
  edition_name: string | null;
  total_discs: number;
  siblings: SiblingDiscSummary[];
}

export interface DiscSetSearchResult {
  request_id: string;
  id: string;
  release_id: string;
  release_title?: string | null;
  release_year?: number | null;
  edition_name: string | null;
  total_discs: number;
  discs: SiblingDiscSummary[];
}

export interface DiscSetSearchResponse {
  request_id: string;
  results: DiscSetSearchResult[];
  page: number;
  total_pages: number;
  total_results: number;
}

// ---------------------------------------------------------------------------

export interface DiscLookupResponse {
  request_id: string;
  fingerprint: string;
  format: string;
  status: string;
  confidence: string;
  region_code: string | null;
  upc: string | null;
  disc_label?: string | null;
  disc_side?: number | null;
  aspect_ratio?: string | null;
  edition_name: string | null;
  disc_number: number;
  total_discs: number;
  submitted_by: string | null;
  verified_by: string | null;
  release: ReleaseResponse | null;
  titles: TitleResponse[];
  fingerprint_aliases?: FingerprintAlias[];
  disc_set: DiscSetNested | null;
  conflict_data?: { reason?: string | null; flagged_at?: string | null } | null;
}

// Request types
export interface TrackCreate {
  track_index: number;
  language_code: string | null;
  codec: string | null;
  channels: number | null;
  is_default: boolean;
}

export interface ChapterCreate {
  chapter_index: number;
  name: string | null;
  start_time_secs: number | null;
}

export interface TitleCreate {
  title_index: number;
  title_type: string | null;
  duration_secs: number | null;
  chapter_count: number | null;
  is_main_feature: boolean;
  display_name: string | null;
  audio_tracks: TrackCreate[];
  subtitle_tracks: TrackCreate[];
  chapters?: ChapterCreate[];
}

export interface ReleaseCreate {
  title: string;
  year: number | null;
  content_type: string;
  tmdb_id?: number | null;
  imdb_id?: string | null;
  original_language?: string | null;
}

export interface DiscSubmitRequest {
  fingerprint: string;
  format: string;
  region_code?: string | null;
  upc?: string | null;
  disc_label?: string | null;
  edition_name?: string | null;
  disc_number: number;
  total_discs: number;
  disc_set_id?: string | null;
  release: ReleaseCreate;
  titles: TitleCreate[];
  fingerprint_aliases?: string[];
}

export interface DiscSubmitResponse {
  request_id: string;
  fingerprint: string;
  status: string;
  message: string;
}

export interface TitleEpisodePatch {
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
  titles: TitleEpisodePatch[];
  edit_note?: string | null;
}

// Edit history
export interface DiscEditResponse {
  edit_type: string | null;
  field_changed: string | null;
  old_value: string | null;
  new_value: string | null;
  edit_note: string | null;
  created_at: string;
  user_id: string | null;
  username?: string | null;
  display_name?: string | null;
}

export interface DiscEditsListResponse {
  request_id: string;
  fingerprint: string;
  edits: DiscEditResponse[];
}

// Search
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
  year: number | null;
  content_type: string;
  tmdb_id: number | null;
  disc_count: number;
  discs?: SearchDiscSummary[];
}

export interface SearchResponse {
  request_id: string;
  results: SearchResultRelease[];
  page: number;
  total_pages: number;
  total_results: number;
}

// Auth
export interface UserResponse {
  id: string;
  username: string;
  email: string;
  display_name: string | null;
  role: string;
  email_verified: boolean;
}

export interface ProvidersResponse {
  providers: string[];
}

// Dispute / UPC response types
export interface DisputedDiscsResponse {
  request_id: string;
  total: number;
  limit: number;
  offset: number;
  results: DiscLookupResponse[];
}

export interface UpcLookupResponse {
  request_id: string;
  results: DiscLookupResponse[];
}

export interface ResolveDisputeResponse {
  request_id: string;
  status: string;
  message: string;
}

// Community Edit Voting (Phase 2)
export interface DiscVoteItem {
  user_id: string;
  username: string;
  display_name: string | null;
  role: string;
  vote: "approve" | "reject" | "abstain";
  weight: number;
  rationale: string | null;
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
  resolved_action: string | null;
  votes: DiscVoteItem[];
}

// ---------------------------------------------------------------------------
// API functions
// ---------------------------------------------------------------------------

export function searchReleases(
  q: string,
  type?: string,
  year?: number,
  page?: number,
): Promise<SearchResponse> {
  const params = new URLSearchParams({ q });
  if (type) params.set("type", type);
  if (year != null) params.set("year", String(year));
  if (page != null) params.set("page", String(page));
  return apiFetch<SearchResponse>(`/v1/search?${params.toString()}`);
}

export function getDisc(
  fingerprint: string,
  token?: string | null,
): Promise<DiscLookupResponse> {
  return apiFetch<DiscLookupResponse>(
    `/v1/disc/${encodeURIComponent(fingerprint)}`,
    token ? { headers: authHeaders(token) } : {},
  );
}

export function getDiscEdits(fingerprint: string): Promise<DiscEditsListResponse> {
  return apiFetch<DiscEditsListResponse>(`/v1/disc/${encodeURIComponent(fingerprint)}/edits`);
}

function authHeaders(token?: string | null): Record<string, string> {
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export function submitDisc(
  data: DiscSubmitRequest,
  token?: string | null,
): Promise<DiscSubmitResponse> {
  return apiFetch<DiscSubmitResponse>("/v1/disc", {
    method: "POST",
    headers: authHeaders(token),
    body: JSON.stringify(data),
  });
}

export function getMe(token?: string | null): Promise<UserResponse> {
  return apiFetch<UserResponse>("/v1/auth/me", {
    headers: authHeaders(token),
  });
}

export function exchangeAuthCode(
  code: string,
): Promise<{ token: string; user: UserResponse }> {
  return apiFetch<{ token: string; user: UserResponse }>("/v1/auth/exchange", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export function logoutSession(): Promise<{ status: string }> {
  return apiFetch<{ status: string }>("/v1/auth/logout", {
    method: "POST",
  });
}

export async function validatePendingLink(pendingLinkId: string): Promise<boolean> {
  try {
    const res = await apiFetch<{ valid: boolean }>(
      `/v1/auth/pending-link/${encodeURIComponent(pendingLinkId)}`,
    );
    return Boolean(res.valid);
  } catch {
    return false;
  }
}

export function getProviders(token?: string | null): Promise<ProvidersResponse> {
  return apiFetch<ProvidersResponse>("/v1/auth/providers", {
    headers: authHeaders(token),
  });
}

export function unlinkProvider(
  provider: string,
  token?: string | null,
): Promise<{ status: string; provider: string }> {
  return apiFetch<{ status: string; provider: string }>(
    `/v1/auth/unlink/${encodeURIComponent(provider)}`,
    {
      method: "DELETE",
      headers: authHeaders(token),
    },
  );
}

// ---------------------------------------------------------------------------
// Add-provider flow (WEBUI-04, D-05 "middle depth", 07-07 decision: option-b)
// ---------------------------------------------------------------------------

/**
 * Starts the authenticated "link a provider" flow. `POST /v1/auth/link/{provider}`
 * requires Bearer auth and sets `link_to_user_id` in the session cookie, then
 * 302s to `/v1/auth/{provider}/login` — a plain top-level navigation can't
 * carry the Bearer header, and a followed `fetch` can't carry the browser
 * through the cross-origin provider redirect. So this primes the session
 * cookie via a credentialed, non-following fetch first, then returns the
 * deterministic `/login` URL for the caller to `window.location.assign` as a
 * top-level navigation (which now carries the session-cookie-authenticated
 * OAuth round-trip).
 */
export async function linkProvider(
  provider: string,
  token?: string | null,
  options?: { domain?: string },
): Promise<string> {
  const base = getBaseUrl();
  const callbackUrl = `${window.location.origin}/auth/callback`;
  const domainParam = options?.domain ? `&domain=${encodeURIComponent(options.domain)}` : "";
  const url = `${base}/v1/auth/link/${encodeURIComponent(provider)}?mode=json&web_redirect_uri=${encodeURIComponent(callbackUrl)}${domainParam}`;
  const res = await fetch(url, {
    method: "POST",
    credentials: "include",
    headers: authHeaders(token),
  });

  if (!res.ok) {
    const body = await res.json().catch(() => ({ error: "unknown", message: res.statusText }));
    const { error, message } = extractErrorDetail(body, res.statusText);
    throw new ApiError(res.status, error, message);
  }

  const data = (await res.json()) as { authorize_url?: string };
  if (data.authorize_url) {
    const raw = data.authorize_url;
    if (raw.startsWith("/") && !raw.startsWith("//")) {
      return `${base}${raw}`;
    }
    try {
      const parsed = new URL(raw);
      if (
        parsed.protocol === "https:" ||
        (parsed.protocol === "http:" &&
          (parsed.hostname === "localhost" || parsed.hostname === "127.0.0.1"))
      ) {
        return raw;
      }
    } catch {
      // Fall through to error below.
    }
    throw new ApiError(502, "invalid_redirect", "Untrusted authorize_url returned by server");
  }
  return `${base}/v1/auth/${encodeURIComponent(provider)}/login?web_redirect_uri=${encodeURIComponent(callbackUrl)}${domainParam}`;
}

// Dispute / UPC functions

export function getDisputedDiscs(limit = 50, offset = 0): Promise<DisputedDiscsResponse> {
  return apiFetch<DisputedDiscsResponse>(`/v1/disc/disputed?limit=${limit}&offset=${offset}`);
}

export function resolveDispute(
  fingerprint: string,
  action: "verify" | "reject",
  token?: string | null,
  reason?: string,
): Promise<ResolveDisputeResponse> {
  return apiFetch<ResolveDisputeResponse>(`/v1/disc/${encodeURIComponent(fingerprint)}/resolve`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders(token) },
    body: JSON.stringify(reason ? { action, reason } : { action }),
  });
}

export function getDiscVotes(fingerprint: string): Promise<DiscVoteSummaryResponse> {
  return apiFetch<DiscVoteSummaryResponse>(`/v1/disc/${encodeURIComponent(fingerprint)}/votes`);
}

export function castDiscVote(
  fingerprint: string,
  vote: "approve" | "reject" | "abstain",
  rationale?: string | null,
  token?: string | null,
): Promise<DiscVoteSummaryResponse> {
  return apiFetch<DiscVoteSummaryResponse>(`/v1/disc/${encodeURIComponent(fingerprint)}/vote`, {
    method: "POST",
    headers: authHeaders(token),
    body: JSON.stringify(rationale ? { vote, rationale } : { vote }),
  });
}

export function patchDisc(
  fingerprint: string,
  data: {
    edition_name?: string | null;
    region_code?: string | null;
    upc?: string | null;
    disc_label?: string | null;
    disc_side?: number | null;
    aspect_ratio?: string | null;
    disc_number?: number;
    total_discs?: number;
    disc_set_id?: string | null;
    edit_note?: string | null;
  },
  token?: string | null,
): Promise<DiscLookupResponse> {
  return apiFetch<DiscLookupResponse>(`/v1/disc/${encodeURIComponent(fingerprint)}`, {
    method: "PATCH",
    headers: authHeaders(token),
    body: JSON.stringify(data),
  });
}

export function patchDiscTitles(
  fingerprint: string,
  body: DiscTitlesPatchRequest,
  token?: string | null,
): Promise<DiscLookupResponse> {
  return apiFetch<DiscLookupResponse>(
    `/v1/disc/${encodeURIComponent(fingerprint)}/titles`,
    {
      method: "PATCH",
      headers: authHeaders(token),
      body: JSON.stringify(body),
    },
  );
}

export function flagDispute(
  fingerprint: string,
  reason: string,
  token?: string | null,
): Promise<{ request_id: string; fingerprint: string; status: string }> {
  return apiFetch(`/v1/disc/${encodeURIComponent(fingerprint)}/dispute`, {
    method: "POST",
    headers: authHeaders(token),
    body: JSON.stringify({ reason }),
  });
}

export function lookupByUpc(upc: string): Promise<UpcLookupResponse> {
  return apiFetch<UpcLookupResponse>(`/v1/disc/upc/${encodeURIComponent(upc)}`);
}

// ---------------------------------------------------------------------------
// Disc Set functions (Phase 2 & Phase 6)
// ---------------------------------------------------------------------------

export function searchSets(q: string, page?: number): Promise<DiscSetSearchResponse> {
  const params = new URLSearchParams({ q });
  if (page != null) params.set("page", String(page));
  return apiFetch<DiscSetSearchResponse>(`/v1/set?${params.toString()}`);
}

export function getSet(setId: string): Promise<DiscSetSearchResult> {
  return apiFetch<DiscSetSearchResult>(`/v1/set/${encodeURIComponent(setId)}`);
}

export function createSet(
  data: { release_id: string; edition_name?: string | null; total_discs: number },
  token?: string | null,
): Promise<{ request_id: string; id: string; release_id: string; edition_name: string | null; total_discs: number; created_at: string }> {
  return apiFetch(`/v1/set`, {
    method: "POST",
    headers: authHeaders(token),
    body: JSON.stringify(data),
  });
}

export function patchSet(
  setId: string,
  data: {
    edition_name?: string | null;
    total_discs?: number;
    add_disc_fingerprint?: string;
    disc_number?: number;
  },
  token?: string | null,
): Promise<DiscSetSearchResult> {
  return apiFetch<DiscSetSearchResult>(`/v1/set/${encodeURIComponent(setId)}`, {
    method: "PATCH",
    headers: authHeaders(token),
    body: JSON.stringify(data),
  });
}

// ---------------------------------------------------------------------------
// Public aggregate stats
// ---------------------------------------------------------------------------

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
  discs_by_status: Record<string, number>;
}

export function getStats(): Promise<StatsResponse> {
  return apiFetch<StatsResponse>("/v1/stats");
}
