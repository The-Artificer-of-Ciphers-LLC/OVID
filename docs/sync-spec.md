# OVID Mirror Sync Protocol Specification

**Status:** v1 normative (Phase 4)
**Protocol version:** 1
**Last updated:** 2026-11-30

The key words "MUST", "MUST NOT", "SHOULD", and "MAY" in this document are to be
interpreted as described in RFC 2119. A mirror implementation that satisfies every
MUST in this document is a **conformant mirror**; the reference implementation is
`api/scripts/sync.py` (daemon) against `api/app/routes/sync.py` (canonical).

> **Supersession.** This file is the normative specification of the OVID
> mirror-sync protocol. Where `docs/OVID-technical-spec.md` §12 differs, this
> file **supersedes** it: §12 is a pre-implementation sketch whose
> `op: upsert|delete` record envelope, `latest_seq` cursor, per-table diff
> records, and per-table `seq` columns do **not** exist in the shipped API and
> MUST NOT be implemented. The v1 record shape is a one-way public contract:
> once a snapshot is published, changing any field here requires a
> `protocol_version` bump and re-bootstrap of every mirror.

---

## 1. Scope & versioning

This specification covers the read-side replication protocol between the
canonical OVID server and self-hosted mirrors: the three `/v1/sync/*`
endpoints, the diff record schema, the CC0 snapshot format, the bootstrap
handshake, and the integrity/observability contract.

> **Federated mode (`OVID_MODE=federated`):** Federated nodes are fully compatible
> with Sync Protocol v1 (`protocol_version = 1`). In federated mode, `sync.py`
> runs a **push-then-pull** cycle: it first pushes queued `federation_outbox`
> items to the upstream canonical server (`SYNC_UPSTREAM_TOKEN`) and then runs the
> standard v1 pull (`GET /v1/sync/head`, `GET /v1/sync/diff`) with canonical-wins
> reconciliation. See [ADR-0004](adr/0004-federated-node-mode.md) and
> [How to run a federated node](federation.md).

- The wire protocol version is carried as an integer `protocol_version`
  field, currently **1**, in two places: the snapshot header line (§5) and
  the `/v1/sync/head` response (§2.1).
- The `/v1` URL prefix is the human-facing version signal; `protocol_version`
  is the machine-checked one.
- A mirror that observes `protocol_version` **different from the version it
  implements MUST refuse the feed** with a clear error naming the advertised
  and supported versions — it MUST NOT partially apply records from a
  protocol it does not understand.
- A `/v1/sync/head` response with **no** `protocol_version` field comes from
  a pre-v1 canonical; a v1 mirror MAY proceed (the v1 fields are additive
  optional). A snapshot header without `protocol_version: 1` MUST be refused.
- All protocol evolution within v1 is **additive-optional only**: consumers
  MUST ignore unknown fields, and missing optional fields MUST be treated as
  their documented defaults.

## 2. Endpoints

All three endpoints are unauthenticated (the data is CC0), read-only, and
rate-limited. A rate-limited caller receives **HTTP 429** with a `Retry-After`
header; the mirror's backoff loop (§9) covers this. The canonical server logs
the `User-Agent` of every request to these endpoints (§10).

### 2.1 `GET /v1/sync/head`

Current sequence position, protocol version, and row-count parity reference —
all computed in the same request so a mirror can pair them atomically with
`seq`.

| Field              | Type              | Presence               | Description |
|--------------------|-------------------|------------------------|-------------|
| `seq`              | integer           | always                 | Effective sequence number: `max(global_seq.current_seq, sync_state.last_seq)` (`0` if absent). Synced mirrors never mint local `GlobalSeq` values, so advertising `sync_state.last_seq` lets Tier-2 mirrors cascade `/diff` pulls from an upstream mirror. |
| `timestamp`        | string            | always                 | Server wall-clock, ISO-8601 UTC. Used as the staleness reference clock (§6). |
| `protocol_version` | integer           | always (v1 canonical)  | Wire protocol version; v1 canonicals emit `1`. |
| `counts`           | object \| absent  | optional (additive)    | Row-count parity reference; a pre-Phase-4 canonical omits it and the mirror MUST skip its parity check (§8). |
| `schema_revision`  | string \| null    | optional (additive)    | Current Alembic schema revision of the upstream server. |
| `min_schema_revision` | string \| null | optional (additive)    | Minimum Alembic schema revision required for a mirror to sync from this upstream (reference: `"900000000014"`). |
| `node_id`          | string \| null    | optional (additive)    | Upstream node's `install_uuid` from `sync_state` (`null` if unset). A mirror whose local `install_uuid` matches `node_id` MUST refuse sync to prevent self-sync loops. |

