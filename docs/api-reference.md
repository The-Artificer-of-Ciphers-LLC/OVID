# OVID API Reference

Base URL: `https://api.oviddb.org` (local development: `http://localhost:8000`).

Interactive OpenAPI schemas are served at `/docs` (Swagger UI) and `/redoc` (ReDoc). Every response includes an `X-Request-ID` header.

---

## Authentication

Endpoints that mutate state (`POST`, `PATCH`, `DELETE`) and account-inspection endpoints (`GET /v1/auth/me`, `GET /v1/auth/providers`) accept either:

1. **Bearer JWT** (`Authorization: Bearer <jwt>`) — used by `ovid-client` and API consumers.
2. **`HttpOnly` session cookie** (`ovid_session`) — set by `POST /v1/auth/exchange` for browser clients.

Tokens are signed with `HS384` (accepting `HS256` during transition) and expire after `OVID_JWT_EXPIRY_DAYS` days (default: `30`).

OVID supports four headline OAuth providers — **GitHub**, **Google**, **Apple**, and **Mastodon** — plus opt-in **IndieAuth** (returns `404` unless `OVID_ENABLE_INDIEAUTH=1|true|yes`). Web OAuth callbacks redirect to `web_redirect_uri` with a single-use 60-second `?code=...` (never a raw JWT) or `?error=email_conflict&pending_link_id=...` when confirm-gated account merging is required.

---

## Health

### `GET /health`

Returns `200 OK`:

```json
{"status": "ok"}
```

---

## Discs (`/v1/disc`)

### `GET /v1/disc/{fingerprint}`

Look up a disc by primary fingerprint or any registered alias (`dvd1-*`, `dvdread1-*`, `bd1-aacs-*`, `bd2-*`, `uhd1-aacs-*`, `uhd2-*`).

**Responses:** `200 OK` (`DiscLookupResponse`) | `404 Not Found` (`not_found`) | `422 Unprocessable Entity` (`invalid_fingerprint`).

```json
{
  "request_id": "req_...",
  "fingerprint": "dvdread1-...",
  "format": "DVD",
  "status": "verified",
  "confidence": "high",
  "region_code": "1",
  "upc": "085391773725",
  "disc_label": "THE_MATRIX",
  "disc_side": null,
  "aspect_ratio": "16:9",
  "edition_name": "Widescreen",
  "disc_number": 1,
  "total_discs": 1,
  "submitted_by": "uuid",
  "verified_by": "uuid",
  "fingerprint_aliases": [
    {"fingerprint": "dvd1-...", "method": "ovid-dvd-1", "is_primary": false}
  ],
  "disc_set": {
    "id": "uuid",
    "edition_name": "2-Disc Special Edition",
    "total_discs": 2,
    "siblings": [
      {
        "fingerprint": "...",
        "disc_number": 2,
        "format": "DVD",
        "edition_name": "2-Disc Special Edition",
        "disc_label": "THE_MATRIX_D2",
        "disc_side": null,
        "aspect_ratio": "16:9",
        "main_title": "Special Features",
        "duration_secs": 3600,
        "track_count": 2,
        "season_number": null,
        "episode_range": null
      }
    ]
  },
  "release": {
    "title": "The Matrix",
    "year": 1999,
    "content_type": "movie",
    "tmdb_id": 603,
    "imdb_id": "tt0133093"
  },
  "titles": [
    {
      "title_index": 1,
      "title_type": "main_feature",
      "duration_secs": 8178,
      "chapter_count": 36,
      "is_main_feature": true,
      "display_name": "The Matrix",
      "season_number": null,
      "episode_number": null,
      "episode_end_number": null,
      "episode_name": null,
      "tmdb_episode_id": null,
      "audio_tracks": [
        {"index": 0, "language": "en", "codec": "ac3", "channels": 6, "is_default": true}
      ],
      "subtitle_tracks": [
        {"index": 0, "language": "en", "codec": "vobsub", "channels": null, "is_default": false}
      ],
      "chapters": [
        {"chapter_index": 1, "start_secs": 0, "name": "Logos / Main Title"}
      ]
    }
  ],
  "conflict_data": null
}
```

