/**
 * Typed REST client for the OVID HTTP API.
 * Uses built-in Node 20+ fetch (zero runtime dependencies).
 */

import type {
  AuthUserResponse,
  DiscEditsListResponse,
  DiscLookupResponse,
  DiscPatchRequest,
  DiscRegisterRequest,
  DiscSetCreate,
  DiscSetDetailResponse,
  DiscSetPatchRequest,
  DiscSetResponse,
  DiscSetSearchResponse,
  DiscSubmitRequest,
  DiscSubmitResponse,
  DiscTitlePatchItem,
  DiscTitlesPatchRequest,
  DiscVoteSummaryResponse,
  DisputedDiscsResponse,
  HealthResponse,
  OvidClientOptions,
  SearchResponse,
  StatsResponse,
  SyncDiffResponse,
  SyncHeadResponse,
  SyncSnapshotResponse,
  UpcLookupResponse,
} from "./types.js";

const DEFAULT_BASE_URL = "https://api.oviddb.org";

export class OvidApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;
  readonly body?: unknown;

  constructor(
    message: string,
    status: number,
    code = "api_error",
    requestId?: string,
    body?: unknown,
  ) {
    super(message);
    this.name = "OvidApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.body = body;
  }
}

export class OvidClient {
  readonly baseUrl: string;
  private token?: string;
  private readonly fetchImpl: typeof globalThis.fetch;
  private readonly userAgent: string;

  constructor(options: OvidClientOptions = {}) {
    const rawBase = options.baseUrl ?? DEFAULT_BASE_URL;
    let end = rawBase.length;
    while (end > 0 && rawBase.charCodeAt(end - 1) === 47) {
      end--;
    }
    this.baseUrl = rawBase.slice(0, end);
    this.token = options.token;
    this.fetchImpl = options.fetch ?? globalThis.fetch;
    this.userAgent = options.userAgent ?? "@oviddb/client/0.4.0";
    this.warnIfInsecureTokenTransport();
  }

  setToken(token: string | undefined): void {
    this.token = token;
    this.warnIfInsecureTokenTransport();
  }

  private warnIfInsecureTokenTransport(): void {
    if (!this.token) {
      return;
    }
    try {
      const parsed = new URL(this.baseUrl);
      if (
        parsed.protocol === "http:" &&
        parsed.hostname !== "localhost" &&
        parsed.hostname !== "127.0.0.1" &&
        parsed.hostname !== "[::1]"
      ) {
        console.warn(
          `[OvidClient] Bearer token configured with non-localhost HTTP baseUrl (${parsed.origin}); use https:// in production.`,
        );
      }
    } catch {
      // Ignore invalid URLs; request() will surface fetch errors.
    }
  }

  private async request<T>(
    method: string,
    endpoint: string,
    options?: {
      body?: unknown;
      query?: Record<string, string | number | undefined>;
      allowNotFound?: boolean;
    },
  ): Promise<T> {
    let url = `${this.baseUrl}${endpoint}`;
    if (options?.query) {
      const params = new URLSearchParams();
      for (const [key, value] of Object.entries(options.query)) {
        if (value !== undefined) {
          params.set(key, String(value));
        }
      }
      const qs = params.toString();
      if (qs) {
        url += `?${qs}`;
      }
    }

    const headers: Record<string, string> = {
      Accept: "application/json",
      "User-Agent": this.userAgent,
    };

    if (this.token) {
      headers["Authorization"] = `Bearer ${this.token}`;
    }

    let bodyStr: string | undefined;
    if (options?.body !== undefined) {
      headers["Content-Type"] = "application/json";
      bodyStr = JSON.stringify(options.body);
    }

    const resp = await this.fetchImpl(url, {
      method,
      headers,
      body: bodyStr,
    });

    if (options?.allowNotFound && resp.status === 404) {
      return null as T;
    }

    const text = await resp.text();
    let parsed: unknown = undefined;
    if (text) {
      try {
        parsed = JSON.parse(text);
      } catch {
        parsed = text;
      }
    }

    if (!resp.ok) {
      const obj =
        parsed && typeof parsed === "object"
          ? (parsed as Record<string, unknown>)
          : undefined;
      const code =
        typeof obj?.error === "string" ? obj.error : `http_${resp.status}`;
      const detail =
        typeof obj?.message === "string"
          ? obj.message
          : typeof obj?.detail === "string"
            ? obj.detail
            : typeof parsed === "string" && parsed
              ? parsed
              : resp.statusText || `HTTP ${resp.status}`;
      const requestId =
        typeof obj?.request_id === "string"
          ? obj.request_id
          : resp.headers.get("x-request-id") ?? undefined;

      throw new OvidApiError(
        `OVID API ${method} ${endpoint} failed (${resp.status}): ${detail}`,
        resp.status,
        code,
        requestId,
        parsed,
      );
    }

    return parsed as T;
  }

  // -------------------------------------------------------------------------
  // Health & Auth
  // -------------------------------------------------------------------------

  async health(): Promise<HealthResponse> {
    return this.request<HealthResponse>("GET", "/health");
  }

  async whoami(): Promise<AuthUserResponse> {
    return this.request<AuthUserResponse>("GET", "/v1/auth/me");
  }

  // -------------------------------------------------------------------------
  // Discs
  // -------------------------------------------------------------------------

  async lookupDisc(fingerprint: string): Promise<DiscLookupResponse | null> {
    return this.request<DiscLookupResponse | null>(
      "GET",
      `/v1/disc/${encodeURIComponent(fingerprint)}`,
      { allowNotFound: true },
    );
  }

  async lookupUpc(upc: string): Promise<UpcLookupResponse> {
    return this.request<UpcLookupResponse>(
      "GET",
      `/v1/disc/upc/${encodeURIComponent(upc)}`,
    );
  }