`counts` object:

| Field      | Type    | Description |
|------------|---------|-------------|
| `discs`    | integer | Count of discs with `status != "rejected"`. |
| `titles`   | integer | Count of titles joined through non-rejected discs. |
| `chapters` | integer | Count of chapters joined through non-rejected discs. |

All three counts use the **same rejected-exclusion rule as snapshots** (§5, §7)
so a mirror can compare them against its own non-rejected rows (§8).

### 2.2 `GET /v1/sync/diff?since={n}&limit={k}`

Paginated change feed of disc records, ordered by `seq_num` ascending,
emitting exactly the discs with `seq_num > since`.

Query parameters:

| Parameter | Required | Default | Constraints |
|-----------|----------|---------|-------------|
| `since`   | yes      | —       | integer ≥ 0; return records with `seq_num > since`. |
| `limit`   | no       | `100`   | integer ≥ 1; the server clamps it to **1000** regardless of the requested value. |

Response:

| Field        | Type                 | Description |
|--------------|----------------------|-------------|
| `records`    | array of disc records| Disc records (§3) with `seq_num > since`, ascending, at most the effective limit. |
| `next_since` | integer              | Highest `seq_num` in `records`, or `since` when `records` is empty. The consumer advances its cursor to this value. |
| `has_more`   | boolean              | `true` when a full page was returned — keep paging with `since = next_since` until `false`. |

The feed contains **no `op` field and no delete records** (that was the
superseded §12 sketch). Removal is expressed through `status: "rejected"` on a
disc record (§7). Every disc row visible to the feed has a non-null `seq_num`
by construction (`seq_num > since` never matches null).

### 2.3 `GET /v1/sync/snapshot`

Metadata for the newest published CC0 snapshot (§5). The canonical server
stores this metadata in its `sync_state` key/value table.

Response:

| Field          | Type           | Description |
|----------------|----------------|-------------|
| `snapshot_seq` | integer        | Global sequence number captured when the snapshot was generated. |
| `url`          | string         | Absolute `https` URL of the `.ndjson.gz` artifact. |
| `size_bytes`   | integer        | Size of the compressed `.gz` file. |
| `record_count` | integer        | Number of disc records in the snapshot body (header excluded). |
| `sha256`       | string         | Lowercase hex SHA-256 over the **compressed `.gz` file bytes**. Authoritative for gate 1 (§6). |
| `generated_at` | string \| null | ISO-8601 UTC generation timestamp; `null` when the canonical predates the staleness key. |

Presence contract: the five fields `url`, `snapshot_seq`, `size_bytes`,
`record_count`, and `sha256` are **all-or-404** — if any is missing from the
canonical's `sync_state` (no snapshot generated yet, or partial metadata),
the endpoint returns **HTTP 404** and the detail names the missing keys.
`generated_at` is an optional sixth key: it is served when present and `null`
otherwise; its absence MUST NOT by itself cause a 404.

## 3. Record schema

Every disc record — in `/v1/sync/diff` responses **and** in snapshot body
lines — has the identical shape below (field names verbatim, snake_case).
Producers MUST emit every field (serializers include defaults); consumers
MUST apply the listed default when a field is absent and MUST ignore unknown
fields (§1, additive-only evolution).

### 3.1 Disc record

