# CLI Reference (`ovid-client`)

`ovid-client` (`0.5.2`, Python 3.10+) provides the `ovid` CLI for authenticating, fingerprinting, scanning, looking up, and submitting optical video discs.

For installation and OS library prerequisites (`libdvdread`), see [How to install ovid-client](installation.md).

## Configuration & Precedence

Values resolve in strict priority order:

1. **CLI flag** (e.g. `--api-url`, `--token`)
2. **Environment variable** (`OVID_API_URL`, `OVID_TOKEN`)
3. **Config file** (`${XDG_CONFIG_HOME:-~/.config}/ovid/config.toml`, mode `0600`)
4. **Built-in default** (`https://api.oviddb.org`)

| Environment Variable | Default | Purpose |
|---|---|---|
| `OVID_API_URL` | `https://api.oviddb.org` | API server base URL |
| `OVID_TOKEN` | — | Bearer JWT override |
| `OVID_WEB_URL` | `https://oviddb.org` | Web UI base URL used for disc links |
| `TMDB_ACCESS_TOKEN` | — | Optional TMDB Read Access Token (Bearer JWT) for `ovid submit` / `--wizard` |
| `TMDB_API_KEY` | — | Optional TMDB v3 API key (or JWT) for `ovid submit` / `--wizard` |
| `XDG_CONFIG_HOME` | `~/.config` | Base directory for `ovid/config.toml` |

`ovid` emits a warning to `stderr` when a stored JWT is within **7 days** of expiry.

## Commands

### `ovid login`

Opens a browser OAuth flow via a local `http://127.0.0.1:<port>` listener, exchanges the single-use code via `POST /v1/auth/exchange`, and stores the token in `config.toml` (`0600`).

| Option | Default | Description |
|---|---|---|
| `--provider` | `github` | OAuth provider (`github`, `google`, `apple`, `mastodon`) |
| `--domain` | — | Mastodon instance domain (required when `--provider mastodon`) |
| `--no-browser` | `false` | Print the login URL instead of opening a browser |
| `--api-url` | config/env | Override API base URL |

### `ovid logout`

Removes the stored token for the active server from `config.toml`.

| Option | Default | Description |
|---|---|---|
| `--api-url` | config/env | Override API base URL |

### `ovid whoami`

Queries `GET /v1/auth/me` and prints the authenticated user and role.

| Option | Default | Description |
|---|---|---|
| `--api-url` | config/env | Override API base URL |
| `--token` | config/env | Override Bearer JWT |

### `ovid scan [PATH]`

Scans an optical drive, ISO image, or `VIDEO_TS`/`BDMV` folder; looks up the fingerprint; and submits unknown discs.

| Option | Default | Description |
|---|---|---|
| `--wizard` | `false` | Prompt for TMDB match, edition name, and multi-disc set before `POST /v1/disc` |
| `--batch` | `false` | Scan a directory of ISOs/folders recursively with in-run deduplication |
| `--no-recursive` | `false` | With `--batch`, scan top-level entries only |
| `--wait` | `false` | Wait for a disc to be inserted into the optical drive |
| `--drive` | auto | Explicit optical drive device path |
| `--eject` | `false` | Eject optical disc after a successful scan |
| `--no-eject` | `false` | Suppress automatic ejection in `--wizard` sessions |
| `--tv-layout` | — | Comma-separated TV disc layout modes (`drop-alternates`, `same-episode-alternates`, `separate-alternates`, `combined-dup`, `drop-combined`, `consume-combined`) |
| `--label-titles` | `false` | Interactively label non-TMDB titles (extras, documentaries, etc.) in `--wizard` mode |
| `--region` | — | Blu-ray region code (`A`, `B`, or `C`; selects `bdmt` language variant) |
| `--dry-run` | `false` | Fingerprint and build payload without submitting |
| `-j`, `--json` | `false` | Emit machine-readable JSON output |
| `--api-url` | config/env | Override API base URL |
| `--token` | config/env | Override Bearer JWT |

In auto mode (without `--wizard`), if the disc has a non-empty volume label it submits to `POST /v1/disc` with that provisional title; otherwise it registers the fingerprint-only record via `POST /v1/disc/register` (`pending_identification`).

