# How to integrate OVID with ARM

Integrate [OVID](https://oviddb.org) into [ARM (Automatic Ripping Machine)](https://github.com/automatic-ripping-machine/automatic-ripping-machine) using the Docker shim (`arm/identify.py` + `arm/identify_ovid.py` + `docker-compose.arm.yml`). OVID provides a deterministic disc-pressing lookup (title, edition, track layout, region) with a hard 5-second non-blocking fallback to ARM's existing TMDB/OMDb pipeline.

---

## How the Shim Works

1. **Fingerprint the disc:** `arm/identify_ovid.py` uses `Disc.from_path()` for DVDs (`dvdread1-*` primary when `libdvdread` is available, `dvd1-*` alias/fallback) and `BDDisc.from_path()` for Blu-ray / 4K UHD (`bd2-*`/`uhd2-*` primary with `bd1-aacs-*`/`uhd1-aacs-*` AACS alias).
2. **Look up (`GET /v1/disc/{fingerprint}`):** Queries the OVID API with a hard **5-second timeout** in `arm/identify_ovid.py` (never raises on network/API errors).
3. **Auto-register misses (`POST /v1/disc/register`):** When `OVID_API_TOKEN` is set and a disc is not yet in OVID, registers the fingerprint as `pending_identification`.
4. **Fallback:** On miss, low confidence, or timeout, `arm/identify.py` delegates cleanly to ARM's original `identify_original.py`.

### TV Series Episode Extraction

When OVID returns mapped titles (`season_number` and `episode_number` present), `arm/identify_ovid.py` includes an `"episodes"` list on the extracted result, sorted by `title_index` (or `"episodes": []` when no titles have episode mappings):

- `title_index` (`int`)
- `episode_code` (`"S01E01"` for single episodes, `"S01E01-E02"` for combined multi-part episodes)
- `season_number` (`int`)
- `episode_number` (`int`)
- `episode_end_number` (`int | null`)
- `episode_name` (`str | null`)
- `tmdb_episode_id` (`int | null`)
- `duration_secs` (`int | null`)

Composite titles (`title_type` of `"play_all"` or `"combined_episode"`) are automatically omitted from `"episodes"` when every episode in their range is already covered by standalone individual episode titles on the disc, preventing duplicate rips while preserving standalone 2-part episodes.

See [README](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/blob/main/README.md) for why OVID complements TMDB/OMDb, and [How to submit discs to OVID](submitting-discs.md) for contributing full metadata.

### `ovid-arm` CLI & Package

OVID ships an installable integration package under `arm/` (`ovid-arm`, installed in Python as `ovid_arm` so it never shadows ARM's `/opt/arm/arm/` package):

```bash
pip install ./arm
```

Or download the pre-built `ovid_arm-0.5.0-py3-none-any.whl` wheel directly from [GitHub Releases](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases).

Available commands:

| Command | Purpose |
|---|---|
| `ovid-arm install [--mode docker\|bare-metal] [--target DIR] [--force]` | Stage Docker overlay files (`--mode docker`, default `/home/arm/ovid`) or install directly into an existing ARM ripper directory (`--mode bare-metal`, default `/opt/arm/arm/ripper`). |
| `ovid-arm uninstall [--target DIR]` | Restore `identify_original.py` to `identify.py` and remove OVID shim files on bare-metal installs. |
| `ovid-arm doctor [--api-url URL] [--token TOKEN] [--arm-dir DIR] [--state-dir DIR] [--json]` | Verify `ovid-client`, `libdvdread` (`dvd1-*` fallback check), API `/health`, token `/v1/auth/me`, ARM `identify_original.py` contract, and writable state directory. |
| `ovid-arm lookup <disc_path> [--api-url URL] [--json]` | Fingerprint a disc and query OVID directly. |
| `ovid-arm rename <rip_dir> --manifest <path> [--dry-run] [--json]` | Organize MakeMKV/ARM output tracks into Plex/Jellyfin/Emby episode and extras folders using an OVID manifest. |
| `ovid-arm pending list [--state-dir DIR] [--json]` | List locally queued unknown discs stored in `$OVID_STATE_DIR/pending.json`. |
| `ovid-arm pending submit [--fingerprint FP] [--api-url URL] [--token TOKEN] [--state-dir DIR] [--auto]` | Submit queued unknown discs (interactively or with `--auto` using ARM's guess) and remove succeeded entries. |
| `ovid-arm pending clear [--fingerprint FP \| --all] [--state-dir DIR]` | Remove one or all entries from the local pending queue. |

### Post-Rip Plex/Jellyfin/Emby Renaming

When OVID matches a disc, `arm/identify_ovid.py` saves a per-disc manifest and `arm/post_rip.py` (or `ovid-arm rename`) maps MakeMKV track indices (`*_t00.mkv`, etc.) to standard media-server paths:

- **Episodes:** `Season XX/Show Name - SXXEXX - Episode Title.mkv` (including `SXXEXX-EXX` for combined multi-part episodes).
- **Non-TMDB Extras:** Mapped into `Behind The Scenes/`, `Deleted Scenes/`, `Featurettes/`, `Interviews/`, and `Trailers/`.

---

## Deploying the OVID shim into ARM

ARM currently has no plugin system, so OVID hooks in by bind-mounting a shim over ARM's own
`identify.py` (Docker) or installing into `/opt/arm/arm/ripper/` (bare-metal). The Docker container
is managed by `docker-compose.arm.yml` as a standalone Compose project named `ovid-arm`.

> **Upstream Proposal:** See [Upstream ARM Metadata Provider Proposal](arm-upstream-proposal.md) for the planned native `METADATA_PROVIDER=ovid` integration in upstream ARM.

### How the shim is wired

| Host file (staged in `$ARM_OVID_DIR`) | Mounted at | Role |
|---|---|---|
| `identify.py` | `/opt/arm/arm/ripper/identify.py` | The shim. Exports `identify(job)` — what ARM's `main.py` calls. Tries OVID first, delegates on miss. |
| `identify_original.py` | `/opt/arm/arm/ripper/identify_original.py` | Verbatim copy of ARM's own `identify.py`, extracted from the image. The shim delegates to this. |
| `identify_ovid.py` | `/opt/arm/arm/ripper/identify_ovid.py` | OVID lookup/fingerprint/submit helpers. |
| `pending_queue.py` | `/opt/arm/arm/ripper/pending_queue.py` | Local JSON queue for unknown discs (`$OVID_STATE_DIR/pending.json`). |
| `post_rip.py` | `/opt/arm/arm/ripper/post_rip.py` | Post-rip Plex/Jellyfin/Emby episode & extras renamer. |
| `entrypoint_wrapper.sh` | `/entrypoint_wrapper.sh` | Runs before ARM's init: installs `ovid-client` (and `ovid-arm` if staged), ensures state dir exists, then `exec`s `/sbin/my_init`. |
| `ovid_client-<version>-py3-none-any.whl` | same path under `/home/arm/ovid/` | Installed by the wrapper. |
| `state/` | `/home/arm/ovid/state` | Persistent local queue and manifest directory. |

### One-Command Docker Staging (`arm/install.sh`)

You can stage all required files and extract `identify_original.py` from the ARM image in one step:

```bash
./arm/install.sh                 # stages into ${ARM_OVID_DIR:-/home/arm/ovid}
./arm/install.sh --refresh-original  # re-extracts identify_original.py after pulling a new ARM image
```

Or use `ovid-arm install --mode docker` (or `--mode bare-metal` for non-Docker ARM installs).

### Operator setup

1. Stage the integration files on the ARM host (default `ARM_OVID_DIR=/home/arm/ovid`):

    ```bash
    scp arm/identify_ovid.py arm/identify.py arm/entrypoint_wrapper.sh \
        armhost:/home/arm/ovid/
    ```

2. Extract ARM's own `identify.py` from the image and stage it as `identify_original.py`:

    ```bash
    cid=$(docker create automaticrippingmachine/automatic-ripping-machine:latest)
    docker cp "$cid:/opt/arm/arm/ripper/identify.py" /home/arm/ovid/identify_original.py
    docker rm -f "$cid"
    ```

    Keep `arm/identify_original.py` in this repo in sync with whatever the deployed image
    contains — see [Refreshing the ARM image](#refreshing-the-arm-image).

3. Build and stage the client wheel:

    ```bash
    (cd ovid-client && python -m build --wheel)
    scp ovid-client/dist/ovid_client-*-py3-none-any.whl armhost:/home/arm/ovid/
    ```

4. Ensure the wrapper is executable — **Compose cannot `chmod` a bind mount**, so the host
   file's mode is what the container gets:

    ```bash
    chmod 755 /home/arm/ovid/entrypoint_wrapper.sh
    ```

5. Bring the OVID API stack up first. ARM joins its network as an *external* network, so
   Compose will not create it.

### Running ARM

```bash
docker compose -f docker-compose.arm.yml up -d      # start
docker compose -f docker-compose.arm.yml logs -f    # follow
docker compose -f docker-compose.arm.yml down       # stop and remove
```

ARM is deliberately a separate Compose project from `ovid-prod`, so `docker compose down` on
the API stack cannot kill a rip in progress, and hosts with no optical drive never have to
parse a service that demands `/dev/sr0` and `--privileged`.

Every OVID overlay mount sets `create_host_path: false`. A missing or misnamed staged file
therefore aborts `up` with a clear error, instead of Docker silently creating a *directory*
where a `.py` file belongs and ARM failing much later, mid-rip.

### Configuration

All host-specific values are environment variables with defaults — set them in a `.env`
beside the Compose file, or export them:

| Variable | Default | Purpose |
|---|---|---|
| `OVID_NETWORK` | `ovid-prod_default` | External network of the OVID API stack to join |
| `OVID_API_URL` | `http://ovid-prod-api:8000` | API base URL, resolved on that network |
| `OVID_API_TOKEN` | *(empty)* | JWT for authenticated auto-submission |
| `OVID_SUBMIT_MODE` | `register` | Unknown-disc behavior: `register` (`POST /v1/disc/register`), `auto` (full `POST /v1/disc` with ARM metadata), or `off` (local pending queue only) |
| `OVID_STATE_DIR` | `/home/arm/ovid/state` | Directory for `pending.json` and OVID rip manifests |
| `OVID_ENABLED` | `true` | Set `false` to bypass OVID entirely |
| `ARM_OVID_DIR` | `/home/arm/ovid` | Where the staged integration files live |
| `ARM_HOME`, `ARM_MUSIC_DIR`, `ARM_LOGS_DIR`, `ARM_MEDIA_DIR`, `ARM_CONFIG_DIR` | under `/home/arm` | ARM's standard data paths |
| `OVID_CLIENT_WHEEL` | `ovid_client-0.5.0-py3-none-any.whl` | Wheel filename to install |
| `ARM_OPTICAL_DEVICE` | `/dev/sr0` | Optical drive to pass through |
| `ARM_CPUSET` | `2-7` | CPU pinning for transcode load |
| `ARM_UI_PORT` | `8080` | Host port for ARM's web UI |
| `ARM_UID`, `ARM_GID` | `1001`, `1002` | Ownership of ripped media |

### Refreshing the ARM image

The image is intentionally **unpinned** (`:latest`). Pulling alone changes nothing — the
container must be recreated, and the vendored snapshot must be refreshed in the same pass:

```bash
# 1. Confirm no rip is in progress before recreating.
docker exec arm-rippers ps aux | grep -iE 'makemkv|handbrake|abcde'

# 2. Pull.
docker compose -f docker-compose.arm.yml pull

# 3. Re-extract identify_original.py from the NEW image (see step 2 above).
#    Skipping this runs the OLD identify.py against the NEW ARM internals.

# 4. Recreate.
docker compose -f docker-compose.arm.yml up -d
```

Step 3 is the one that bites. Because `identify_original.py` is mounted *over* the image's
copy, a stale snapshot both negates the upgrade for disc identification and risks running old
code against changed `arm.ripper.utils` / `arm.models` internals. After re-extracting, diff it
against `arm/identify_original.py` in this repo and commit any drift — and confirm upstream
still exports `identify(job)`, which is the only contract the shim depends on.

---

## Fallback Behavior

OVID is designed to be non-blocking — if it's unavailable, ARM continues normally:

| Scenario | Behavior |
|----------|----------|
| `libdvdread` unavailable | DVD fingerprinting falls back to OVID-DVD-1. ARM does not need to branch on this condition. |
| OVID API unreachable | `arm/identify_ovid.py` enforces a 5-second timeout and returns `None`. ARM falls back to TMDB/OMDb. |
| Disc not in OVID database | API returns `404`. ARM falls back to TMDB/OMDb. |
| Low confidence match | ARM ignores the result and falls back to TMDB/OMDb. |
| OVID returns a match | ARM uses OVID metadata. No TMDB/OMDb call needed for disc identification. |
| Network is completely offline | With a [local mirror](self-hosting.md), lookups still work. Without a mirror, falls back to TMDB/OMDb (which also requires internet). |

**Key design principle:** OVID failure should never block a rip. The lookup is always a best-effort enhancement to ARM's existing identification pipeline.

---

## Using a Local Mirror for Offline Ripping

For fully offline disc identification — no internet required during ripping:

1. **Set up an OVID mirror** on your local network. See the [Self-Hosting Guide](self-hosting.md) for step-by-step instructions.
2. **Point ARM at the mirror** by setting `OVID_API_URL` to your mirror's address.
3. **Rip without internet** — ARM queries your local mirror for disc metadata. The mirror syncs from the canonical server when internet is available, but lookups are entirely local.

This is the recommended setup for dedicated ripping stations or air-gapped environments.

```
┌───────────────┐     ┌──────────────┐     ┌───────────────────┐
│   ARM Server  │────▶│  OVID Mirror │────▶│  PostgreSQL (local)│
│  (ripping PC) │     │  (port 8000) │     │                   │
└───────────────┘     └──────┬───────┘     └───────────────────┘
                             │ (periodic sync when online)
                             ▼
                      ┌──────────────┐
                      │ api.oviddb.org│
                      │  (canonical) │
                      └──────────────┘
```

---

## Contributing Disc Data Back

When ARM rips a disc that isn't in the OVID database, you can submit full release metadata using the CLI or Web UI — see [How to submit discs to OVID](submitting-discs.md).

---

## API Endpoints Used by ARM

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| `GET` | `/v1/disc/{fingerprint}` | No | Look up disc metadata by fingerprint |
| `POST` | `/v1/disc/register` | Yes | Auto-register unknown disc as `pending_identification` (when `OVID_API_TOKEN` is set) |

Full API documentation: [API Reference](api-reference.md)

---

## Next Steps

- [Self-Hosting Guide](self-hosting.md) — set up a local OVID mirror
- [CLI Reference](cli-reference.md) — `ovid` command-line tool usage
- [Fingerprint Spec](fingerprint-spec.md) — how OVID-DVD-1 fingerprints work
- [Contributing](contributing.md) — submit disc data to the community database