| Field          | Type                    | Default | Notes |
|----------------|-------------------------|---------|-------|
| `type`         | string                  | `"disc"`| Record discriminator; v1 defines only `"disc"`. |
| `seq_num`      | integer                 | — (required) | Canonical global sequence position of this disc's last write. |
| `fingerprint`  | string                  | — (required) | Stable structural fingerprint; the mirror's upsert key. |
| `format`       | string                  | — (required) | Disc format identifier (opaque to the protocol). |
| `status`       | string                  | — (required) | Moderation status. `"rejected"` triggers the delete rule (§7); every other value is replicated verbatim. |
| `region_code`  | string \| null          | `null`  | |
| `upc`          | string \| null          | `null`  | |
| `disc_label`   | string \| null          | `null`  | |
| `disc_side`    | integer \| null         | `null`  | DVD side (`1` = Side A, `2` = Side B). |
| `aspect_ratio` | string \| null          | `null`  | Video aspect ratio (`"4:3"` or `"16:9"`). |
| `edition_name` | string \| null          | `null`  | |
| `disc_number`  | integer                 | `1`     | |
| `total_discs`  | integer                 | `1`     | |
| `disc_set_id`  | string \| null          | `null`  | Canonical UUID string of the set (legacy bare link; see §3.6). |
| `disc_set`     | object \| null          | `null`  | Nested set payload (§3.6). |
| `titles`       | array of title records  | `[]`    | §3.2. |
| `release`      | object \| null          | `null`  | §3.5 — see the releases[0] limitation below. |

**Known v1 limitation (multi-release flattening):** `release` carries at most
**one** release — the first linked release on the canonical disc. A disc
linked to two or more releases loses the rest in both the diff feed and
snapshots. Fixing this changes the record shape and therefore requires a
`protocol_version` bump (§1).

### 3.2 Title record

| Field             | Type                   | Default | Notes |
|-------------------|------------------------|---------|-------|
| `title_index`     | integer                | — (required) | |
| `is_main_feature` | boolean                | `false` | |
| `title_type`      | string \| null         | `null`  | |
| `display_name`    | string \| null         | `null`  | |
| `duration_secs`      | integer \| null        | `null`  | |
| `chapter_count`      | integer \| null        | `null`  | |
| `season_number`      | integer \| null        | `null`  | TV season (`0` = Specials; additive in `protocol_version = 1`). |
| `episode_number`     | integer \| null        | `null`  | Starting episode number (`>= 1`). |
| `episode_end_number` | integer \| null        | `null`  | Ending episode number for combined multi-part episodes (`>= episode_number`). |
| `episode_name`       | string \| null         | `null`  | Episode title (max 200 chars). |
| `tmdb_episode_id`    | integer \| null        | `null`  | Canonical TMDB episode ID (`>= 1`). |
| `tracks`             | array of track records | `[]`    | §3.3 — audio and subtitle tracks **unsplit**. |
| `chapters`        | array of chapter records | `[]`  | §3.4 — chapters travel nested, never as standalone records. |

### 3.3 Track record

| Field       | Type            | Default | Notes |
|-------------|-----------------|---------|-------|
| `index`     | integer         | — (required) | Track index within the title. |
| `track_type`| string          | — (required) | Observed values: `"audio"`, `"subtitle"`. |
| `language`  | string \| null  | `null`  | |
| `codec`     | string \| null  | `null`  | |
| `channels`  | integer \| null | `null`  | |
| `is_default`| boolean         | `false` | |

### 3.4 Chapter record

| Field             | Type            | Default | Notes |
|-------------------|-----------------|---------|-------|
| `chapter_index`   | integer         | — (required) | |
| `name`            | string \| null  | `null`  | Community-supplied chapter name. |
| `start_time_secs` | integer \| null | `null`  | |

Chapters have **no `seq_num` of their own** by design (Phase 3 D-06): they
sync by nested inheritance inside their title, and titles sync inside their
disc. There are no per-table sequence columns anywhere except `discs.seq_num`.

### 3.5 Release record (nested)

| Field                | Type            | Default | Notes |
|----------------------|-----------------|---------|-------|
| `title`              | string          | — (required) | |
| `year`               | integer \| null | `null`  | |
| `content_type`       | string          | — (required) | |
| `tmdb_id`            | integer \| null | `null`  | |
| `imdb_id`            | string \| null  | `null`  | |
| `original_language`  | string \| null  | `null`  | |

### 3.6 Disc-set record (nested)