- **Confidence mapping:** `verified` → `high`; `unverified` or `disputed` → `medium`; `pending_identification` or `rejected` → `low`.
- **Anti-echo redaction:** When `status == "unverified"`, `titles` is returned as `[]` until a second contributor confirms the structure via `POST /v1/disc`.

### `POST /v1/disc` *(Authenticated)*

Submit a new disc, attach metadata to a `pending_identification` disc, confirm an `unverified` disc (auto-promoting to `verified` on structural + release match), or flag a structural/release mismatch as `disputed`.

- **Server primary selection:** When `fingerprint_aliases` includes `dvdread1-*` alongside `dvd1-*`, the server promotes `dvdread1-*` to primary on new disc creation.
- **Request fields:** `fingerprint` (required), `format` (required), `region_code`, `disc_label`, `disc_side` (`1` = Side A | `2` = Side B), `aspect_ratio` (`"16:9"` | `"4:3"`), `upc`, `edition_name`, `disc_number`, `total_discs`, `disc_set_id`, `fingerprint_aliases[]`, `release` (`title` required min 1 char, `year`, `content_type`, `tmdb_id`, `imdb_id`, `original_language`), `titles[]` (optional; each with `title_index`, `title_type`, `duration_secs`, `chapter_count`, `is_main_feature`, `display_name`, `season_number` (`int | null`, `>= 0`; `0` = Specials), `episode_number` (`int | null`, `>= 1`), `episode_end_number` (`int | null`, `>= episode_number` for 2-part episodes), `episode_name` (`str | null`, max 200 chars), `tmdb_episode_id` (`int | null`, `>= 1`), `audio_tracks[]`, `subtitle_tracks[]`, `chapters[]`). Note: if `episode_number` is set, `season_number` is required; if `episode_end_number` is set, `episode_number` is required and `episode_end_number >= episode_number`.
- **Responses:**
  - `201 Created`: new disc created (`status: "unverified"`).
  - `200 OK`: existing disc updated/verified/disputed (`verified`, `disputed`, or `unverified` after identifying `pending_identification`).
  - `400 Bad Request`: `invalid_submission` or `validation_error` (>999 or duplicate chapter indices).
  - `404 Not Found`: referenced `disc_set_id` not found.
  - `409 Conflict`: `identity_conflict` (aliases point to different discs).
  - `422 Unprocessable Entity`: schema failure or `disc_number > total_discs`.
  - `429 Too Many Requests`: confirmation cooldown (`{"error": "...", "retry_after": 3600}`) or rate limit.

### `POST /v1/disc/register` *(Authenticated)*

Register an untitled disc fingerprint (`status: "pending_identification"`, no `release`). Used by ARM and `ovid scan` when no title is available.

- **Body:** `{ "fingerprint": "...", "format": "DVD", "disc_label": "...", "fingerprint_aliases": [] }`.
- **Responses:** `201 Created` (`DiscSubmitResponse`) | `409 Conflict` (fingerprint already exists or `identity_conflict`).

### `PATCH /v1/disc/{fingerprint}` *(Authenticated)*

Update disc metadata (`edition_name`, `region_code`, `upc`, `disc_label`, `disc_side` (`1` | `2`), `aspect_ratio` (`"16:9"` | `"4:3"`), `disc_number`, `total_discs`, `disc_set_id`, `edit_note`). Passing explicit `null` for nullable fields (`edition_name`, `disc_label`, `disc_side`, `aspect_ratio`, `disc_set_id`) clears them. Records `disc_edits` audit entries.

- **Responses:** `200 OK` (`DiscLookupResponse`) | `404 Not Found` (`disc` or `disc_set_id` not found) | `409 Conflict` (`integrity_error`) | `422 Unprocessable Entity`.

### `PATCH /v1/disc/{fingerprint}/titles` *(Authenticated)*

Update per-title episode mappings and `title_type` on an existing disc (`DiscTitlesPatchRequest`: `titles[]` with `title_index` required plus any of `title_type`, `season_number`, `episode_number`, `episode_end_number`, `episode_name`, `tmdb_episode_id`, and optional `edit_note`). Uses Pydantic `model_fields_set` semantics: omitted fields are left unchanged, while passing explicit `null` clears the corresponding nullable field. Records `disc_edits` audit entries.

