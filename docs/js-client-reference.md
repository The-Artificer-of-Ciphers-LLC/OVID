# JS/TS SDK Reference (`@oviddb/client`)

`@oviddb/client` (`0.5.2`, Node.js 20+) is the official ESM + TypeScript SDK for OVID. It provides pure-JavaScript optical disc fingerprinting (`OVID-DVD-1`, `OVID-BD-2`, and Tier-1 AACS) and a typed client for the OVID REST API with **zero runtime dependencies**.

For the underlying binary structures and hashing rules, see the [Disc Fingerprint Specification](fingerprint-spec.md). For REST endpoint schemas, see the [REST API Reference](api-reference.md).

---

## Installation

```bash
npm install @oviddb/client
```

| Requirement / Property | Value |
|---|---|
| Runtime | Node.js `>=20` |
| Module format | ESM (`"type": "module"`) |
| TypeScript types | Bundled (`./dist/index.d.ts`) |
| Runtime dependencies | `0` (uses Node.js built-in `node:fs/promises`, `node:path`, `node:crypto`, and global `fetch`) |
| License | `AGPL-3.0-or-later` |

---

## Fingerprinting API

All disc-reading functions operate on an extracted or mounted `VIDEO_TS` / `BDMV` directory path and do not require native `libdvdread` bindings.

### Auto-Detect Entry Point

#### `fingerprintDisc(discPath)`

Detects `BDMV` or `VIDEO_TS` (case-insensitively) under `discPath` and dispatches to `fingerprintBluRay(discPath)` or `fingerprintDvd(discPath)`.

- **Parameters:** `discPath: string` — path to a disc root, `VIDEO_TS` directory, or `BDMV` directory.
- **Returns:** `Promise<DvdFingerprintResult | BdFingerprintResult>`
- **Throws:** `Error` if neither `VIDEO_TS` nor `BDMV` is found.

```ts
import { fingerprintDisc } from "@oviddb/client";

const result = await fingerprintDisc("/Volumes/THE_MATRIX");
console.log(result.format, result.fingerprint);
```

---

### DVD (`OVID-DVD-1`)

#### `fingerprintDvd(discPath)`

Parses `VIDEO_TS.IFO` and all referenced `VTS_XX_0.IFO` files, detects hybrid DVD-Audio (`AUDIO_TS` + `VIDEO_TS`), and computes the `dvd1-*` fingerprint.

- **Parameters:** `discPath: string`
- **Returns:** `Promise<DvdFingerprintResult>`
  - `fingerprint: string` — 45-character `dvd1-<40 hex chars>`
  - `canonicalString: string` — `OVID-DVD-1|...` canonical input string
  - `format: "DVD"`
  - `discSide: number | null` — `1` (Side A), `2` (Side B), or `null` (VMG offset `0x2A`)
  - `aspectRatio: "4:3" | "16:9" | null` — primary VTS aspect ratio (VTS offset `0x200`)
  - `isHybridDvdAudio: boolean` — `true` when both `AUDIO_TS` and `VIDEO_TS` directories exist
  - `vmg` — parsed VMG metadata (`vtsCount`, `titleCount`, `discSide`)
  - `vtsList` — parsed per-VTS metadata array

#### Low-Level DVD Functions

| Symbol | Signature | Description |
|---|---|---|
| `parseVmgIfo` | `(buf: Uint8Array) => VmgInfo` | Parses `VIDEO_TS.IFO` (`vtsCount` at `0x3E`, `titleCount` from `TT_SRPT`, `discSide` at `0x2A`). |
| `parseVtsIfo` | `(buf: Uint8Array) => VtsInfo` | Parses `VTS_XX_0.IFO` (PGC durations with invalid BCD nibbles `>= 10` clamped to `0`, `nr_of_programs` chapters, audio/subtitle language codes, `aspectRatio` at `0x200`). |
| `buildDvdCanonicalString` | `(vmg: VmgInfo, vtsList: VtsInfo[]) => string` | Builds the `OVID-DVD-1|{vtsCount}|{titleCount}|...` canonical string. |
| `computeDvdFingerprint` | `(canonical: string) => string` | Computes `dvd1-${sha256(canonical).slice(0, 40)}`. |

---

### Blu-ray & 4K UHD (`OVID-BD-2` + Tier-1 AACS)

#### `fingerprintBluRay(discPath)`

Parses `BDMV/PLAYLIST/*.mpls`, selects canonical feature playlists, computes the `bd2-*` or `uhd2-*` primary fingerprint, and computes the Tier-1 AACS alias (`bd1-aacs-*` or `uhd1-aacs-*`) when `AACS/Unit_Key_RO.inf` is present.