| Field          | Type            | Default | Notes |
|----------------|-----------------|---------|-------|
| `id`           | string          | — (required) | Canonical UUID — the mirror MUST upsert the set by this id. |
| `edition_name` | string \| null  | `null`  | |
| `total_discs`  | integer         | `1`     | |

Set membership application:

- The mirror upserts the nested `disc_set` **before** writing the disc row
  (foreign-key ordering: releases → disc_sets → discs).
- A record carrying bare `disc_set_id` **without** the nested `disc_set`
  object (older canonical) leaves the disc's local membership **unchanged** —
  a mirror MUST NOT assign an unvalidated set id that could violate its own
  foreign key.
- A set create whose record carries no `release` (needed for the set's
  release link) MAY be skipped with a warning; it MUST NOT crash the batch.

### 3.7 Application semantics (upsert side)

A conformant mirror applies a non-rejected disc record (§7 takes precedence)
as follows:

1. Find-or-create the release: by `tmdb_id` when present, else by
   (`title`, `year`, `content_type`); create when neither matches. Link the
   disc to the release additively (never unlink).
2. Upsert the nested `disc_set` (§3.6), then upsert the disc by
   `fingerprint`, copying the scalar fields from the record.
3. **Wholesale-replace** the disc's titles: delete all existing titles for
   the disc together with their tracks and chapters, then insert the payload
   titles, tracks, and nested chapters verbatim. This is what makes canonical
   deletions (a removed title, a removed chapter name) propagate; an
   incremental merge is NOT conformant.

## 4. Sequence rules

- The canonical server maintains one global, monotonically increasing
  sequence counter. Every write that changes a disc stamps it with the new
  value; sequence numbers are never reused or decremented.
- Only the canonical server mints sequence numbers. A mirror MUST only
  **copy** `seq_num` values from the feed; it MUST NOT generate its own.
- The diff feed emits records with `seq_num > since` in ascending order
  (§2.2), so a conformant feed never delivers an out-of-order record. A
  mirror MUST still enforce monotonicity defensively.
- **Out-of-order rule (drop + re-pull):** when a record's `seq_num` is less
  than or equal to the highest sequence the mirror has accepted so far
  (its persisted cursor, or a higher record earlier in the same batch), the
  mirror MUST **drop that record, log a warning naming its `seq_num`, and
  finish the batch**. One bad record MUST NEVER stop a mirror, abort the
  batch, or crash the daemon. On the next cycle the mirror re-pulls from its
  persisted cursor (`last_seq`), which only ever advances to values the
  mirror accepted or the feed's `next_since`.
- **Pagination progress guard:** On each `/v1/sync/diff` page, a mirror MUST
  verify `next_since >= since` and, when `has_more` is `true`, `next_since > since`.
  If pagination regresses (`next_since < since`) or stalls (`has_more` with
  `next_since <= since`), the mirror MUST roll back any uncommitted transaction
  and abort the cycle rather than looping or regressing its cursor.
- The mirror's cursor persists durably in its own `sync_state` table under
  key `last_seq` (Appendix A) and is committed after each diff page, so an
  interrupted run resumes mid-feed.

## 5. Snapshot format

**Artifact.** One gzipped NDJSON file (`.ndjson.gz`):

- **Line 1 — header record** (exact fields, snake_case):

  | Field              | Type    | Description |
  |--------------------|---------|-------------|
  | `type`             | string  | Always `"snapshot_header"`. |
  | `protocol_version` | integer | Wire protocol version (§1); v1 emits `1`. |
  | `snapshot_seq`     | integer | Global sequence at generation time — bootstrap gate 3 sets the cursor to this (§6). |
  | `generated_at`     | string  | ISO-8601 UTC generation timestamp — the staleness input (§6). |
  | `record_count`     | integer | Number of disc lines that follow. |

- **Lines 2..N — disc records**, one per line, each exactly the §3 shape
  (byte-compatible with what `/v1/sync/diff` emits for the same disc). A
  mirror MUST be able to import a snapshot line through the same code path
  it uses for diff records.
- Body lines precede the header, the header is duplicated, or the header is
  missing → the file is malformed and MUST be rejected.
