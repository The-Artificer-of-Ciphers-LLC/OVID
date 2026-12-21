# CLI & Configuration Reference (`ovid-arm`)

Technical reference for the `ovid-arm` package, CLI subcommands, environment variables, container bind mounts, JSON schemas, post-rip folder mappings, and fallback behavior (`v0.5.2`).

---

## Package & Installation

| Property | Value |
|---|---|
| Distribution name | `ovid-arm` |
| Version | `0.5.2` |
| Python import package | `ovid_arm` (avoids shadowing ARM's `/opt/arm/arm/` package) |
| Console entrypoint | `ovid-arm` (`ovid_arm.cli:main`) |
| Python requirement | `>=3.10` |
| Dependencies | `ovid-client>=0.5.2`, `click>=8.0`, `requests>=2.28`, `rich>=13.0` |
| License | `AGPL-3.0-or-later` |
| `v0.5.2` wheel URL | `https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/download/v0.5.2/ovid_arm-0.5.2-py3-none-any.whl` |

---

## Pre-Baked Docker Image (`ovid-arm`)

Published from `arm/Dockerfile` on release tags (`v*`) by `.github/workflows/release.yml` (`docker-arm` job).

| Property | Value |
|---|---|
| Image repository | `ghcr.io/the-artificer-of-ciphers-llc/ovid-arm` |
| Tags | `:<version>` (e.g. `0.5.2`), `:latest` |
| Architectures | `linux/amd64`, `linux/arm64` |
| Base image | `automaticrippingmachine/automatic-ripping-machine:latest` (`ARM_BASE_IMAGE` build arg) |
| Exposed web UI port | `8080` |
| Pre-installed packages | `ovid-client`, `ovid-arm` (installed into `/opt/arm/arm/ripper`) |

### Container Mount Points

| Container path | Purpose |
|---|---|
| `/etc/arm/config` | ARM configuration directory (`arm.yaml`, `apprise.yaml`). |
| `/home/arm/logs` | ARM rip and job logs. |
| `/home/arm/media` | Ripped output media directory. |
| `/home/arm/music` | Ripped audio CD output directory. |
| `/home/arm/ovid/state` | Persistent `pending.json` and `ovid_manifest_*.json` storage (`OVID_STATE_DIR`). |

### Default Image Environment Variables

| Variable | Default |
|---|---|
| `OVID_ENABLED` | `true` |
| `OVID_API_URL` | `https://api.oviddb.org` |
| `OVID_SUBMIT_MODE` | `register` |
| `OVID_STATE_DIR` | `/home/arm/ovid/state` |

---

## Deployment Artifacts

| Path | Target platform | Description |
|---|---|---|
| `deploy/docker-arm/` | Linux (Docker Compose v2) | Turnkey `docker-compose.yml` and `.env.example` using `ghcr.io/the-artificer-of-ciphers-llc/ovid-arm:latest` (with commented local `arm/Dockerfile` build). |
| `deploy/truenas/custom-app.docker-compose.yaml` | TrueNAS SCALE `24.10+` | Ready-to-paste Custom App YAML configured for `568:568` (`apps`), ZFS dataset paths, and `/dev/sr*` + `/dev/sg*` pass-through. |
| `deploy/truenas/ix-dev/community/ovid-arm/` | TrueNAS SCALE `24.10+` | Hosted Community App catalog package (`item.yaml`, `app.yaml`, `ix_values.yaml`, `questions.yaml`, `templates/docker-compose.yaml`) conforming to the `truenas/apps` schema. |

---

## CLI Subcommands

### `ovid-arm doctor`

Run diagnostic checks for OVID ARM integration.

```text
ovid-arm doctor [OPTIONS]
```

| Option | Default | Description |
|---|---|---|
| `--api-url TEXT` | `$OVID_API_URL` or `https://api.oviddb.org` | OVID API base URL. |
| `--token TEXT` | `$OVID_API_TOKEN` or `/home/arm/ovid/.ovid_token` | OVID API bearer token. |
| `--arm-dir TEXT` | `/opt/arm/arm/ripper` | Path to ARM's ripper directory. |
| `--state-dir TEXT` | `$OVID_STATE_DIR` or `/home/arm/ovid/state` | Path to OVID ARM state directory. |
| `--json` | `false` | Output results as JSON. |

Checks executed:

| Check | Pass condition | Warn condition | Fail condition |
|---|---|---|---|
| `ovid_client` | `ovid` importable | — | `ImportError` |
| `libdvdread` | `_find_libdvdread_library()` returns path | Library not found (`dvd1-*` fallback) | — |
| `api_health` | `GET /health` returns HTTP `200` | — | Non-200 status or request error |
| `api_token` | `GET /v1/auth/me` returns HTTP `200` | No token configured (read-only mode) | Non-200 status or request error |
| `arm_hook` | `identify_original.py` exists and defines `identify` or `identify_dvd` | `--arm-dir` directory not found | Missing `identify_original.py` or contract check failed |
| `state_dir` | Directory exists and is writable | Directory missing or not writable | — |

**Exit codes:** `0` if no check has status `fail`; `1` if any check has status `fail`.

---

### `ovid-arm install`

Install OVID integration for Docker staging or bare-metal ARM.

```text
ovid-arm install [OPTIONS]
```

| Option | Default | Description |
|---|---|---|
| `--mode [docker\|bare-metal]` | `docker` | Installation mode. |
| `--target TEXT` | `/home/arm/ovid` (`docker`), `/opt/arm/arm/ripper` (`bare-metal`) | Target directory for installation. |
| `--force` | `false` | Force overwrite of existing `identify_original.py` backup (`bare-metal` only). |

- `docker` mode copies `identify.py`, `identify_ovid.py`, `pending_queue.py`, `post_rip.py`, and `entrypoint_wrapper.sh` (mode `0755`) into `--target` and creates `<target>/state/`.
- `bare-metal` mode backs up `<target>/identify.py` to `<target>/identify_original.py` (when not already the OVID shim and passing the `identify`/`identify_dvd` AST check) and copies `identify.py`, `identify_ovid.py`, `pending_queue.py`, and `post_rip.py` into `--target`.

---

### `ovid-arm uninstall`

Restore ARM's original `identify.py` and remove OVID shim files (bare-metal).

```text
ovid-arm uninstall [OPTIONS]
```

| Option | Default | Description |
|---|---|---|
| `--target TEXT` | `/opt/arm/arm/ripper` | Target ARM ripper directory. |

Restores `identify_original.py` to `identify.py` if present, and deletes `identify_ovid.py`, `pending_queue.py`, `post_rip.py`, and `identify_original.py`.

---

### `ovid-arm lookup`

Fingerprint a disc and look it up in OVID.

```text
ovid-arm lookup DISC_PATH [OPTIONS]
```

| Argument / Option | Default | Description |
|---|---|---|
| `DISC_PATH` | *(required)* | Disc mount point or directory (e.g. `/mnt/dev/sr0`). |
| `--api-url TEXT` | `$OVID_API_URL` or `https://api.oviddb.org` | OVID API base URL. |
| `--json` | `false` | Output result as JSON. |

**Exit codes:** `0` on match; `1` on miss or error (outputs `{"match": false}` when `--json` is set).

---

### `ovid-arm rename`

Rename ripped tracks in `RIP_DIR` using an OVID manifest.

```text
ovid-arm rename RIP_DIR --manifest PATH [OPTIONS]
```

| Argument / Option | Default | Description |
|---|---|---|
| `RIP_DIR` | *(required)* | Directory containing ripped track files (`*_t00.mkv`, etc.). |
| `--manifest TEXT` | *(required)* | Path to the OVID manifest JSON file. |
| `--dry-run` | `false` | Preview planned renames without modifying files. |
| `--json` | `false` | Output rename plan as JSON array (`title_index`, `kind`, `source`, `destination`). |

---

### `ovid-arm pending list`

List locally queued unknown discs from `$OVID_STATE_DIR/pending.json`.

```text
ovid-arm pending list [OPTIONS]
```

| Option | Default | Description |
|---|---|---|
| `--state-dir TEXT` | `$OVID_STATE_DIR` or `/home/arm/ovid/state` | Path to OVID ARM state directory. |
| `--json` | `false` | Output pending discs as JSON array. |

---

### `ovid-arm pending submit`

Submit pending unknown discs to OVID and remove succeeded entries from `pending.json`.

```text
ovid-arm pending submit [OPTIONS]
```

| Option | Default | Description |
|---|---|---|
| `--fingerprint TEXT` | *(all)* | Submit only the matching fingerprint. |
| `--api-url TEXT` | `$OVID_API_URL` or `https://api.oviddb.org` | OVID API base URL. |
| `--token TEXT` | `$OVID_API_TOKEN` or `/home/arm/ovid/.ovid_token` | OVID API bearer token. |
| `--state-dir TEXT` | `$OVID_STATE_DIR` or `/home/arm/ovid/state` | Path to OVID ARM state directory. |
| `--auto` | `false` | Submit without prompting when `arm_title` and a `fingerprint_json` snapshot exist. |

Submits to `POST /v1/disc` when `fingerprint_json` is present, or `POST /v1/disc/register` otherwise. Removes an entry on HTTP `200`, `201`, or `409`.

**Exit codes:** `0` if all selected entries succeed (or queue is empty); `1` if token is missing, `--fingerprint` is not found, or any submission fails.

---

### `ovid-arm pending clear`

Clear pending unknown disc entries from `pending.json`.

```text
ovid-arm pending clear [OPTIONS]
```

| Option | Default | Description |
|---|---|---|
| `--fingerprint TEXT` | *(none)* | Remove only the matching fingerprint. |
| `--all` | `false` | Remove all pending entries. |
| `--state-dir TEXT` | `$OVID_STATE_DIR` or `/home/arm/ovid/state` | Path to OVID ARM state directory. |

**Exit codes:** `0` on success; `2` if neither `--fingerprint` nor `--all` is given; `1` if `--fingerprint` is not found.

---

## Environment Variables

### OVID Integration Variables

| Variable | Default | Description |
|---|---|---|
| `OVID_ENABLED` | `true` | Set to `false` to bypass OVID lookup and submission in `identify.py`. |
| `OVID_API_URL` | `http://ovid-prod-api:8000` (`docker-compose.arm.yml`), `https://api.oviddb.org` (`ovid-arm` CLI) | Base URL of the OVID API. |
| `OVID_API_TOKEN` | *(empty)* | Bearer JWT for authenticated submissions. Falls back to `/home/arm/ovid/.ovid_token`. |
| `OVID_SUBMIT_MODE` | `register` | Unknown-disc behavior on miss: `register` (`POST /v1/disc/register` + local queue), `auto` (full `POST /v1/disc` when ARM metadata exists, else `register`), or `off` (local queue only). |
| `OVID_STATE_DIR` | `/home/arm/ovid/state` | Directory for `pending.json` and `ovid_manifest_<id>.json` files. |
| `OVID_CLIENT_WHEEL` | `ovid_client-0.5.2-py3-none-any.whl` | Wheel filename inside `ARM_OVID_DIR` installed by `entrypoint_wrapper.sh`. |
| `OVID_NETWORK` | `ovid-prod_default` | External Docker network joined by `docker-compose.arm.yml`. |

### ARM & Docker Compose Variables

| Variable | Default | Description |
|---|---|---|
| `ARM_OVID_DIR` | `/home/arm/ovid` | Host directory containing staged OVID integration files. |
| `ARM_HOME` | `/home/arm` | Host path bound to `/home/arm`. |
| `ARM_MUSIC_DIR` | `/home/arm/music` | Host path bound to `/home/arm/music`. |
| `ARM_LOGS_DIR` | `/home/arm/logs` | Host path bound to `/home/arm/logs`. |
| `ARM_MEDIA_DIR` | `/home/arm/media` | Host path bound to `/home/arm/media`. |
| `ARM_CONFIG_DIR` | `/home/arm/config` | Host path bound to `/etc/arm/config`. |
| `ARM_OPTICAL_DEVICE` | `/dev/sr0` | Optical device path passed into the ARM container. |
| `ARM_CPUSET` | `2-7` | CPU cores pinned to the ARM container. |
| `ARM_UI_PORT` | `8080` | Host port mapped to container port `8080`. |
| `ARM_UID` | `1001` | UID for ripped media ownership. |
| `ARM_GID` | `1002` | GID for ripped media ownership. |

---

## Staged Files & Container Bind Mounts

All OVID file mounts in `docker-compose.arm.yml` set `create_host_path: false` so missing host files fail at `docker compose up` instead of creating empty directories.

| Host path (under `$ARM_OVID_DIR`) | Container path | Mode / Flags | Role |
|---|---|---|---|
| `identify.py` | `/opt/arm/arm/ripper/identify.py` | `rw` | Shim exporting `identify(job)`. |
| `identify_original.py` | `/opt/arm/arm/ripper/identify_original.py` | `rw` | Original ARM `identify.py` extracted from image. |
| `identify_ovid.py` | `/opt/arm/arm/ripper/identify_ovid.py` | `rw` | Fingerprinting, lookup, manifest, and submit helpers. |
| `pending_queue.py` | `/opt/arm/arm/ripper/pending_queue.py` | `rw` | Local JSON queue (`pending.json`). |
| `post_rip.py` | `/opt/arm/arm/ripper/post_rip.py` | `rw` | Post-rip episode and extras renamer. |
| `entrypoint_wrapper.sh` | `/entrypoint_wrapper.sh` | `ro`, `0755` | Installs wheels, checks `identify_original.py`, execs `/sbin/my_init`. |
| `$OVID_CLIENT_WHEEL` | `/home/arm/ovid/$OVID_CLIENT_WHEEL` | `ro` | `ovid-client` wheel installed at container boot. |
| `state/` | `/home/arm/ovid/state` | `rw` | Persistent `pending.json` and `ovid_manifest_*.json` storage. |

---

## Lookup Result & Sidecar Manifest JSON Schema

On a match, `arm/identify_ovid.py` extracts a structured dictionary and writes a sidecar manifest to `$OVID_STATE_DIR/ovid_manifest_<job_id or fingerprint>.json`.

### Top-Level Fields

| Field | Type | Present in | Description |
|---|---|---|---|
| `fingerprint` | `str` | Lookup + Manifest | Primary disc fingerprint. |
| `title` | `str \| null` | Lookup + Manifest | Release title. |
| `year` | `int \| null` | Lookup + Manifest | Release year. |
| `imdb_id` | `str \| null` | Lookup + Manifest | IMDb ID (e.g. `tt0123456`). |
| `tmdb_id` | `int \| null` | Lookup + Manifest | TMDB ID. |
| `confidence` | `str \| null` | Lookup only | Match confidence (`high`, `medium`, `low`). |
| `video_type` | `str \| null` | Lookup only | Raw OVID disc `format` value. |
| `disc_format` | `str \| null` | Lookup only | Raw OVID disc `format` value. |
| `content_type` | `str \| null` | Lookup + Manifest | Release `content_type` (`movie`, `tv_series`, etc.). |
| `arm_video_type` | `str` | Lookup + Manifest | `"series"` if `content_type == "tv_series"` or `episodes` is non-empty; otherwise `"movie"`. |
| `arm_disctype` | `str` | Lookup + Manifest | `"bluray"` if `disc_format` contains `"blu"` or `"uhd"`; otherwise `"dvd"`. |
| `edition_name` | `str \| null` | Lookup + Manifest | Edition label. |
| `disc_number` | `int \| null` | Lookup + Manifest | Disc index in a multi-disc set. |
| `total_discs` | `int \| null` | Lookup + Manifest | Total discs in the set. |
| `disc_set` | `dict \| null` | Lookup + Manifest | Disc set metadata object. |
| `episodes` | `list[object]` | Lookup + Manifest | Sorted by `title_index`. |
| `extras` | `list[object]` | Lookup + Manifest | Sorted by `title_index`. |

### `episodes` Item Schema

| Field | Type | Description |
|---|---|---|
| `title_index` | `int \| null` | MakeMKV/disc title index. |
| `season_number` | `int` | Season number. |
| `episode_number` | `int` | Starting episode number. |
| `episode_end_number` | `int \| null` | Ending episode number for multi-part tracks. |
| `episode_name` | `str \| null` | Episode title. |
| `episode_code` | `str` | Formatted as `SXXEXX` or `SXXEXX-EXX`. |
| `tmdb_episode_id` | `int \| null` | TMDB episode ID. |
| `duration_secs` | `int \| null` | Track duration in seconds. |

**`play_all` / `combined_episode` deduplication rule:** Any title with `title_type` equal to `"play_all"` or `"combined_episode"` is omitted from `episodes` when every `(season_number, episode_number)` pair in its range `[episode_number, episode_end_number]` is already covered by standalone episode titles on the same disc.

### `extras` Item Schema

Titles without `(season_number, episode_number)` whose `title_type` is not in `("episode", "combined_episode", "play_all", "main_feature")` and that have a `display_name` or `title_type` are included in `extras`:

| Field | Type | Description |
|---|---|---|
| `title_index` | `int \| null` | MakeMKV/disc title index. |
| `display_name` | `str \| null` | Human-readable extra title. |
| `title_type` | `str` | Extra classification string (empty string if unset). |
| `duration_secs` | `int \| null` | Track duration in seconds. |

---

## Post-Rip Folder Mapping

`arm/post_rip.py` matches files in `RIP_DIR` by trailing `_t<index>.<ext>` (ignoring hidden dotfiles) against `episodes` and `extras`:

- **Episodes:** `<rip_dir>/Season <season_number:02d>/<title> - <episode_code>[ - <episode_name>].<ext>`
- **Extras:** `<rip_dir>/<subfolder>/<display_name or "Extra XX">.<ext>`

| `title_type` | Target Subfolder |
|---|---|
| `behind_the_scenes` | `Behind The Scenes` |
| `deleted_scenes` | `Deleted Scenes` |
| `featurette` | `Featurettes` |
| `documentary` | `Featurettes` |
| `interview` | `Interviews` |
| `trailer` | `Trailers` |
| *(any other value)* | `Other` |

Destination filename collisions append ` (2)`, ` (3)`, etc. before the file extension.

---

## Pending Queue (`pending.json`) Entry Schema

Stored as a JSON array in `$OVID_STATE_DIR/pending.json` (deduplicated by `fingerprint`):

| Key | Type | Description |
|---|---|---|
| `fingerprint` | `str` | Primary disc fingerprint. |
| `fingerprint_aliases` | `list[str]` | Alias fingerprints discovered during parsing. |
| `disc_format` | `str` | ARM `disctype` string. |
| `disc_label` | `str` | Disc volume label. |
| `disc_path` | `str` | Mount or device path at record time. |
| `arm_title` | `str` | ARM-resolved title. |
| `arm_year` | `str` | ARM-resolved year. |
| `arm_imdb_id` | `str` | ARM-resolved IMDb ID. |
| `arm_video_type` | `str` | ARM-resolved video type. |
| `fingerprint_json` | `dict \| null` | Best-effort `to_fingerprint_json` structure snapshot. |
| `recorded_at` | `str` | ISO-8601 UTC timestamp. |

---

## Non-Blocking Fallback Matrix

| Condition | Behavior |
|---|---|
| `OVID_ENABLED=false` | Skips OVID lookup and submission; runs `identify_original.py` directly. |
| `libdvdread` unavailable | Falls back to `dvd1-*` DVD fingerprinting. |
| API timeout (`5s`) or unreachable | Logs warning, returns `None`, delegates to `identify_original.py`. |
| HTTP `404` (disc not in OVID) | Delegates to `identify_original.py`, then executes `OVID_SUBMIT_MODE`. |
| Confidence not `high` or `medium` | Ignores match and delegates to `identify_original.py`. |
| `high` or `medium` match | Populates ARM `job`, sets `job.hasnicetitle = True`, writes manifest, skips OMDB/TMDB. |

---

## Pre-Unmount Disc Snapshot Behavior (`arm/identify.py`)

`arm/identify_original.py` runs `umount` on `job.devpath` before returning from `original.identify(job)`. To preserve disc structure after unmount on an OVID lookup miss:

1. After `_try_ovid(job, disc_path)` misses and before delegating to `original.identify(job)`, `arm/identify.py` calls `capture_disc_snapshot(disc_path)` in `arm/identify_ovid.py` (best-effort, non-raising).
2. `capture_disc_snapshot(disc_path)` opens the mounted disc via `ovid.cli._open_disc(disc_path)` and captures `structure`, `identity_set`, and `fingerprint_json`.
3. After `original.identify(job)` returns:
   - In `OVID_SUBMIT_MODE=auto`, `submit_full_to_ovid(..., disc_snapshot=disc_snapshot)` builds the `POST /v1/disc` payload from the pre-captured `structure` and `identity_set` without re-opening `disc_path`.
   - When queuing an unknown disc to `$OVID_STATE_DIR/pending.json` (`OVID_SUBMIT_MODE=register`, `off`, or `auto` fallback), `record_pending_disc(..., fingerprint_json=...)` writes the pre-captured `fingerprint_json` directly.

---

## OVID REST API Endpoints Used

| Method | Endpoint | Auth | Purpose |
|---|---|---|---|
| `GET` | `/v1/disc/{fingerprint}` | No | Look up disc metadata (`5s` timeout). |
| `POST` | `/v1/disc/register` | Bearer JWT | Register unknown fingerprint as `pending_identification`. |
| `POST` | `/v1/disc` | Bearer JWT | Submit full disc structure and metadata (`OVID_SUBMIT_MODE=auto` and `pending submit`). |
| `GET` | `/health` | No | API health check (`ovid-arm doctor`). |
| `GET` | `/v1/auth/me` | Bearer JWT | Token verification (`ovid-arm doctor`). |

Full endpoint schemas: [REST API Reference](api-reference.md).
