# How to integrate OVID with ARM

This guide shows you how to deploy [OVID](https://oviddb.org) into [ARM (Automatic Ripping Machine)](https://github.com/automatic-ripping-machine/automatic-ripping-machine), connect to a canonical or local OVID server, manage unknown discs, rename ripped tracks for media servers, and maintain your ARM container.

## Prerequisites

- Python `3.10+` with `ovid-client>=0.5.2` and `ovid-arm==0.5.2` installed (see the [`ovid-arm` reference](ovid-arm-reference.md#package-installation)).
- For Docker ARM: Docker, Docker Compose `v2.0+`, and a running OVID API stack (or access to `https://api.oviddb.org`).
- For bare-metal ARM: write access to ARM's ripper directory (default `/opt/arm/arm/ripper`).
- An OVID API token (`OVID_API_TOKEN` or `/home/arm/ovid/.ovid_token`) if you want ARM to register or submit unknown discs.

> **Episode and extras details need a `verified` disc.** For an `unverified` disc, OVID returns the release title, year, and edition but withholds the title, chapter, and track layout until a second contributor confirms it. ARM can still name the rip, but episode mapping, extras, and `ovid-arm rename` have nothing to work from until then. See [About Verification and Moderation](moderation.md).

---

## How to install OVID into Docker ARM

If you run ARM in Docker using [`docker-compose.arm.yml`](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/blob/main/docker-compose.arm.yml):

1. Stage the OVID overlay files and `state/` directory into `${ARM_OVID_DIR:-/home/arm/ovid}`:

    ```bash
    ovid-arm install --mode docker
    ```

    Alternatively, if you have cloned the OVID repository, run `./arm/install.sh` to stage the files and extract `identify_original.py` in one step.

2. If you used `ovid-arm install --mode docker`, extract ARM's original `identify.py` from the container image as `identify_original.py`:

    ```bash
    cid=$(docker create automaticrippingmachine/automatic-ripping-machine:latest)
    docker cp "$cid:/opt/arm/arm/ripper/identify.py" /home/arm/ovid/identify_original.py
    docker rm -f "$cid"
    ```

3. Copy the `ovid-client` wheel into `/home/arm/ovid/` (matching `OVID_CLIENT_WHEEL`, default `ovid_client-0.5.2-py3-none-any.whl`):

    ```bash
    pip download --no-deps --dest /home/arm/ovid ovid-client==0.5.2
    ```

    Optionally place the `ovid_arm-0.5.2-py3-none-any.whl` wheel in `/home/arm/ovid/` as well; `entrypoint_wrapper.sh` installs it automatically on container startup.

4. Start the ARM container:

    ```bash
    docker compose -f docker-compose.arm.yml up -d
    ```

    Bring up your OVID API stack before starting ARM when joining a local Compose network (`OVID_NETWORK`). See [`docker-compose.arm.yml`](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/blob/main/docker-compose.arm.yml) and the [bind-mount reference](ovid-arm-reference.md#staged-files-container-bind-mounts) for all mount targets.

---

## How to install OVID into bare-metal ARM

If you run ARM directly on a host without Docker:

1. Install the OVID shim into ARM's ripper directory (default `/opt/arm/arm/ripper`):

    ```bash
    ovid-arm install --mode bare-metal --target /opt/arm/arm/ripper
    ```

    This backs up ARM's original `identify.py` to `identify_original.py` and copies `identify.py`, `identify_ovid.py`, `pending_queue.py`, and `post_rip.py` into the target directory. Pass `--force` to overwrite an existing `identify_original.py` backup.

2. To remove the OVID shim and restore ARM's original `identify.py`:

    ```bash
    ovid-arm uninstall --target /opt/arm/arm/ripper
    ```

---

## How to connect ARM to `api.oviddb.org` or a local mirror

Set `OVID_API_URL` (and `OVID_NETWORK` for Docker) in `.env` beside `docker-compose.arm.yml` or in your bare-metal environment:

- **If you use the public canonical server:**

    ```bash
    OVID_API_URL=https://api.oviddb.org
    ```

- **If you run a local OVID mirror:**

    1. Deploy a local mirror following [How to self-host an OVID mirror](self-hosting.md).
    2. Point `OVID_API_URL` at your mirror (for Docker Compose on the same host, `http://ovid-prod-api:8000` over `OVID_NETWORK=ovid-prod_default`).
    3. Restart the ARM container (`docker compose -f docker-compose.arm.yml up -d`).

---

## How to handle unknown discs and submit them later

Configure `OVID_SUBMIT_MODE` and authentication to control what ARM does when a disc is not found in OVID:

1. Provide a bearer token via `OVID_API_TOKEN` or `/home/arm/ovid/.ovid_token` (required for `register` and `auto` modes, and for `ovid-arm pending submit`).
2. Choose your `OVID_SUBMIT_MODE`:
    - `register` *(default)* — calls `POST /v1/disc/register` on miss to record the fingerprint as `pending_identification`, and queues the disc locally in `$OVID_STATE_DIR/pending.json` (when `OVID_STATE_DIR` is set).
    - `auto` — attempts a full `POST /v1/disc` submission using ARM's OMDB/TMDB metadata (`title`, `year`, `imdb_id`), falling back to `POST /v1/disc/register` if metadata is incomplete.
    - `off` — skips API submission on miss and only queues the disc locally in `$OVID_STATE_DIR/pending.json` (when `OVID_STATE_DIR` is set).

3. Review and submit locally queued unknown discs later:

    ```bash
    ovid-arm pending list
    ovid-arm pending submit          # prompts for title, year, content type, IMDb ID
    ovid-arm pending submit --auto   # submits non-interactively using ARM's metadata
    ```

4. Remove entries from the local queue without submitting:

    ```bash
    ovid-arm pending clear --fingerprint <fingerprint>
    ovid-arm pending clear --all
    ```

---

## How to rename ripped episodes and extras for Plex, Jellyfin, or Emby

When OVID matches a disc during a rip, it writes `ovid_manifest_<job_id>.json` into `$OVID_STATE_DIR` (default `/home/arm/ovid/state`). Use `ovid-arm rename` to organize the ripped tracks:

1. Preview the planned renames without modifying files:

    ```bash
    ovid-arm rename /path/to/rip_dir --manifest /home/arm/ovid/state/ovid_manifest_<id>.json --dry-run
    ```

2. Apply the renames:

    ```bash
    ovid-arm rename /path/to/rip_dir --manifest /home/arm/ovid/state/ovid_manifest_<id>.json
    ```

See the [`ovid-arm` reference](ovid-arm-reference.md#post-rip-folder-mapping) for the exact `title_type` folder mapping and episode naming rules.

---

## How to refresh the ARM Docker image safely

Because `identify_original.py` is bind-mounted over the container's `/opt/arm/arm/ripper/identify_original.py`, you must re-extract it whenever you pull a new ARM image:

1. Confirm no rip is in progress:

    ```bash
    docker exec arm-rippers ps aux | grep -iE 'makemkv|handbrake|abcde'
    ```

2. Pull the latest ARM image:

    ```bash
    docker compose -f docker-compose.arm.yml pull
    ```

3. Re-extract `identify_original.py` from the new image:

    ```bash
    ./arm/install.sh --refresh-original
    ```

    Or run `docker create` + `docker cp` against `automaticrippingmachine/automatic-ripping-machine:latest` manually.

4. Recreate the container:

    ```bash
    docker compose -f docker-compose.arm.yml up -d
    ```

---

## How to diagnose integration issues

Run `ovid-arm doctor` to check `ovid-client`, `libdvdread`, API `/health`, token validity (`/v1/auth/me`), the `identify_original.py` hook contract, and state directory permissions:

```bash
ovid-arm doctor
```

Pass `--json` for machine-readable output or `--api-url` / `--arm-dir` / `--state-dir` to target non-default paths. See the [`ovid-arm` reference](ovid-arm-reference.md#non-blocking-fallback-matrix) for exit codes and fallback behavior when checks warn or fail.

---

## Related documentation

- [Tutorial: Identify your first disc in ARM with OVID](arm-quickstart.md) — step-by-step walkthrough for first-time setup
- [How to run OVID + ARM on Linux with Docker Compose](arm-docker.md) — turnkey deployment using the pre-baked `ovid-arm` image
- [How to deploy OVID + ARM on TrueNAS SCALE](arm-truenas-scale.md) — Custom App YAML and Community App catalog deployment
- [`ovid-arm` CLI & Configuration Reference](ovid-arm-reference.md) — complete flags, environment variables, JSON schemas, and fallback matrix
- [Upstream ARM Metadata Provider Proposal](arm-upstream-proposal.md) — planned native `METADATA_PROVIDER=ovid` integration in upstream ARM