- **Content policy:** rejected discs are excluded (§7); disputed discs are
  included with their status. Disc rows with a null `seq_num` cannot be
  represented in the §3 shape and are excluded from snapshots, with a loud
  warning at generation time — the diff feed cannot emit them either, so
  snapshot/feed shape parity holds. `record_count` counts exactly the disc
  lines written.
- Discs are emitted in ascending `seq_num` order.

**Layout & hosting.**

```
https://snapshots.oviddb.org/<YYYY>/ovid-snapshot-<YYYYMMDD>.ndjson.gz
https://snapshots.oviddb.org/<YYYY>/ovid-snapshot-<YYYYMMDD>.ndjson.gz.sha256
https://snapshots.oviddb.org/latest          (symlink to the newest weekly)
https://snapshots.oviddb.org/<YYYY>/ovid-pgdump-<YYYYMM>.dump        (monthly)
https://snapshots.oviddb.org/<YYYY>/ovid-pgdump-<YYYYMM>.dump.sha256
```

- Weekly cadence: a new dated `.ndjson.gz` each week; `/v1/sync/snapshot`
  always points at the newest. Monthly, a formal CC0 release additionally
  ships a PostgreSQL custom-format (`pg_dump -Fc`) file.
- Dated files are immutable; `/latest` always resolves to the newest weekly
  artifact. Mirrors MAY pin an older dated file.
- Retention: the last **8 weekly** and last **12 monthly** artifacts.
- The file server MUST support HTTP Range requests (206 responses) so
  downloads are resumable (§6).
- **Sidecars:** every published artifact has a sibling `<name>.sha256` in
  `sha256sum` format — `"<hex digest>  <basename>\n"` — computed over the
  **compressed file bytes**. For the current snapshot, the
  `/v1/sync/snapshot` `sha256` field is authoritative; sidecars serve
  out-of-band verification of older/pinned files. When snapshot signing is
  configured, each artifact also has an optional `<name>.sig.json` detached
  hybrid `ML-DSA-87+Ed25519` signature sidecar (verified by Gate 0 in §6).

## 6. Bootstrap handshake

A mirror bootstraps from a snapshot into an **empty database only**. The
reference flow (`sync.py --bootstrap`), in order:

1. **Empty-database gate.** If the target database already contains any disc
   rows, the mirror MUST refuse to bootstrap (clear error, non-zero exit).
   There is no force flag; the operator wipes or points at a fresh database.
2. Fetch `/v1/sync/snapshot` (§2.3). If it 404s, no snapshot exists — stop.
3. The artifact `url` MUST use the `http` or `https` scheme; anything else
   (e.g. `file://`) MUST be refused.
4. **Staleness gate (before downloading).** Compute the snapshot's age as
   `head.timestamp − generated_at` — **server clock to server clock**, both
   from the canonical server, so mirror clock skew cannot fake freshness —
   and refuse the snapshot when the age exceeds the configured maximum
   (default **14 days**, configurable). A mirror MUST NOT import a snapshot
   older than that window; a dead snapshot cron must not silently pin
   mirrors onto ancient data. When `generated_at` is absent there is no
   verdict to make (not stale); when the head timestamp is unavailable
   (older canonical) the mirror MAY fall back to its local clock, with a
   warning that skew is possible.
5. **Resumable download.** Download the `.gz` to a local temp file whose
   name is never derived from the URL. Resume with plain RFC 7233 Range
   semantics: after an interruption, send `Range: bytes={size}-` with
   `If-Range` carrying the previously observed `ETag`/`Last-Modified`
   validator. Only a **206** response appends to the partial file; a **200**
   response at nonzero offset (Range ignored, or `If-Range` mismatch meaning
   the file was swapped mid-download) MUST truncate and restart from zero —
   stitching two generations of bytes is forbidden. A **416** means the
   partial file is at or past EOF and is treated as complete, with gate 1 as
   the arbiter.