- **Responses:** `200 OK` (`DiscLookupResponse`) | `404 Not Found` (`disc` or referenced `title_index` not found) | `405 Method Not Allowed` (`mirror_mode` on read-only mirrors) | `422 Unprocessable Entity` (invalid episode ordering/dependency or schema failure).

### `POST /v1/disc/{fingerprint}/dispute` *(Authenticated)*

Explicitly flag a disc (`verified` or `unverified`) as `disputed` with a reason.

- **Body:** `{ "reason": "..." }`.
- **Responses:** `200 OK` | `404 Not Found` | `409 Conflict` (invalid state).

### `GET /v1/disc/disputed`

Paginated list of disputed discs (`?limit=50&offset=0`). Returns `DisputedDiscsResponse`.

### `POST /v1/disc/{fingerprint}/resolve` *(Authenticated, role `trusted` | `editor` | `admin`, or submitter `reject`)*

Resolve a `disputed` disc (`action`: `"verify"` → `verified`, or `"reject"` → `unverified`) with optional `reason`. The original submitter (`submitted_by`) may call this endpoint with `action: "reject"` only (to clear their own `bad_import` dispute). Closes any open community votes in the active `dispute_round`.

- **Responses:** `200 OK` | `403 Forbidden` (`forbidden`) | `404 Not Found` | `409 Conflict` (`invalid_state`).

### `POST /v1/disc/{fingerprint}/vote` *(Authenticated)*

Cast or update a community vote (`"approve"`, `"reject"`, or `"abstain"`) with an optional `rationale` on a `disputed` disc in the active `dispute_round`. Weighted by voter role (`contributor` = `1`, `trusted` = `2`, `editor`/`admin` = `3`; `abstain` = `0`). Automatically resolves the disc when `total_voters >= 3` non-abstaining voters and winning weight `>= 4` with `>= 2×` opposing weight (see [ADR-0003](adr/0003-community-edit-voting.md)). Returns `DiscVoteSummaryResponse`.

- **Body:** `{ "vote": "approve" | "reject" | "abstain", "rationale": "..." }` (`rationale` optional).
- **Responses:** `200 OK` (`DiscVoteSummaryResponse`) | `401 Unauthorized` (`unauthorized`) | `403 Forbidden` (`self_vote_forbidden` when the original submitter `submitted_by` votes `approve`) | `404 Not Found` (`not_found`) | `409 Conflict` (`invalid_state` when the disc is not `disputed`) | `422 Unprocessable Entity` (invalid vote choice or schema failure).

### `GET /v1/disc/{fingerprint}/votes`

Return the current `dispute_round` vote tally and individual `DiscVoteItem` records for a disc (`DiscVoteSummaryResponse`: `fingerprint`, `status`, `dispute_round`, `approve_weight`, `reject_weight`, `total_voters`, `abstain_count`, `votes` list of `DiscVoteItem`).

- **Responses:** `200 OK` (`DiscVoteSummaryResponse`) | `404 Not Found` (`not_found`).

### `GET /v1/disc/{fingerprint}/edits`

Audit log of edits on a disc (`DiscEditsListResponse`), including `edit_type`, `field_changed`, `old_value`, `new_value`, `edit_note`, `created_at`, `user_id`, `username`, and `display_name`.

### `GET /v1/disc/upc/{upc}`

Look up discs sharing a UPC/EAN barcode (`UpcLookupResponse`).

---

## Sets (`/v1/set`)

### `POST /v1/set` *(Authenticated)*

Create a multi-disc set (`release_id`, `edition_name`, `total_discs`). Returns `201 Created` | `404 Not Found` | `422 Unprocessable Entity`.

### `GET /v1/set?q=&page=1`

Search sets by release title or edition name using multi-token and trigram/fuzzy matching. Returns `200 OK` | `400 Bad Request`.

### `GET /v1/set/{set_id}`