- **Parameters:** `discPath: string`
- **Returns:** `Promise<BdFingerprintResult>`
  - `fingerprint: string` — `bd2-<40 hex chars>` or `uhd2-<40 hex chars>`
  - `canonicalString: string` — `OVID-BD-2|...` canonical input string
  - `format: "BD" | "UHD"`
  - `aacsFingerprint: string | null` — `bd1-aacs-<40 hex chars>` or `uhd1-aacs-<40 hex chars>`, or `null`
  - `fingerprintAliases: string[]` — includes `aacsFingerprint` when present
  - `playlists` — canonicalized playlist objects

#### Low-Level Blu-ray / UHD Functions

| Symbol | Signature | Description |
|---|---|---|
| `parseMpls` | `(buf: Uint8Array) => MplsPlaylist` | Parses a `.mpls` binary playlist (play items, clip IDs, `inTime`/`outTime`, audio/subtitle stream language codes, UHD video indicators). |
| `selectCanonicalPlaylists` | `(playlists: MplsPlaylist[]) => MplsPlaylist[]` | Filters playlists `< 60.0s`, drops loop-padded decoys (`> 2` clip repeats), deduplicates identical `(clipId, inTime, outTime)` sequences (first wins), and sorts by `(-duration, clipSequence)`. |
| `buildBdCanonicalString` | `(playlists: MplsPlaylist[]) => string` | Builds the `OVID-BD-2|...` canonical string with sorted stream-count encoding. |
| `computeBdFingerprint` | `(canonical: string, isUhd: boolean) => string` | Computes `bd2-${sha256(canonical).slice(0, 40)}` or `uhd2-${sha256(canonical).slice(0, 40)}`. |
| `computeAacsFingerprint` | `(unitKeyBytes: Uint8Array, isUhd: boolean) => string` | Computes `bd1-aacs-${sha1(unitKeyBytes).slice(0, 40)}` or `uhd1-aacs-${sha1(unitKeyBytes).slice(0, 40)}`. |

---

### Episode Formatting

#### `formatEpisodeCode(seasonNumber, episodeNumber, episodeEndNumber?)`

Formats a TV series episode mapping using the canonical OVID convention:

- Single episode: `formatEpisodeCode(1, 1)` → `"S01E01"`
- Multi-part combined episode: `formatEpisodeCode(1, 1, 2)` → `"S01E01-E02"`

---

## REST Client (`OvidClient` & `OvidApiError`)

`OvidClient` wraps the OVID HTTP API using global `fetch` (Node.js 20+).

```ts
import { OvidClient, OvidApiError } from "@oviddb/client";

const client = new OvidClient({
  baseUrl: "https://api.oviddb.org", // default
  token: process.env.OVID_TOKEN,     // optional Bearer JWT for authenticated writes
});

try {
  const disc = await client.lookupDisc("dvd1-0123456789abcdef0123456789abcdef01234567");
  console.log(disc.status, disc.titles);
} catch (err) {
  if (err instanceof OvidApiError) {
    console.error(err.status, err.code, err.message, err.requestId);
  }
}
```

### `OvidApiError`

Thrown on any non-2xx API response.

| Property | Type | Description |
|---|---|---|
| `status` | `number` | HTTP status code (e.g. `401`, `403`, `404`, `409`, `422`, `429`) |
| `code` | `string \| undefined` | Application error code (e.g. `not_found`, `self_vote_forbidden`, `invalid_state`, `mirror_mode`) |
| `message` | `string` | Human-readable error message from `message` or `detail` |
| `requestId` | `string \| undefined` | Server `request_id` / `X-Request-ID` correlation ID |

### `OvidClient` Methods

#### Health & Auth

| Method | HTTP Endpoint | Auth | Description |
|---|---|---|---|
| `health()` | `GET /health` | Public | Check API health (`{ status: "ok" }`). |
| `whoami()` | `GET /v1/auth/me` | Required | Return the authenticated user (`id`, `username`, `display_name`, `role`, `email_verified`). |

#### Discs