  async search(
    query: string,
    options?: { type?: string; year?: number; page?: number },
  ): Promise<SearchResponse> {
    return this.request<SearchResponse>("GET", "/v1/search", {
      query: {
        q: query,
        type: options?.type,
        year: options?.year,
        page: options?.page,
      },
    });
  }

  async submitDisc(payload: DiscSubmitRequest): Promise<DiscSubmitResponse> {
    return this.request<DiscSubmitResponse>("POST", "/v1/disc", {
      body: payload,
    });
  }

  async registerDisc(
    payload: DiscRegisterRequest,
  ): Promise<DiscSubmitResponse> {
    return this.request<DiscSubmitResponse>("POST", "/v1/disc/register", {
      body: payload,
    });
  }

  async patchDisc(
    fingerprint: string,
    payload: DiscPatchRequest,
  ): Promise<DiscLookupResponse> {
    return this.request<DiscLookupResponse>(
      "PATCH",
      `/v1/disc/${encodeURIComponent(fingerprint)}`,
      { body: payload },
    );
  }

  async patchDiscTitles(
    fingerprint: string,
    titlesOrPayload: DiscTitlePatchItem[] | DiscTitlesPatchRequest,
    editNote?: string | null,
  ): Promise<DiscLookupResponse> {
    const body: DiscTitlesPatchRequest = Array.isArray(titlesOrPayload)
      ? {
          titles: titlesOrPayload,
          ...(editNote !== undefined ? { edit_note: editNote } : {}),
        }
      : titlesOrPayload;

    return this.request<DiscLookupResponse>(
      "PATCH",
      `/v1/disc/${encodeURIComponent(fingerprint)}/titles`,
      { body },
    );
  }

  async getDiscEdits(fingerprint: string): Promise<DiscEditsListResponse> {
    return this.request<DiscEditsListResponse>(
      "GET",
      `/v1/disc/${encodeURIComponent(fingerprint)}/edits`,
    );
  }

  // -------------------------------------------------------------------------
  // Disputes & Voting
  // -------------------------------------------------------------------------

  async flagDispute(
    fingerprint: string,
    reason: string,
  ): Promise<Record<string, unknown>> {
    return this.request<Record<string, unknown>>(
      "POST",
      `/v1/disc/${encodeURIComponent(fingerprint)}/dispute`,
      { body: { reason } },
    );
  }

  async resolveDispute(
    fingerprint: string,
    action: "verify" | "reject",
    reason?: string | null,
  ): Promise<Record<string, unknown>> {
    return this.request<Record<string, unknown>>(
      "POST",
      `/v1/disc/${encodeURIComponent(fingerprint)}/resolve`,
      {
        body: {
          action,
          ...(reason !== undefined ? { reason } : {}),
        },
      },
    );
  }

  async getDiscVotes(fingerprint: string): Promise<DiscVoteSummaryResponse> {
    return this.request<DiscVoteSummaryResponse>(
      "GET",
      `/v1/disc/${encodeURIComponent(fingerprint)}/votes`,
    );
  }

  async voteDisc(
    fingerprint: string,
    vote: "approve" | "reject" | "abstain",
    rationale?: string | null,
  ): Promise<DiscVoteSummaryResponse> {
    return this.request<DiscVoteSummaryResponse>(
      "POST",
      `/v1/disc/${encodeURIComponent(fingerprint)}/vote`,
      {
        body: {
          vote,
          ...(rationale !== undefined ? { rationale } : {}),
        },
      },
    );
  }

  async listDisputed(options?: {
    limit?: number;
    offset?: number;
  }): Promise<DisputedDiscsResponse> {
    return this.request<DisputedDiscsResponse>("GET", "/v1/disc/disputed", {
      query: {
        limit: options?.limit,
        offset: options?.offset,
      },
    });
  }

  // -------------------------------------------------------------------------
  // Disc Sets
  // -------------------------------------------------------------------------

  async createSet(payload: DiscSetCreate): Promise<DiscSetResponse> {
    return this.request<DiscSetResponse>("POST", "/v1/set", {
      body: payload,
    });
  }

  async searchSets(
    query: string,
    page?: number,
  ): Promise<DiscSetSearchResponse> {
    return this.request<DiscSetSearchResponse>("GET", "/v1/set", {
      query: {
        q: query,
        page,
      },
    });
  }

  async getSet(setId: string): Promise<DiscSetDetailResponse> {
    return this.request<DiscSetDetailResponse>(
      "GET",
      `/v1/set/${encodeURIComponent(setId)}`,
    );
  }

  async patchSet(
    setId: string,
    payload: DiscSetPatchRequest,
  ): Promise<DiscSetDetailResponse> {
    return this.request<DiscSetDetailResponse>(
      "PATCH",
      `/v1/set/${encodeURIComponent(setId)}`,
      { body: payload },
    );
  }

  // -------------------------------------------------------------------------
  // Stats & Sync
  // -------------------------------------------------------------------------

  async getStats(): Promise<StatsResponse> {
    return this.request<StatsResponse>("GET", "/v1/stats");
  }

  async getSyncHead(): Promise<SyncHeadResponse> {
    return this.request<SyncHeadResponse>("GET", "/v1/sync/head");
  }

  async getSyncDiff(since: number, limit?: number): Promise<SyncDiffResponse> {
    return this.request<SyncDiffResponse>("GET", "/v1/sync/diff", {
      query: { since, limit },
    });
  }

  async getSyncSnapshot(): Promise<SyncSnapshotResponse> {
    return this.request<SyncSnapshotResponse>("GET", "/v1/sync/snapshot");
  }
}