Fetch a set (`id`, `release_id`, `release_title`, `release_year`, `edition_name`, `total_discs`) and its member disc summaries (`SiblingDiscSummary`: `fingerprint`, `disc_number`, `format`, `edition_name`, `disc_label`, `disc_side`, `aspect_ratio`, `main_title`, `duration_secs`, `track_count`, `season_number`, `episode_range`; unverified discs keep structural fields, `season_number`, and `episode_range` redacted as `null`). Returns `200 OK` | `404 Not Found` | `422 Unprocessable Entity`.

### `PATCH /v1/set/{set_id}` *(Authenticated)*

Update `edition_name` (passing `null` clears it), `total_discs`, `add_disc_fingerprint`, or `disc_number` on a set. Returns `200 OK` | `404 Not Found` | `409 Conflict` | `422 Unprocessable Entity`.

---

## Stats (`/v1/stats`)

### `GET /v1/stats`

Returns privacy-preserving aggregate catalog counts (`movies_count`, `tv_shows_count`, `specials_count`, `total_discs`, `total_sets`, `total_titles`, `total_tracks`, `total_chapters`, `total_edits`), format/status breakdowns (`discs_by_format`, `discs_by_status`), and lookup counters (`total_lookups`, `disc_lookups`, `disc_lookup_hits`, `upc_lookups`). When `REDIS_URL` is configured, lookup counter increments are buffered in Redis and flushed to PostgreSQL periodically. On mirror instances (`OVID_MODE=mirror`), lookup counters are not incremented.

---

## Search (`/v1/search`)

### `GET /v1/search?q=&type=&year=&page=1`

Search releases and their attached disc summaries using multi-token and trigram/fuzzy matching (using a SQL fast path for broad or unfiltered queries).

**Response (`200 OK`, `SearchResponse`):**

```json
{
  "request_id": "req_...",
  "results": [
    {
      "id": "uuid",
      "title": "The Matrix",
      "year": 1999,
      "content_type": "movie",
      "tmdb_id": 603,
      "disc_count": 1,
      "discs": [
        {
          "fingerprint": "dvdread1-...",
          "format": "DVD",
          "edition_name": "Widescreen",
          "disc_number": 1,
          "status": "verified"
        }
      ]
    }
  ],
  "page": 1,
  "total_pages": 1,
  "total_results": 1
}
```

---

## Auth (`/v1/auth`)

| Method & Path | Auth | Purpose |
|---|---|---|
| `GET /v1/auth/{provider}/login` | Public | Start OAuth (`github`, `google`, `apple`; accepts `web_redirect_uri` and `link_token`) |
| `GET /v1/auth/{provider}/callback` | Public | OAuth callback (`apple` accepts both `POST` `form_post` and `GET`); redirects with `?code=` or `?error=email_conflict&pending_link_id=` |
| `GET /v1/auth/mastodon/login` | Public | Start Mastodon OAuth (`?domain=...`, optional `web_redirect_uri`) |
| `GET /v1/auth/mastodon/callback` | Public | Mastodon OAuth callback |
| `GET /v1/auth/indieauth/login` | Public | Start IndieAuth (`?me=...`; `404` unless `OVID_ENABLE_INDIEAUTH` enabled) |
| `GET /v1/auth/indieauth/callback` | Public | IndieAuth PKCE callback with SSRF IP-pinning (`404` unless enabled) |
| `POST /v1/auth/exchange` | Public | Exchange single-use `?code=` JSON `{ "code": "..." }` for `{ "token", "user" }` and set `HttpOnly` `ovid_session` cookie |
| `POST /v1/auth/logout` | Public | Clear `ovid_session` cookie (`204 No Content`, `Cache-Control: no-store`) |
| `GET /v1/auth/pending-link/{pending_link_id}` | Public | Check whether a pending confirm-gated merge ID is valid (`200 {"valid": true}` or `404`) |
| `GET /v1/auth/me` | Auth | Return `{ "id", "username", "display_name", "role", "email_verified" }` (`Cache-Control: no-store`) |
| `GET /v1/auth/providers` | Auth | Return `{ "providers": [...] }` linked to the current user (`Cache-Control: no-store`) |
| `POST /v1/auth/link/{provider}` | Auth | Start confirm-gated provider link (`github`, `google`, `apple`, or `mastodon` with `?domain=...`; `mode=json` returns `{ "authorize_url" }`, otherwise a browser redirect; `mastodon` without a domain and `indieauth` return `400 link_requires_domain`) |
| `DELETE /v1/auth/unlink/{provider}` | Auth | Unlink a provider (`400 cannot_unlink_last` if only one remains) |