When scanning an optical drive with `--wizard`, `ovid` automatically ejects the disc when the wizard completes (pass `--no-eject` to keep the tray closed). For multi-disc sets (`Total discs > 1`), `ovid` also skips redundant set prompts, automatically searches for existing sets (showing imported disc slots and defaulting to the lowest missing slot), carries forward the season and next starting episode across discs, and ejects after every disc including the final disc.

**TMDB matching, TV episode mapping, DVD metadata & platform notes:**

- `ovid scan --wizard` and `ovid submit` search TMDB via `/search/multi` (both movies and TV series) with progressive partial-title fallback, pre-fill the first TMDB search prompt with a cleaned DVD volume title hint when available (`Volume:`), accept direct `movie:<id>`, `tv:<id>`, or full TMDB URLs, and allow confirming or overriding the **Content type** (`movie`, `tv_series`, `special`). Set `TMDB_ACCESS_TOKEN` or `TMDB_API_KEY` to enable TMDB lookup.
- **TV series episode matching & multi-disc layout carry-over:** When `content_type == "tv_series"`, `ovid scan --wizard` (and `ovid submit`) prompts for a Season number (`0` = Specials, `s`/`skip` to skip) and Starting episode number, fetches `/tv/{tmdb_id}/season/{season_number}` when TMDB credentials and `tmdb_id` are present, proposes duration- and structural-profile-matched `SxxEyy` (or `SxxEyy-Ezz` for standalone 2× runtime episodes) mappings while filtering bonus documentaries, Bonus Features "Play All" composites, unpaired duration outliers on twin-paired discs, and Play-All/composite episode titles without shifting individual episodes, and loops table display + `[a/c/m/e/s/u/#]` confirmation. Inline table commands include `a` (accept), `c #` / `combine #` / `split #` (toggle Title `#` between 1-ep and 2-ep, e.g. `c 0`), `m #` / `dup #` / `composite #` (toggle Title `#` as a non-consuming combined/Play-All duplicate), `#=1-2` / `# 1-2` / `#=s` / `# s` (set explicit range or drop inline, e.g. `0=1-2` or `2 1`), `#` (edit Title `#`), `n # <name>` / `n # <type>: <name>` (name and optionally type non-TMDB titles such as `n 2 doc: Making Of`), `x #` (drop one or more titles: `x 0`, `x 0 2 4`, `x 0,2,4`, `x 3-4`), `p same` / `p drop` (map detected alternate-cut pairs to the same episode or drop alternates), `u` (undo), `r` (reset), `e` (full row-by-row edit supporting `s`/`-` skip/clear, `b` back, and cascading episode defaults), `l` / `list` (re-render the table showing all disc titles including shorter unmapped bonus/menu titles as `(unmapped)` rows; episode-length unmapped titles are shown as `(unmapped)` automatically and shorter unmapped titles are summarized below the table), `s` (skip), and `?` (help). On Disc 1 of multi-disc sets, `ovid` detects matching-duration alternate-cut pairs, infers your mapping pattern, and prompts once on Disc 2 (`Apply Disc 1 layout pattern (...)? [Y/n]`) to carry it forward across Disc 2..N; you can also pass `--tv-layout` upfront (`drop-alternates`, `same-episode-alternates`, `separate-alternates`, `combined-dup`, `drop-combined`, `consume-combined`), or pass `--label-titles` to interactively label non-TMDB titles on any disc. Mapped discs include `season_number`, `episode_number`, `episode_end_number`, `episode_name`, and `tmdb_episode_id` on `titles[]`. See [How to map TV series episodes](tv-series.md).
- DVD IFO parsing extracts `disc_side` (`1` = Side A, `2` = Side B, VMG `0x002A`) and `aspect_ratio` (`4:3`/`16:9`, VTS `0x0200`) automatically and submits them in the payload.
- **Hybrid DVD-Audio discs** (containing both `AUDIO_TS` and `VIDEO_TS`) are automatically fingerprinted from `VIDEO_TS` using the standard DVD pipeline.
- On macOS, `ovid scan` reuses existing `/Volumes/...` mounts, retries transient drive spin-up errors, honors `--wait` when `--drive` is specified, and auto-discovers Homebrew `libdvdread.dylib`. If macOS blocks drive access with `EPERM`, grant Removable Volumes permission or mount the disc in Finder first (see [How to install ovid-client](installation.md)).