| Method | HTTP Endpoint | Auth | Description |
|---|---|---|---|
| `lookupDisc(fingerprint)` | `GET /v1/disc/{fingerprint}` | Public | Look up a disc by primary fingerprint or alias (`dvd1-*`, `dvdread1-*`, `bd2-*`, `uhd2-*`, `bd1-aacs-*`, `uhd1-aacs-*`). |
| `lookupUpc(upc)` | `GET /v1/disc/upc/{upc}` | Public | Look up discs matching a UPC/EAN barcode. |
| `submitDisc(payload)` | `POST /v1/disc` | Required | Submit a new disc or identify a `pending_identification` record (including `titles[]` episode fields). |
| `registerDisc(payload)` | `POST /v1/disc/register` | Required | Register a fingerprint-only `pending_identification` disc. |
| `patchDisc(fingerprint, payload)` | `PATCH /v1/disc/{fingerprint}` | Required | Update disc-level metadata (edition, UPC, set membership, `disc_side`, `aspect_ratio`, `disc_label`). |
| `patchDiscTitles(fingerprint, payload)` | `PATCH /v1/disc/{fingerprint}/titles` | Required | Update title metadata and TV episode mappings (`season_number`, `episode_number`, `episode_end_number`, `episode_name`, `tmdb_episode_id`); explicit `null` clears nullable fields. |
| `getDiscEdits(fingerprint)` | `GET /v1/disc/{fingerprint}/edits` | Public | Retrieve the `DiscEdit` audit history for a disc. |
| `flagDispute(fingerprint, payload)` | `POST /v1/disc/{fingerprint}/dispute` | Required | Flag a disc entry as `disputed` with a reason. |
| `resolveDispute(fingerprint, payload)` | `POST /v1/disc/{fingerprint}/resolve` | Trusted+ | Moderator fast-path resolution (`verify` or `reject`). |
| `getDiscVotes(fingerprint)` | `GET /v1/disc/{fingerprint}/votes` | Public | Fetch community edit vote tally and ballots for the active dispute round. |
| `voteDisc(fingerprint, payload)` | `POST /v1/disc/{fingerprint}/vote` | Required | Cast or update a community edit vote (`approve`, `reject`, `abstain`) with optional `rationale`. |
| `listDisputed(params?)` | `GET /v1/disc/disputed` | Public | List currently disputed discs. |

#### Sets, Search & Stats

| Method | HTTP Endpoint | Auth | Description |
|---|---|---|---|
| `createSet(payload)` | `POST /v1/set` | Required | Create a multi-disc set. |
| `searchSets(params?)` | `GET /v1/set` | Public | Search multi-disc sets (`q`, `page`). |
| `getSet(setId)` | `GET /v1/set/{setId}` | Public | Retrieve a multi-disc set and its member discs. |
| `patchSet(setId, payload)` | `PATCH /v1/set/{setId}` | Required | Update multi-disc set metadata. |
| `search(params?)` | `GET /v1/search` | Public | Search discs by query (`q`, `type`, `year`, `page`). |
| `getStats()` | `GET /v1/stats` | Public | Retrieve database totals and breakdowns. |

#### Sync

| Method | HTTP Endpoint | Auth | Description |
|---|---|---|---|
| `getSyncHead()` | `GET /v1/sync/head` | Public | Retrieve `protocol_version`, `head_seq`, and `last_updated`. |
| `getSyncDiff(params?)` | `GET /v1/sync/diff` | Public | Fetch incremental `SyncDiffRecord` stream (`since`, `limit`). |
| `getSyncSnapshot()` | `GET /v1/sync/snapshot` | Public | Fetch latest snapshot metadata (`url`, `sha256`, `snapshot_seq`, `record_count`). |

---

## Cross-Language Fingerprint Parity

`@oviddb/client` is guaranteed to produce **bit-for-bit identical** fingerprints, canonical strings, and structural metadata (`fingerprint`, `canonicalString`, `format`, `discSide`, `aspectRatio`, `isHybridDvdAudio`, and `aacsFingerprint`) to Python `ovid-client` across:

- **DVD (`OVID-DVD-1`):** single-VTS, multi-VTS, empty-PGC, invalid-BCD nibble clamping, double-sided (`disc_side` `1` & `2`), `4:3` / `16:9` aspect ratios, and hybrid DVD-Audio (`AUDIO_TS` + `VIDEO_TS`).
- **Blu-ray & UHD (`OVID-BD-2` + Tier-1 AACS):** standard BD/UHD discs, short-menu filtering (`< 60s`), loop-padded decoys (`> 2` repeats), duplicate clip-sequence decoys, tie-break ordering, multi-language audio/subtitle stream encoding, and `AACS/Unit_Key_RO.inf` (`bd1-aacs-*` / `uhd1-aacs-*`).

Parity is enforced on every pull request and release by [`tests/test_js_parity.py`](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/blob/main/tests/test_js_parity.py), which builds binary IFO/MPLS fixtures using `ovid-client`'s Python fixture generators and invokes `js-client/dist/index.js` under Node.js to assert exact equality:

```bash
cd js-client && npm ci && npm run typecheck && npm run build && npm test
PYTHONPATH=api:ovid-client/src pytest tests/test_js_parity.py -v
```

> **Note:** `@oviddb/client` computes pure-JS structural fingerprints (`dvd1-*`, `bd2-*`, `uhd2-*`, `bd1-aacs-*`, `uhd1-aacs-*`). When `libdvdread` is installed, Python `ovid-client` additionally computes `dvdread1-*` as primary and registers `dvd1-*` as an alias; `OvidClient.lookupDisc()` resolves both seamlessly.