All `/v1/auth/*` responses set `Cache-Control: no-store` via `AuthHardeningMiddleware`, and browser form-POST redirects use `303 See Other`.

---

## Sync (`/v1/sync`)

Mirror sync endpoints are normatively specified in [Sync Protocol v1](sync-spec.md):

- `GET /v1/sync/head` — current `seq`, `timestamp`, `protocol_version`, and `counts`. `seq` uses `effective_head_seq()` (`max(global_seq.current_seq, sync_state.last_seq)`), so a synced Tier-2 mirror advertises its replicated sequence number to downstream mirrors.
- `GET /v1/sync/diff?since={seq}&limit={n}` — incremental `SyncDiffRecord` stream.
- `GET /v1/sync/snapshot` — metadata (`url`, `sha256`, `snapshot_seq`, `record_count`, `generated_at`, `size_bytes`) pointing to `https://snapshots.oviddb.org/` (`404` until first snapshot).

---

## Federation (`/v1/federation`)

Operator endpoints for managing the local `federation_outbox` queue when running with `OVID_MODE=federated` (see [How to run a federated node](federation.md) and [ADR-0004](adr/0004-federated-node-mode.md)).

- **Authentication & Role:** Requires `editor` or `admin` role.
- **Mode Guard:** Returns `404` (`federation_disabled`) when `OVID_MODE` is not `federated`.

| Method | Path | Description |
|---|---|---|
| `GET` | `/v1/federation/outbox` | List outbox items (optional `status` filter, e.g. `pending`, `conflict`, `synced`, `dismissed`). |
| `POST` | `/v1/federation/outbox/{item_id}/retry` | Reset a `conflict` outbox item back to `pending` so the next sync cycle re-attempts pushing it. |
| `POST` | `/v1/federation/outbox/{item_id}/dismiss` | Mark a `conflict` outbox item as `dismissed` to accept canonical state. |

---

## Error Envelopes

OVID returns JSON errors in one of three shapes depending on the layer:

1. **Application handlers (disc/set/search):** `{ "request_id": "...", "error": "<code>", "message": "..." }`
2. **Auth & Sync FastAPI `HTTPException`s:** `{ "detail": "..." }`
3. **Mirror read-only middleware (`OVID_MODE=mirror`):** HTTP `405` `{ "error": "mirror_mode", "message": "..." }`

Common status codes: `400` (`invalid_submission`, `validation_error`, `link_requires_domain`, `cannot_unlink_last`), `401` (`unauthorized`), `403` (`forbidden`, `insufficient_trust`, `self_vote_forbidden`), `404` (`not_found`, `federation_disabled`), `405` (`mirror_mode`), `409` (`identity_conflict`, `invalid_state`, `email_conflict`, `pending_link_invalid`), `422` (Pydantic validation), `429` (`rate_limited`), `501` (provider not configured), `504` (`gateway_timeout`).

---

## Rate Limits & Anti-Sybil Cooldowns

| Scope | Default Limit | Env Override / Fallback |
|---|---|---|
| Anonymous reads | `100/minute` | `OVID_UNAUTH_LIMIT` |
| Authenticated reads | `500/minute` | `OVID_AUTH_LIMIT` |
| Authenticated writes (`POST`/`PATCH`/`DELETE`) | `20/minute;300/hour` | `OVID_AUTH_WRITE_LIMIT` |
| Redis-outage in-memory fallback | `60/minute` | Automatic fail-open |
| Per-IP disc confirmation cooldown | `5/hour`, `20/day` | PostgreSQL `disc_edits` IP-hash check |

See [Privacy Policy](privacy.md) for how IP prefixes are HMAC-hashed for anti-Sybil cooldowns.