### `ovid eject`

Ejects the optical disc from the drive (uses `diskutil eject` / `drutil eject` on macOS, or `eject` on Linux).

| Option | Default | Description |
|---|---|---|
| `--drive` | auto | Explicit optical drive device path |

### `ovid fingerprint PATH`

Computes the deterministic fingerprint (`dvdread1-*` primary when `libdvdread` is available with `dvd1-*` alias; `bd2-*`/`uhd2-*` primary with `bd1-aacs-*`/`uhd1-aacs-*` alias).

| Option | Default | Description |
|---|---|---|
| `-j`, `--json` | `false` | Emit JSON including `fingerprint`, `fingerprint_aliases`, `disc_side`, `aspect_ratio`, `structure`, and normalized `titles` (with per-VTS `aspect_ratio`) |

### `ovid lookup FINGERPRINT`

Queries `GET /v1/disc/{fingerprint}` and renders metadata, titles, tracks, and chapters.

| Option | Default | Description |
|---|---|---|
| `--api-url` | config/env | Override API base URL |
| `--token` | config/env | Override Bearer JWT |

### `ovid submit PATH`

Interactive submission wizard for a disc folder, ISO, or drive.

| Option | Default | Description |
|---|---|---|
| `--region` | — | Disc region code |
| `--label-titles` | `false` | Interactively label non-TMDB titles (extras, documentaries, etc.) in wizard mode |
| `--api-url` | config/env | Override API base URL |
| `--token` | config/env | Override Bearer JWT |

### `ovid vote FINGERPRINT {approve|reject|abstain} [--rationale TEXT]`

Casts or updates your community vote on a `disputed` disc via `POST /v1/disc/{fingerprint}/vote` and prints the updated vote tally (and new disc status if consensus was reached).

| Argument / Option | Default | Description |
|---|---|---|
| `FINGERPRINT` | required | Target `disputed` disc fingerprint |
| `{approve\|reject\|abstain}` | required | Vote choice (`approve` → `verified`, `reject` → `unverified`, `abstain` = neutral) |
| `--rationale TEXT` | — | Optional explanation recorded with your vote |
| `-j`, `--json` | `false` | Emit machine-readable JSON output |
| `--api-url` | config/env | Override API base URL |
| `--token` | config/env | Override Bearer JWT |

## Python Client (`ovid.client`)

In addition to the CLI commands above, `ovid.client.patch_disc_titles(fingerprint, titles, edit_note=None)` calls `PATCH /v1/disc/{fingerprint}/titles` to update or clear per-title episode mappings programmatically.

## Exit Codes

| Code | Name | Meaning |
|---|---|---|
| `0` | `OK` | Command succeeded |
| `1` | `ERROR` | General, API, or authentication failure |
| `2` | `USAGE` | Missing required `PATH` with `--batch` |
| `10` | `no_disc` | No disc present in drive |
| `11` | `unreadable_disc` | Physical read or I/O failure |
| `12` | `data_disc` | Disc is not a DVD/Blu-ray/UHD video structure |
| `13` | `mount_refused` | OS refused or failed to mount disc/ISO |
| `14` | `drive_busy` | Optical drive locked or busy |
| `15` | `ambiguous_drive` | Multiple optical drives detected; pass `--drive` |
| `16` | `unparseable_bd` | Pure-UDF Blu-ray ISO could not be parsed |
| `20` | `batch_had_failures` | One or more items in `--batch` failed |

## JSON Output & Error Envelopes

With `-j`/`--json`, `ovid scan` emits a `ScanOutcome` JSON object (`status` in `known`, `miss_submitted`, `dry_run`, `pending_login`, plus `fingerprint`, `format`, and optional `url`, `payload`, `disc`, `submitted`). Batch mode emits `{ "total": N, "submitted": N, "known": N, "failed": N, "results": [...] }`.

Structured errors emit `{ "status": "error", "error": "<code_name>", "message": "..." }`.