6. **Gate 0 — hybrid PQC signature verification (optional / fail-closed when enabled).**
   Controlled by `--pubkey-bundle` (`SYNC_VERIFY_PUBKEY_BUNDLE`) and
   `--require-signature` (`SYNC_REQUIRE_SIGNATURE`) in `sync.py --bootstrap`:
   - If `--require-signature` (or truthy `SYNC_REQUIRE_SIGNATURE`) is set and
     no public key bundle path is configured, fail closed immediately with exit
     code `1` (nothing imported, untrusted partial file discarded).
   - When `--pubkey-bundle` / `SYNC_VERIFY_PUBKEY_BUNDLE` is configured, fetch
     `<snapshot_url>.sig.json` and verify both **FIPS 204 `ML-DSA-87`** and
     **`Ed25519`** signatures over the downloaded `.gz` raw bytes against the
     trusted `pubkey-bundle.json` (plus `version == 1`, `algorithm == "ML-DSA-87+Ed25519"`,
     `key_id` match when present in the bundle, and `sha256` match).
   - Any non-200 HTTP response for `.sig.json`, invalid JSON, signature/digest
     mismatch, or unavailable OpenSSL 3.5+ `ML-DSA-87` support MUST fail
     closed with exit code `1`, discard the untrusted download, and leave the
     database empty.
7. **Gate 1 — integrity.** SHA-256 over the downloaded compressed bytes MUST
   equal the API `sha256` field. Mismatch: discard, non-zero exit, nothing
   imported.
8. **Transactional import.** Import the body in **one transaction** through
   the same record-application path used for diffs (§3.7, §7). Any failure
   (malformed line, protocol error, gate failure) rolls the database back to
   empty and exits non-zero; a re-run restarts cleanly.
   **Gate 2 — counts.** After import, the local row counts MUST equal the
   header's `record_count` for discs and the sums of the nested `titles` /
   `chapters` arrays streamed from the file. Any inequality rolls back.
9. **Gate 3 — cursor.** Only after gates 0–2 pass, set the mirror's cursor
   (`last_seq`) to the header's `snapshot_seq` and commit. Then fall through
   to normal diff sync (§2.2) from that point.

The gates run in this strict order: when Gate 0 is enabled it MUST execute
before Gate 1, and Gate 3 MUST NOT happen before Gates 0–2 pass. After
bootstrap the mirror behaves exactly like a long-running mirror: scheduled diff
polling, §4 guards, §8 parity.

## 7. Rejected-exclusion rule

- Snapshots and monthly dumps **exclude** discs with `status: "rejected"`.
- The diff feed has no status filter: a disc rejected *after* a mirror
  bootstrapped arrives as an ordinary record carrying `status: "rejected"`.
- On such a record the mirror MUST **delete** its local disc (cascading to
  its titles, tracks, and chapters) and MUST NOT upsert it. The delete is
  idempotent — applying the same record again (or for an unknown
  fingerprint) is a no-op. This satisfies "not served, not resurrected".
- **Tier-2 cascading tombstones (`sync_tombstones`):** When a mirror processes a
  `status: "rejected"` record, it also upserts a row in `sync_tombstones`
  (`fingerprint`, `format`, `seq_num`, `rejected_at`). When that mirror serves
  `/v1/sync/diff` to a downstream Tier-2 mirror, `sync_tombstones` rows with
  `seq_num > since` are merged into the feed as `status: "rejected"` records
  (with live `discs` rows taking precedence on equal `seq_num`), so rejections
  propagate through Tier-2 cascades without retaining `discs` rows. Upserting a
  non-rejected disc deletes any prior tombstone for that `fingerprint`.
- The delete check runs **after** the §4 out-of-order guard, so a replayed
  stale rejected record can never delete a disc the canonical re-added at a
  higher sequence.
- Discs with any other status — including `"disputed"` — are replicated
  verbatim with their status; mirror-side consumers decide how to present
  them.

## 8. Parity & freeze

Row-count integrity check between mirror and canonical:

- After each sync cycle that ends caught-up (including idle cycles), when
  the head response carried `counts` (§2.1), the mirror compares its local
  disc/title/chapter row counts — computed with the **same
  rejected-exclusion rule** — against the canonical counts.
- A mismatch MUST be logged with both sides' counts and increment a
  persisted consecutive-mismatch streak; a match resets the streak to zero.
  A mismatch immediately after canonical writes is expected (in-flight
  tolerance), so the mirror **defers** rather than freezes.
- After **3 consecutive** mismatched caught-up cycles (reference threshold),
  the mirror MUST **freeze**: stop applying new diffs, keep serving the last
  known-good data, record the freeze reason, and fire the dead-man fail ping
  (§9). A frozen mirror applies nothing — it does not even fetch head/diff —
  until an operator intervenes.
- **Upstream sequence regression freeze:** If `head.seq < last_seq`, the mirror
  MUST freeze immediately (`frozen_reason` set to
  `"upstream seq regression: head_seq=<head> < last_seq=<last>"`), fire the
  dead-man fail ping (§9), and refuse to apply diffs until operator
  intervention (`sync.py --unfreeze`).
- There is **no auto-wipe, no auto-re-bootstrap, and no auto-unfreeze.** A
  mirror serving knowingly-divergent data is worse than a stale one; the
  operator decides between resume, targeted backfill, or wipe + re-bootstrap.
  The reference affordance is `sync.py --unfreeze`, which clears the freeze
  and the streak and nothing else.

## 9. Error handling & backoff contract

- On transient failures (network errors, 5xx, rate limits) the daemon uses
  **exponential backoff starting at 1 minute, doubling per consecutive
  failure, capped at 30 minutes**, resetting to the normal poll interval
  after any successful cycle. The daemon never gives up.
- The normal poll interval is configurable (reference default: 60 minutes).
- **Dead-man pings** (monitoring, e.g. Healthchecks.io):
  - Success URL: pinged after each healthy sync cycle (daemon) and after
    each completed dump (canonical generator). A missed ping within the
    check's period + grace means the process is dead.
  - Fail URL (with a `/fail` suffix): fired immediately on conditions the
    missing-success-ping would only catch late — mirror drift-freeze (§8),
    unexpected non-network daemon errors, and monthly pg_dump failure.
  - Ping URLs are bearer secrets: they travel **only** in environment
    variables (§11), MUST NOT be committed or logged (logs name the env var
    only), and a ping outage MUST NOT fail the sync or the dump — pings are
    best-effort and their errors are swallowed after logging.
  - An unset ping URL is a silent no-op (development default).

## 10. User-Agent convention

- Every request a mirror makes to `/v1/sync/*` MUST carry:

  ```
  User-Agent: ovid-sync-daemon/<version> (mirror; <install-uuid>)
  ```

  In `OVID_MODE=federated`, the daemon identifies itself as:

  ```
  User-Agent: ovid-sync-daemon/0.4.0 (federated; <install_uuid>)
  ```

  where `<version>` is the daemon's software version and `<install-uuid>` is
  an opaque, randomly generated per-install UUID with **zero auth meaning** —
  a log-correlation label only.
- The install UUID is generated once and persisted in the mirror's own
  database (Appendix A) so identity survives container rebuilds.
- The canonical server logs the `User-Agent` on every `/v1/sync/*` request.
- There is **no mirror registration endpoint** and no mirror table; mirror
  visibility is exactly this UA convention.

## 11. Environment variables (reference implementation)

Canonical (snapshot generator):

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATABASE_URL` | — (required) | Canonical database. |
| `SNAPSHOT_BASE_URL` | `https://snapshots.oviddb.org` | Prefix for published snapshot URLs. |
| `HEALTHCHECK_DUMP_PING_URL` | unset = no ping | Dump dead-man (secret). |
| `OVID_COMPOSE_PROJECT_DIR` | repo root | Where the monthly `pg_dump` runs its compose exec. |
| `OVID_DB_USER` / `OVID_DB_NAME` | `ovid` / `ovid` | Monthly pg_dump target. |
| `OVID_SIGNING_MLDSA87_KEY_PATH` | unset = unsigned | Optional `ML-DSA-87` private key PEM path for `.sig.json` signing (must pair with Ed25519 key). |
| `OVID_SIGNING_ED25519_KEY_PATH` | unset = unsigned | Optional `Ed25519` private key PEM path for `.sig.json` signing (must pair with ML-DSA-87 key). |
| `OVID_SIGNING_KEY_ID` | `ovid-snapshot-v1` | Key identifier recorded in generated `.sig.json` envelopes. |

Mirror:

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATABASE_URL` | — (required) | Mirror database. |
| `SYNC_SOURCE_URL` | `https://api.oviddb.org` | Canonical API base URL. |
| `SYNC_INTERVAL_MINUTES` | `60` | Poll interval (§9). |
| `SYNC_SNAPSHOT_MAX_AGE_DAYS` | `14` | Staleness window (§6). |
| `SYNC_VERIFY_PUBKEY_BUNDLE` | unset = skip Gate 0 | Path to trusted `pubkey-bundle.json` for Gate 0 `--bootstrap` verification (overridden by `--pubkey-bundle`). |
| `SYNC_REQUIRE_SIGNATURE` | `false` | When truthy (or `--require-signature`), fail closed (exit code `1`) if no pubkey bundle is configured (§6). |
| `HEALTHCHECK_SYNC_PING_URL` | unset = no ping | Daemon success dead-man (secret). |
| `HEALTHCHECK_SYNC_FAIL_URL` | unset = no ping | Daemon fail dead-man (secret). |

## Appendix A — `sync_state` keys

Both sides keep a key/value `sync_state` table (values ≤ 255 chars).

Canonical keys written by the snapshot generator in **one atomic commit**
after artifacts are fully written — the five required correspond 1:1 to
`/v1/sync/snapshot` (§2.3), the sixth is optional:

| Key | Role |
|-----|------|
| `snapshot_url` | required |
| `snapshot_seq` | required |
| `snapshot_size_bytes` | required |
| `snapshot_record_count` | required |
| `snapshot_sha256` | required |
| `snapshot_generated_at` | optional (staleness support) |

Mirror-local keys:

| Key | Role |
|-----|------|
| `last_seq` | Sync cursor (§4, §6 gate 3). |
| `install_uuid` | Per-install identity for the UA (§10). |
| `snapshot_dl_validator` | Cached `ETag`/`Last-Modified` for `If-Range` resume (§6). |
| `parity_mismatch_streak` | Consecutive mismatched parity cycles (§8). |
| `frozen_reason` | Present ⇔ mirror is frozen (§8); cleared only by the operator. |

## Appendix B — Error/edge behavior summary

| Condition | Canonical response | Conformant mirror behavior |
|-----------|--------------------|----------------------------|
| No snapshot published (any required key missing) | `404`, detail names missing keys | Stop bootstrap; try again later. |
| Rate limited | `429` + `Retry-After` | Backoff (§9); never a hard error. |
| `protocol_version` ≠ supported | (served; refusal is client-side) | Refuse feed / refuse snapshot, non-zero exit (§1). |
| Snapshot older than max age | (served; refusal is client-side) | Refuse before downloading (§6). |
| Gate 0 `.sig.json` missing/invalid or missing pubkey bundle with `--require-signature` | (served; refusal is client-side) | Fail closed (exit code `1`), discard untrusted download, leave DB empty (§6). |
| `status: "rejected"` in feed | (normal record) | Delete local disc, never upsert (§7). |
| `seq_num` ≤ cursor in feed | (should not occur) | Drop, warn, finish batch, re-pull next cycle (§4). |
| `head.seq < last_seq` (upstream regression) | (served; client-side freeze) | Freeze (`frozen_reason`), fire fail ping, refuse diffs until `--unfreeze` (§8). |
| `/v1/sync/diff` pagination regresses or stalls | (malformed feed) | Roll back transaction and abort cycle (§4). |
| Local or upstream `schema_revision` incompatible | (served; client-side refusal) | Refuse sync/bootstrap (`SchemaVersionError`), non-zero exit (§2.1). |
| `head.node_id` matches local `install_uuid` | (self-sync loop) | Refuse sync (`SyncLoopError`), non-zero exit (§2.1). |
| Unknown/extra fields | (additive evolution allowed) | Ignore (§1). |

---

*This normative specification (Sync Protocol v1) was cross-checked against `api/app/schemas.py`, `api/app/routes/sync.py`, `api/app/sync.py`, `api/scripts/sync.py`, and `api/scripts/dump_cc0.py`. If code and this text ever disagree, treat a `protocol_version` mismatch as the stop signal and open an issue.*
